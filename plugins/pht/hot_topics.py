# -*- coding: utf-8 -*-
"""潜在热点话题：抓取科技/AI 公开数据，算增速，跨平台合并，打分，输出候选清单。
只读公开接口；不登录、不发帖、不读取任何凭据。仅依赖 Python 标准库。"""
import json, math, os, re, sqlite3, sys, time, traceback, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
TZ = timezone(timedelta(hours=8))  # Asia/Shanghai
LOG_LINES = []


def log(msg):
    line = f"[{datetime.now(TZ).strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    LOG_LINES.append(line)
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        print(line.encode('ascii', 'replace').decode(), flush=True)


def load_config():
    override = os.path.join(ROOT, 'config.local.json')
    filename = override if os.path.isfile(override) else os.path.join(ROOT, 'config.json')
    with open(filename, encoding='utf-8') as f:
        return json.load(f)


def build_opener(cfg):
    p = cfg['http'].get('proxy', 'auto')
    if p == 'none':
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if p and p != 'auto':
        return urllib.request.build_opener(urllib.request.ProxyHandler({'http': p, 'https': p}))
    return urllib.request.build_opener()  # 读取环境变量 HTTP(S)_PROXY


def get_json(opener, cfg, url, headers=None):
    h = {'User-Agent': cfg['http']['user_agent'], 'Accept': 'application/json'}
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h)
    with opener.open(req, timeout=cfg['http']['timeout_seconds']) as r:
        return json.loads(r.read().decode('utf-8'))


def parse_time(s):
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return datetime.fromtimestamp(s, timezone.utc)
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


# ---------------- 采集 ----------------

DROPPED = []


def derivative_reason(model_id, tags, cfg):
    """热门模型的衍生版（他人微调/量化/适配/合并）返回原因，原作者官方发布返回 None。"""
    df = cfg.get('derivative_filter', {})
    if not df.get('enabled'):
        return None
    author, name = model_id.split('/', 1) if '/' in model_id else ('', model_id)
    bases = [t[len(df['base_model_tag_prefix']):] for t in tags if t.startswith(df['base_model_tag_prefix'])]
    base_ids = [b.split(':')[-1] for b in bases]
    foreign = [b for b in base_ids if '/' in b and b.split('/')[0].lower() != author.lower()]
    if foreign:
        return f'衍生自他人模型 {foreign[0]}（tags: base_model）'
    low = name.lower()
    hit = [k for k in df['name_keywords'] if k in low]
    if hit:
        # 名字像衍生版，但若 base_model 都是同作者（官方自己出的量化/微调）则保留
        if base_ids and not foreign:
            return None
        return f'名字含衍生版关键词 {hit[0]}'
    return None


def is_spam_desc(desc, cfg):
    """简单刷量/SEO 过滤：描述里词语大量重复。"""
    sp = cfg.get('spam_filter', {})
    if not sp.get('enabled', True):
        return False
    words = re.findall(r'[a-z0-9]+', desc.lower())
    if len(words) < sp.get('min_words', 6):
        return False
    return len(set(words)) / len(words) < sp.get('unique_ratio_below', 0.5)

def item(source, iid, title, url, metric, metric_name, created, desc='', extra=None, links=None):
    return {'source': source, 'item_id': f'{source}:{iid}', 'title': title, 'url': url,
            'metric': float(metric or 0), 'metric_name': metric_name,
            'created_at': created.isoformat() if created else None,
            'desc': (desc or '')[:300], 'extra': extra or {}, 'links': links or []}


def fetch_github(opener, cfg):
    sc = cfg['sources']['github']
    since = (datetime.now(timezone.utc) - timedelta(days=sc['created_within_days'])).strftime('%Y-%m-%d')
    out, seen = [], set()
    for qt in sc['queries']:
        q = qt.format(since=since)
        url = 'https://api.github.com/search/repositories?' + urllib.parse.urlencode(
            {'q': q, 'sort': 'stars', 'order': 'desc', 'per_page': sc['per_page']})
        data = get_json(opener, cfg, url, {'Accept': 'application/vnd.github+json'})
        for r in data.get('items', []):
            fn = r['full_name']
            if fn.lower() in seen:
                continue
            seen.add(fn.lower())
            if is_spam_desc(r.get('description') or '', cfg):
                continue
            out.append(item('github', fn.lower(), fn, r['html_url'], r['stargazers_count'], 'star',
                            parse_time(r['created_at']), r.get('description') or '',
                            {'forks': r.get('forks_count'), 'language': r.get('language'),
                             'topics': r.get('topics', [])}))
        time.sleep(2)  # 无 token 搜索限速 10 次/分钟
    return out


