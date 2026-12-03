# -*- coding: utf-8 -*-
"""程序初筛：从候选清单自动选 3～5 条，剔除已写过/资料不足的，并为入选话题生成素材包。
用法：
  python shortlist.py                    初筛并生成素材包，输出 output\\shortlist_latest.md/.json
  python shortlist.py --mark-written <话题ID> --pack <素材包目录>   AI 拍板写完后登记「已写过」
退出码：0 入选数 ≥ size_min；1 入选数不足（仍会输出文件）；2 程序异常。只读公开数据，不发帖。"""
import argparse, json, os, sqlite3, sys, traceback
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import hot_topics as ht  # noqa: E402
import prepare_post as pp  # noqa: E402

TZ = timezone(timedelta(hours=8))
LOG = []


def log(msg):
    line = f"[{datetime.now(TZ).strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    LOG.append(line)
    print(line, flush=True)


def open_hist():
    os.makedirs(os.path.join(ROOT, 'data'), exist_ok=True)
    db = sqlite3.connect(os.path.join(ROOT, 'data', 'snapshots.sqlite'))
    db.execute('''CREATE TABLE IF NOT EXISTS topic_history(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT,
        item_ids TEXT, status TEXT, at TEXT, pack_dir TEXT, note TEXT)''')
    return db


def hist_rows(db):
    return [(r[0], set(json.loads(r[1])), r[2], parse(r[3]), r[4]) for r in
            db.execute('SELECT name, item_ids, status, at, pack_dir FROM topic_history')]


def parse(s):
    return datetime.fromisoformat(s)


def cooled_reason(topic, rows, sc, now):
    ids = {i['item_id'] for i in topic['items']} | {topic.get('topic_id')}
    for name, hids, status, at, pack in rows:
        if not (ids & hids):
            continue
        days = (now - at).total_seconds() / 86400
        cd = sc['written_cooldown_days'] if status == 'written' else sc['pack_cooldown_days']
        if days < cd:
            return f"{'已写过' if status == 'written' else '已出过素材包'}（{name}，{days:.1f} 天前，冷却 {cd} 天）"
    return None


def mark_written(topic_id, pack, note=''):
    pack = os.path.abspath(pack)
    with open(os.path.join(pack, '素材.json'), encoding='utf-8') as f:
        mat = json.load(f)
    ids = mat.get('item_ids') or [mat.get('topic_id') or topic_id]
    if topic_id and topic_id not in ids:
        ids.append(topic_id)
    db = open_hist()
    db.execute('INSERT INTO topic_history(name,item_ids,status,at,pack_dir,note) VALUES(?,?,?,?,?,?)',
               (mat['topic']['name'], json.dumps(ids), 'written', datetime.now(TZ).isoformat(), pack, note))
    db.commit()
    db.close()
    log(f"已登记为「已写过」：{mat['topic']['name']}（{ids}）")
    return 0


def reason_text(t, st):
    bits = [f"排名第 {t['rank']}，分数 {t['score']}，{t['type']}",
            f"平台：{'、'.join(dict.fromkeys(t['platforms']))}",
            f"{t['current_data'][0]}"]
    if len(set(t['platforms'])) > 1:
        bits.append('跨平台出现')
    bits.append(f"素材：可读评论 {st['readable_comments']} 条，资料 {st['doc_chars']} 字")
    if t.get('score_notes'):
        bits.append('得分项：' + '，'.join(t['score_notes']))
    return '；'.join(bits)


def select(lst, cfg, opener, db, *, review=None):
    sc = cfg['shortlist']
    now = datetime.now(TZ)
    rows = hist_rows(db)
    pool = [t for t in lst.get('pool', lst['top'])][:sc['pool_n']]
    if review:
        pool = review.pool(pool, lst.get('pool', lst['top']))
    accepted, rejected, deferred = [], [], []
    counts = {}

    def try_one(t, relaxed):
        history = rows if not (review and review.tracked(t)) else [r for r in rows if r[2] == 'written']
        why = cooled_reason(t, history, sc, now)
        if why:
            return None, why
        try:
            mat = pp.build_material(t, lst, cfg, opener, sc['comments_per_topic'])
        except Exception as e:
            return None, f'素材抓取失败：{e}'
        st = pp.material_stats(mat)
        if review:
            why = review.inspect(t, mat, st)
            if why:
                return None, why
            return (mat, st), None
        if st['readable_comments'] < sc['min_readable_comments'] and st['doc_chars'] < sc['min_doc_chars']:
            return None, f"没有可读评论或资料（评论 {st['readable_comments']} 条、资料 {st['doc_chars']} 字）"
        return (mat, st), None

    for relaxed in (False, True):
        if relaxed and len(accepted) >= sc['size_min']:
            break
        todo = pool if not relaxed else deferred
        deferred2 = []
        for t in todo:
            if len(accepted) >= sc['size_max']:
                break
            if t['score'] < sc['min_score']:
                if not relaxed:
                    rejected.append({'rank': t['rank'], 'name': t['name'], 'reason': f"分数 {t['score']} 低于 {sc['min_score']}"})
                continue
            if any('已爆' in n for n in t.get('score_notes', [])):
                if not relaxed:
                    rejected.append({'rank': t['rank'], 'name': t['name'], 'reason': '已经爆了（总量过大），不算潜在热点'})
                continue
            ages = [i['age_hours'] for i in t['items'] if i.get('age_hours') is not None]
            if ages and min(ages) > sc['max_age_days'] * 24:
                if not relaxed:
                    rejected.append({'rank': t['rank'], 'name': t['name'], 'reason': f"最新条目也已发布 {min(ages) / 24:.0f} 天，超过 {sc['max_age_days']} 天，不算刚冒头"})
                continue
            typ = t['type']
            if not relaxed and counts.get(typ, 0) >= sc['max_per_type'].get(typ, 1):
                deferred2.append(t)
                continue
            res, why = try_one(t, relaxed)
            if why:
                rejected.append({'rank': t['rank'], 'name': t['name'], 'reason': why})
                continue
            mat, st = res
            od = pp.write_pack(mat)
            if review:
                review.packed(t, st)
            counts[typ] = counts.get(typ, 0) + 1
            r = reason_text(t, st) + ('；（放宽类型限制后入选）' if relaxed else '')
            accepted.append({'rank': t['rank'], 'topic_id': t['topic_id'], 'name': t['name'], 'type': typ,
                             'score': t['score'], 'reason': r, 'pack_dir': od, 'stats': st,
                             'links': t['links'], 'item_ids': [i['item_id'] for i in t['items']]})
            db.execute('INSERT INTO topic_history(name,item_ids,status,at,pack_dir,note) VALUES(?,?,?,?,?,?)',
                       (t['name'], json.dumps([i['item_id'] for i in t['items']]), 'pack', now.isoformat(), od, 'shortlist'))
            db.commit()
            log(f"入选 #{t['rank']} {t['name'][:50]} → {od}")
        deferred = deferred2
    for t in deferred:
        if t['rank'] not in [a['rank'] for a in accepted] and len(accepted) >= sc['size_max']:
            rejected.append({'rank': t['rank'], 'name': t['name'], 'reason': '入选已满，且受类型平衡限制'})
    return accepted, rejected