def fetch_hn(opener, cfg):
    sc = cfg['sources']['hackernews']
    since = int(time.time() - sc['lookback_hours'] * 3600)
    urls = ['https://hn.algolia.com/api/v1/search_by_date?' + urllib.parse.urlencode(
        {'tags': 'story', 'numericFilters': f"created_at_i>{since},points>={sc['min_points']}",
         'hitsPerPage': sc['hits_per_page']})]
    if sc.get('include_front_page'):
        urls.append('https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=60')
    out, seen = [], set()
    for u in urls:
        for h in get_json(opener, cfg, u).get('hits', []):
            oid = h['objectID']
            if oid in seen or not h.get('title'):
                continue
            seen.add(oid)
            link = h.get('url') or f'https://news.ycombinator.com/item?id={oid}'
            out.append(item('hackernews', oid, h['title'], f'https://news.ycombinator.com/item?id={oid}',
                            h.get('points') or 0, 'point', parse_time(h.get('created_at_i')), '',
                            {'comments': h.get('num_comments') or 0, 'article_url': link},
                            [link]))
    return out


def fetch_hf(opener, cfg):
    sc = cfg['sources']['huggingface']
    out = []
    m = get_json(opener, cfg, f"https://huggingface.co/api/models?sort=trendingScore&limit={sc['models_limit']}")
    for r in m:
        mid = r['id']
        why = derivative_reason(mid, r.get('tags', []), cfg)
        if why:
            DROPPED.append({'item': f'hf_model:{mid}', 'reason': why})
            continue
        out.append(item('hf_model', mid.lower(), mid, f'https://huggingface.co/{mid}', r.get('likes', 0), 'like',
                        parse_time(r.get('createdAt')), r.get('pipeline_tag') or '',
                        {'downloads': r.get('downloads'), 'trendingScore': r.get('trendingScore'),
                         'pipeline_tag': r.get('pipeline_tag'),
                         'base_models': [t.split(':')[-1] for t in r.get('tags', []) if t.startswith('base_model:')]}))
    s = get_json(opener, cfg, f"https://huggingface.co/api/spaces?sort=trendingScore&limit={sc['spaces_limit']}")
    for r in s:
        sid = r['id']
        out.append(item('hf_space', sid.lower(), sid, f'https://huggingface.co/spaces/{sid}', r.get('likes', 0), 'like',
                        parse_time(r.get('createdAt')), r.get('sdk') or '',
                        {'trendingScore': r.get('trendingScore')}))
    return out


def fetch_reddit_rss(opener, cfg, sub):
    import xml.etree.ElementTree as ET
    req = urllib.request.Request(f'https://www.reddit.com/r/{sub}/.rss',
                                 headers={'User-Agent': cfg['http']['user_agent']})
    with opener.open(req, timeout=cfg['http']['timeout_seconds']) as r:
        root = ET.fromstring(r.read())
    ns = {'a': 'http://www.w3.org/2005/Atom'}
    out = []
    for e in root.findall('a:entry', ns):
        link = e.find('a:link', ns).get('href')
        eid = (e.findtext('a:id', '', ns) or link).split('_')[-1]
        out.append(item('reddit', eid, e.findtext('a:title', '', ns), link, 0, 'upvote',
                        parse_time(e.findtext('a:published', None, ns) or e.findtext('a:updated', None, ns)),
                        f'r/{sub}（RSS，无分数）', {'comments': None, 'rss': True}, [link]))
    return out


def fetch_reddit(opener, cfg):
    sc = cfg['sources']['reddit']
    out, errors = [], []
    for sub in sc['subreddits']:
        try:
            d = get_json(opener, cfg, f"https://www.reddit.com/r/{sub}/rising.json?limit={sc['limit']}")
        except Exception as e:
            msg = f'r/{sub} rising.json: {e}'
            if sc.get('rss_fallback'):
                try:
                    got = fetch_reddit_rss(opener, cfg, sub)
                    out += got
                    errors.append(msg + f'；RSS 成功 {len(got)} 条')
                    continue
                except Exception as e2:
                    msg += f'；RSS: {e2}'
            errors.append(msg)
            continue
        for c in d.get('data', {}).get('children', []):
            p = c['data']
            out.append(item('reddit', p['id'], p['title'], 'https://www.reddit.com' + p['permalink'], p.get('score', 0),
                            'upvote', parse_time(p.get('created_utc')), f'r/{sub}',
                            {'comments': p.get('num_comments', 0)}, [p.get('url') or '']))
    if errors and not out:
        raise RuntimeError('; '.join(errors))
    return out, errors


# ---------------- 存储与增速 ----------------

def open_db():
    os.makedirs(os.path.join(ROOT, 'data'), exist_ok=True)
    db = sqlite3.connect(os.path.join(ROOT, 'data', 'snapshots.sqlite'))
    db.executescript('''
    CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, started_at TEXT, finished_at TEXT, source_status TEXT);
    CREATE TABLE IF NOT EXISTS snapshots(run_id TEXT, item_id TEXT, source TEXT, fetched_at TEXT,
        metric REAL, metric_name TEXT, title TEXT, url TEXT, created_at TEXT, extra TEXT,
        PRIMARY KEY(run_id, item_id));
    CREATE INDEX IF NOT EXISTS idx_snap_item ON snapshots(item_id, fetched_at);''')
    return db


def compute_velocity(db, it, now, cfg):
    vc = cfg['velocity']
    created = parse_time(it['created_at']) if it['created_at'] else None
    age_h = max(vc['min_age_hours'], (now - created).total_seconds() / 3600) if created else None
    avg_v = it['metric'] / age_h if age_h else None
    cutoff = (now - timedelta(minutes=vc['min_interval_minutes'])).isoformat()
    row = db.execute('SELECT metric, fetched_at FROM snapshots WHERE item_id=? AND fetched_at<=? '
                     'ORDER BY fetched_at DESC LIMIT 1', (it['item_id'], cutoff)).fetchone()
    it['age_hours'] = round((now - created).total_seconds() / 3600, 1) if created else None
    it['avg_velocity'] = avg_v
    if row:
        dt_h = (now - parse_time(row[1])).total_seconds() / 3600
        it['measured_velocity'] = max(0.0, (it['metric'] - row[0]) / dt_h)
        w = min(1.0, dt_h * 60 / vc.get('full_trust_interval_minutes', 30))
        it['velocity'] = w * it['measured_velocity'] + (1 - w) * (avg_v or 0.0)
        it['trust_weight'] = round(w, 2)
        it['estimated'] = False
        it['interval_minutes'] = round(dt_h * 60, 1)
        it['prev_metric'] = row[0]
    else:
        it['velocity'] = avg_v or 0.0
        it['estimated'] = True
        it['interval_minutes'] = None


# ---------------- 合并 ----------------

GH_RE = re.compile(r'github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)', re.I)
HF_RE = re.compile(r'huggingface\.co/(spaces/)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)', re.I)
SUFFIX_RE = re.compile(r'(-(gguf|awq|gptq|mlx|fp8|bf16|int4|int8|demo|instruct|chat|base|hf))+$', re.I)


def norm_name(n):
    return SUFFIX_RE.sub('', n.lower()).strip('-_.')