def render(acc, rej, meta):
    L = [f"# 初筛候选（{meta['generated_at'][:16].replace('T', ' ')} 北京时间）", '',
         f"来源清单：`{os.path.basename(meta['list_file'])}`（生成于 {meta['list_generated_at']}）。程序按分数、冷却期、资料充足度、类型平衡选出 {len(acc)} 条，"
         f"**由 AI 再拍板选 1 条**（流程见 `docs\\第二步-写帖流程.md`）。", '',
         '规则参数：' + '，'.join(f'{k}={v}' for k, v in meta['params'].items()), '', '## 入选候选', '']
    for n, a in enumerate(acc, 1):
        L += [f"### {n}. {a['name']}", f"- 清单排名：{a['rank']}；话题 ID：`{a['topic_id']}`；类型：{a['type']}；分数：{a['score']}",
              f"- 入选理由：{a['reason']}",
              '- 链接：' + '；'.join(f"{l['platform']} {l['url']}" for l in a['links']),
              f"- 素材包：`{a['pack_dir']}`", '']
    L += ['## 被剔除的（前 30 名内）', '']
    for r in rej:
        L.append(f"- #{r['rank']} {r['name'][:60]} — {r['reason']}")
    return '\n'.join(L) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--list', default=os.path.join(ROOT, 'output', 'latest.json'))
    ap.add_argument('--mark-written')
    ap.add_argument('--pack')
    ap.add_argument('--note', default='')
    a = ap.parse_args(argv)
    if a.mark_written:
        if not a.pack:
            ap.error('--mark-written 需要 --pack <素材包目录>')
        return mark_written(a.mark_written, a.pack, a.note)
    cfg = ht.load_config()
    opener = ht.build_opener(cfg)
    lst = pp.load_list(a.list)
    db = open_hist()
    log(f"初筛开始：清单 {a.list}")
    review = None
    if os.environ.get('PHT_REVIEW_MODE') == '1':
        from review_pool import ReviewPool
        review = ReviewPool(db, datetime.now(TZ))
    acc, rej = select(lst, cfg, opener, db, review=review)
    db.close()
    sc = cfg['shortlist']
    meta = {'generated_at': datetime.now(TZ).isoformat(), 'list_file': a.list,
            'list_generated_at': lst.get('generated_at'),
            'params': {k: sc[k] for k in ('size_min', 'size_max', 'min_score', 'written_cooldown_days', 'pack_cooldown_days',
                                          'min_readable_comments', 'min_doc_chars', 'max_per_type', 'max_age_days')}}
    od = os.path.join(ROOT, 'output')
    ts = datetime.now(TZ).strftime('%Y%m%d-%H%M%S')
    payload = dict(meta, candidates=acc, rejected=rej)
    md = render(acc, rej, meta)
    for base in (os.path.join(od, f'shortlist_{ts}'), os.path.join(od, 'shortlist_latest')):
        with open(base + '.json', 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        with open(base + '.md', 'w', encoding='utf-8') as f:
            f.write(md)
    log(f"入选 {len(acc)} 条，剔除 {len(rej)} 条；输出 output\\shortlist_latest.md/.json")
    return 0 if len(acc) >= sc['size_min'] else 1


if __name__ == '__main__':
    code = 2
    try:
        code = main()
    except Exception:
        log('异常：' + traceback.format_exc())
        code = 2
    finally:
        os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
        with open(os.path.join(ROOT, 'logs', f"shortlist_{datetime.now(TZ).strftime('%Y%m%d-%H%M%S')}.log"), 'w',
                  encoding='utf-8') as f:
            f.write('\n'.join(LOG) + f'\nexit_code={code}\n')
    sys.exit(code)