def merge_items(items, cfg):
    parent = list(range(len(items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    key_owner = {}
    names = {}
    title_names = {}
    mc = cfg['merge']
    stop = set(mc['name_stoplist'])
    for i, it in enumerate(items):
        keys = {it['item_id']}
        if it['source'] == 'github':
            keys.add('gh:' + it['item_id'].split(':', 1)[1])
        if it['source'] in ('hf_model', 'hf_space'):
            keys.add('hf:' + it['item_id'].split(':', 1)[1])
        for l in it['links'] + [it['url']]:
            g = GH_RE.search(l or '')
            if g:
                keys.add('gh:' + f"{g.group(1)}/{re.sub(r'.git$', '', g.group(2))}".lower())
            h = HF_RE.search(l or '')
            if h:
                keys.add('hf:' + f'{h.group(2)}/{h.group(3)}'.lower())
            if l and 'news.ycombinator.com' not in l and 'reddit.com' not in l:
                keys.add('url:' + re.sub(r'^https?://(www\.)?', '', l).rstrip('/').lower())
        for k in keys:
            if k in key_owner:
                union(key_owner[k], i)
            else:
                key_owner[k] = i
        if it['source'] in ('github', 'hf_model', 'hf_space'):
            raw = it['title'].split('/')[-1].lower()
            n = norm_name(raw)
            if len(n) >= mc['min_name_length'] and n not in stop and not n.isdigit():
                names.setdefault(n, []).append(i)
            # 讨论帖标题匹配只用「有辨识度」的原始名：含数字/连字符/下划线/点，或长度≥10
            if raw not in stop and len(raw) >= mc['min_name_length'] and \
                    (re.search(r'[0-9_.-]', raw) or len(raw) >= mc.get('title_match_min_plain_length', 10)):
                title_names.setdefault(raw, []).append(i)
    # 同名项目/模型（GitHub repo 名 == HF 模型名）合并
    for n, idxs in names.items():
        for j in idxs[1:]:
            if items[j]['source'] != items[idxs[0]]['source']:
                union(idxs[0], j)
    # 讨论帖标题中出现项目名（整词）合并
    for i, it in enumerate(items):
        if it['source'] not in ('hackernews', 'reddit'):
            continue
        title = it['title'].lower()
        for n, idxs in title_names.items():
            if re.search(r'(?<![a-z0-9])' + re.escape(n) + r'(?![a-z0-9])', title):
                union(idxs[0], i)
    groups = {}
    for i in range(len(items)):
        groups.setdefault(find(i), []).append(items[i])
    return list(groups.values())


# ---------------- 打分与类型 ----------------

SRC_LABEL = {'github': 'GitHub', 'hackernews': 'Hacker News', 'hf_model': 'Hugging Face 模型',
             'hf_space': 'Hugging Face Spaces', 'reddit': 'Reddit'}
UNIT = {'github': 'star', 'hackernews': '分', 'hf_model': '赞', 'hf_space': '赞', 'reddit': '赞'}


def platform_of(src):
    return 'huggingface' if src.startswith('hf_') else src


def has_kw(text, kws):
    t = text.lower()
    for k in kws:
        if len(k) <= 3 and k.isascii() and k.isalpha():
            if re.search(r'(?<![a-z])' + re.escape(k) + r'(?![a-z])', t):
                return True
        elif k in t:
            return True
    return False


def score_item(it, cfg):
    sc = cfg['scoring']
    s = it['source']
    ref = sc['reference_velocity'][s]
    v = it['velocity'] or 0
    vs = sc['velocity_max_points'] * min(sc['velocity_cap_ratio'], math.log1p(v) / math.log1p(ref))
    vs *= sc['source_weight'][s]
    notes = []
    age = it.get('age_hours')
    if age is not None:
        for hrs, b in sorted(((int(k), v2) for k, v2 in sc['fresh_bonus'].items())):
            if age <= hrs:
                vs += b
                notes.append(f'新鲜(+{b})')
                break
    if not it['estimated'] and it.get('avg_velocity') and v > it['avg_velocity'] * sc['acceleration_ratio'] and v > 0 \
            and it['metric'] - it['prev_metric'] >= cfg['velocity'].get('acceleration_min_delta', 3):
        vs += sc['acceleration_bonus']
        notes.append(f"加速(+{sc['acceleration_bonus']})")
    ah = sc['already_hot']
    th = ah[s]
    if it['metric'] >= th['hard']:
        vs -= ah['hard_penalty']
        notes.append(f"已爆(-{ah['hard_penalty']})")
    elif it['metric'] >= th['soft']:
        vs -= ah['soft_penalty']
        notes.append(f"量已较大(-{ah['soft_penalty']})")
    it['item_score'] = vs
    it['score_notes'] = notes
    return vs


def classify(group, cfg):
    tr = cfg['type_rules']
    text = ' '.join(i['title'] + ' ' + i['desc'] + ' ' + ' '.join(i['links']) for i in group)
    for i in group:
        c = i['extra'].get('comments')
        if i['source'] in ('hackernews', 'reddit') and c and c >= tr['discussion_min_comments'] \
                and c / max(1, i['metric']) >= tr['discussion_comment_ratio']:
            return '讨论型'
    disc = has_kw(text, tr['discussion_keywords'])
    only_disc = all(i['source'] in ('hackernews', 'reddit') for i in group)
    links = ' '.join(' '.join(i['links']) for i in group).lower()
    titles = ' '.join(i['title'] for i in group)
    if only_disc and (has_kw(titles, tr.get('research_keywords', [])) or '.pdf' in links or 'arxiv.org' in links):
        return '解读型'
    if any(i['source'] in ('github', 'hf_model', 'hf_space') for i in group):
        return '实操型'
    if disc:
        return '讨论型'
    if has_kw(text, tr['hands_on_keywords']) and not has_kw(text, tr['news_keywords']):
        return '实操型'
    return '解读型'


def fmt_num(x):
    return f'{x:.1f}' if x < 10 else f'{x:.0f}'


def build_topic(group, cfg):
    sc = cfg['scoring']
    for it in group:
        score_item(it, cfg)
    group.sort(key=lambda i: i['item_score'], reverse=True)
    best = group[0]
    plats = sorted({platform_of(i['source']) for i in group})
    score = best['item_score'] + sum(sorted((i['item_score'] for i in group[1:]), reverse=True)[:2]) * 0.3
    notes = list(best['score_notes'])
    # 任一平台已爆，整个话题按最重的扣分（最佳单项若已扣过则只补差额）
    pen = {'hard': sc['already_hot']['hard_penalty'], 'soft': sc['already_hot']['soft_penalty']}
    worst = 0
    for i in group:
        th = sc['already_hot'][i['source']]
        worst = max(worst, pen['hard'] if i['metric'] >= th['hard'] else (pen['soft'] if i['metric'] >= th['soft'] else 0))
    bth = sc['already_hot'][best['source']]
    best_pen = pen['hard'] if best['metric'] >= bth['hard'] else (pen['soft'] if best['metric'] >= bth['soft'] else 0)
    if worst > best_pen:
        score -= worst - best_pen
        notes.append(f"其他平台已{'爆' if worst == pen['hard'] else '较大'}(-{worst - best_pen})")
    if len(plats) > 1:
        b = sc['cross_platform_bonus_per_extra'] * (len(plats) - 1)
        score += b
        notes.append(f'跨平台{len(plats)}个(+{b})')
    text = ' '.join(i['title'] + ' ' + i['desc'] + ' ' + ' '.join(i['extra'].get('topics', []) or []) for i in group)
    descs = [i['desc'].lower() for i in group if i['source'] == 'github']
    if has_kw(text, cfg['offtopic']['keywords']) or any(
            re.search(rx, d) for rx in cfg['offtopic'].get('regex', []) for d in descs):
        score -= cfg['offtopic']['penalty']
        notes.append(f"疑似游戏/破解引流(-{cfg['offtopic']['penalty']})")
    is_ai = has_kw(text + ' ' + ' '.join(' '.join(i['links']) for i in group), cfg['ai_keywords']) or any(i['source'] in sc.get('ai_bonus_sources', []) for i in group)
    if not is_ai and all(i['source'] in ('hackernews', 'reddit') for i in group):
        f = sc.get('non_ai_discussion_factor', 1.0)
        if f < 1.0:
            cut = best['item_score'] * (1 - f)
            score -= cut
            notes.append(f'非AI(-{cut:.1f})')
    if is_ai:
        score += sc['ai_keyword_bonus']
        notes.append(f"AI相关(+{sc['ai_keyword_bonus']})")
    ai_flag = is_ai
    # 话题名：优先讨论帖标题以外的项目名
    name = best['title']
    hn = next((i for i in group if i['source'] == 'hackernews'), None)
    if best['source'] in ('github', 'hf_model', 'hf_space') and best['desc'] and best['source'] == 'github':
        name = f"{best['title']}：{best['desc'][:80]}"
    links, data, vel = [], [], []
    for i in group:
        lab = SRC_LABEL[i['source']]
        links.append({'platform': lab, 'url': i['url']})
        if i['source'] == 'hackernews' and i['extra'].get('article_url') and 'ycombinator' not in i['extra']['article_url']:
            links.append({'platform': '原文', 'url': i['extra']['article_url']})
        d = f"{lab} {fmt_num(i['metric'])} {UNIT[i['source']]}"
        if i['extra'].get('comments') is not None:
            d += f" / {i['extra']['comments']} 评论"
        if i['source'] == 'hf_model' and i['extra'].get('downloads') is not None:
            d += f" / 下载 {i['extra']['downloads']}"
        if i['extra'].get('trendingScore') is not None:
            d += f" / HF trendingScore {i['extra']['trendingScore']}"
        if i['age_hours'] is not None:
            d += f"（发布 {i['age_hours']} 小时）"
        data.append(d)
        if i['estimated']:
            vel.append(f"{lab} ≈{fmt_num(i['velocity'])} {UNIT[i['source']]}/小时（估算：当前量÷发布时长）")
        else:
            vel.append(f"{lab} 实测 +{fmt_num(i['measured_velocity'])} {UNIT[i['source']]}/小时（间隔 {i['interval_minutes']} 分钟，"
                       f"{fmt_num(i['prev_metric'])}→{fmt_num(i['metric'])}；发布以来平均 {fmt_num(i['avg_velocity'] or 0)}/小时；"
                       f"打分用 {fmt_num(i['velocity'])}/小时，实测权重 {i['trust_weight']}）")
    est = [i['estimated'] for i in group]
    return {'name': name, 'is_ai': ai_flag, 'type': classify(group, cfg), 'platforms': [SRC_LABEL[i['source']] for i in group],
            'links': links, 'current_data': data, 'velocity': vel, 'score': round(score, 1),
            'score_notes': notes, 'estimated': '是' if all(est) else ('否' if not any(est) else '部分'),
            'items': [{k: i[k] for k in ('item_id', 'title', 'url', 'metric', 'metric_name', 'created_at',
                                         'velocity', 'estimated', 'interval_minutes', 'age_hours', 'item_score')}
                      | {k: i.get(k) for k in ('measured_velocity', 'trust_weight', 'avg_velocity', 'prev_metric')}
                      for i in group]}


# ---------------- 输出 ----------------

def write_outputs(run_id, now, status, topics, n_items, cfg):
    od = os.path.join(ROOT, 'output')
    os.makedirs(od, exist_ok=True)
    top = topics[:cfg['output']['top_n']]
    base = os.path.join(od, f'潜在热点话题_{run_id}')
    payload = {'run_id': run_id, 'generated_at': now.astimezone(TZ).isoformat(), 'source_status': status,
               'items_collected': n_items, 'topics_total': len(topics), 'top': top,
               'dropped_derivatives': DROPPED, 'pool': topics[:cfg['output'].get('pool_n', 30)]}
    with open(base + '.json', 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    L = [f'# 潜在热点话题候选清单（{now.astimezone(TZ).strftime("%Y-%m-%d %H:%M")} 北京时间）', '',
         f'本次采集 {n_items} 条，合并为 {len(topics)} 个话题，下面列分数前 {len(top)} 个。只读公开数据，未发帖。', '',
         '## 来源状态', '']
    for k, v in status.items():
        L.append(f'- {k}：{v}')
    L += ['', '## 候选话题', '']
    for n, t in enumerate(top, 1):
        L.append(f"### {n}. {t['name']}")
        L.append(f"- 类型：{t['type']}")
        L.append(f"- 来源平台：{'、'.join(dict.fromkeys(t['platforms']))}")
        L.append('- 链接：' + '；'.join(f"{l['platform']} {l['url']}" for l in t['links']))
        L.append('- 当前数据：' + '；'.join(t['current_data']))
        L.append('- 增速：' + '；'.join(t['velocity']))
        L.append(f"- 分数：{t['score']}（{'，'.join(t['score_notes']) or '仅增速分'}）")
        L.append(f"- 是否估算：{t['estimated']}")
        L.append(f"- 话题 ID：`{t['topic_id']}`（写帖素材：`prepare_post.cmd {n}`）")
        L.append('')
    md = '\n'.join(L)
    with open(base + '.md', 'w', encoding='utf-8') as f:
        f.write(md)
    with open(os.path.join(od, 'latest.md'), 'w', encoding='utf-8') as f:
        f.write(md)
    with open(os.path.join(od, 'latest.json'), 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return base + '.md', base + '.json'


def main():
    cfg = load_config()
    now = datetime.now(timezone.utc)
    run_id = now.astimezone(TZ).strftime('%Y%m%d-%H%M%S')
    log(f'开始运行 {run_id}')
    opener = build_opener(cfg)
    db = open_db()
    items, status = [], {}
    fetchers = [('GitHub', 'github', fetch_github), ('Hacker News', 'hackernews', fetch_hn),
                ('Hugging Face', 'huggingface', fetch_hf)]
    for label, key, fn in fetchers:
        if not cfg['sources'][key]['enabled']:
            status[label] = '已停用'
            continue
        try:
            got = fn(opener, cfg)
            items += got
            status[label] = f'成功，{len(got)} 条'
        except Exception as e:
            status[label] = f'失败：{type(e).__name__}: {e}'
        log(f'{label}: {status[label]}')
    if cfg['sources']['reddit']['enabled']:
        try:
            got, errs = fetch_reddit(opener, cfg)
            items += got
            status['Reddit'] = f'成功，{len(got)} 条' + (f'（部分失败：{"; ".join(errs)}）' if errs else '')
        except Exception as e:
            status['Reddit'] = f'失败，已跳过：{e}'
        log(f"Reddit: {status['Reddit']}")
    status['X'] = 'X 来源待接入（没有 X API token，程序不读取任何私密凭据）'
    ok_sources = [k for k, v in status.items() if v.startswith('成功')]
    for it in items:
        compute_velocity(db, it, now, cfg)
    db.executemany('INSERT OR REPLACE INTO snapshots VALUES(?,?,?,?,?,?,?,?,?,?)',
                   [(run_id, i['item_id'], i['source'], now.isoformat(), i['metric'], i['metric_name'], i['title'],
                     i['url'], i['created_at'], json.dumps(i['extra'], ensure_ascii=False)) for i in items])
    db.execute('INSERT OR REPLACE INTO runs VALUES(?,?,?,?)', (run_id, now.isoformat(),
               datetime.now(timezone.utc).isoformat(), json.dumps(status, ensure_ascii=False)))
    db.commit()
    db.close()
    if not ok_sources:
        log('所有来源均失败，不生成清单')
        return 1
    topics = [build_topic(g, cfg) for g in merge_items(items, cfg)]
    excluded = 0
    if cfg['scoring'].get('require_ai'):
        excluded = sum(1 for t in topics if not t['is_ai'])
        topics = [t for t in topics if t['is_ai']]
    topics.sort(key=lambda t: t['score'], reverse=True)
    for n, t in enumerate(topics, 1):
        t['rank'] = n
        t['topic_id'] = t['items'][0]['item_id']
    status['过滤'] = f'非 AI 话题排除 {excluded} 个；HF 衍生/微调/量化版剔除 {len(DROPPED)} 个'
    log(status['过滤'])
    md, js = write_outputs(run_id, now, status, topics, len(items), cfg)
    log(f'输出：{md}')
    log(f'输出：{js}')
    return 0


if __name__ == '__main__':
    code = 2
    try:
        code = main()
    except Exception:
        log('异常：' + traceback.format_exc())
        code = 2
    finally:
        os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
        with open(os.path.join(ROOT, 'logs', f"run_{datetime.now(TZ).strftime('%Y%m%d-%H%M%S')}.log"), 'w',
                  encoding='utf-8') as f:
            f.write('\n'.join(LOG_LINES) + f'\nexit_code={code}\n')
    sys.exit(code)
