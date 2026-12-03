# -*- coding: utf-8 -*-
r"""潜在热点话题 · Agent 工作台工具插件入口。

协议（protocol 1）：宿主把一个 JSON 对象写进 stdin：
  {"protocol": 1, "tool": "pht.run|pht.pack|pht.save-draft", "runId": "...", "inputs": {...}}
本程序只往 stdout 写一个 JSON 对象：
  成功  {"ok": true,  "text": "...", "fields": {...}, "artifacts": [{"path": "...", "kind": "..."}], "warnings": []}
  失败  {"ok": false, "error": {"code": "...", "message": "..."}, "fields": {...}}
日志一律写 stderr。退出码：0 = 已按协议返回（含 ok:false 的业务失败）；2 = 程序异常；64 = 请求不合协议。
只读公开数据，不登录，不发帖。写盘只写本项目 output\ 与 data\snapshots.sqlite（经 shortlist.py 登记）。
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get('PHT_ROOT') or os.path.join(PLUGIN_DIR, '..'))
OUTPUT = os.path.join(ROOT, 'output')
POSTS = os.path.join(OUTPUT, 'posts')
SHORTLIST = os.path.join(OUTPUT, 'shortlist_latest.json')
CHECK_COPY = os.environ.get('PHT_CHECK_COPY') or os.path.join(ROOT, 'tools', 'check_copy.py')
TZ = timezone(timedelta(hours=8))
LOCK = os.path.join(OUTPUT, '.pht-run.lock')
LOCK_STALE_SECONDS = 30 * 60
DIGEST_MAX = 20000
MATERIAL_MAX = 30000
TEXT_MAX = 8000
RECEIPT = 'agent-receipt.json'


class Fail(Exception):
    def __init__(self, code, message, fields=None):
        super().__init__(message)
        self.code, self.message, self.fields = code, message, fields or {}


def log(msg):
    print(f"[{datetime.now(TZ).strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def now():
    return datetime.now(TZ).isoformat(timespec='seconds')


def inside(path, root):
    path, root = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(root))
    return path == root or path.startswith(root + os.sep)


def read_shortlist():
    if not os.path.isfile(SHORTLIST):
        raise Fail('NO_SHORTLIST', '还没有初筛结果（output\\shortlist_latest.json），请先运行 pht.run')
    with open(SHORTLIST, encoding='utf-8') as f:
        return json.load(f)


def find_candidate(topic_id):
    data = read_shortlist()
    for c in data.get('candidates', []):
        if c.get('topic_id') == topic_id:
            pack = os.path.abspath(c.get('pack_dir') or '')
            if not inside(pack, POSTS) or not os.path.isfile(os.path.join(pack, '素材.md')):
                raise Fail('PACK_MISSING', f'话题 {topic_id} 的素材包不存在或不在 output\\posts 下')
            return data, c, pack
    ids = [c.get('topic_id') for c in data.get('candidates', [])]
    raise Fail('UNKNOWN_TOPIC', f'topic_id 不在最近一次初筛结果里：{topic_id}；可选：{ids}')


def write_text(path, text):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    os.replace(tmp, path)


# ---------- pht.run ----------

def take_lock():
    os.makedirs(OUTPUT, exist_ok=True)
    try:
        if os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) > LOCK_STALE_SECONDS:
            log('发现超过 30 分钟的旧锁，视为残留并清除')
            os.remove(LOCK)
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f'{os.getpid()} {now()}'.encode())
        os.close(fd)
    except FileExistsError:
        raise Fail('BUSY', '另一轮 pht.run 正在运行（output\\.pht-run.lock），本轮未执行')


def short_time(value):
    text = str(value or '')
    return text[:16].replace('T', ' ') if len(text) >= 16 else text


def platforms(c):
    names = []
    for l in c.get('links') or []:
        p = l.get('platform')
        if p and p != '原文' and p not in names:
            names.append(p)
    return names


def reason_detail(c):
    # 入选理由开头重复了排名、分数、类型和平台，单独成行后这里只留其余依据。
    parts = [p.strip() for p in str(c.get('reason') or '').split('；') if p.strip()]
    keep = [p for p in parts if not p.startswith(('排名第', '平台：', '素材：'))]
    return '；'.join(keep) or str(c.get('reason') or '')


def candidate_block(i, total, c):
    stats = c.get('stats') or {}
    lines = [f"【候选 {i}/{total}】{c.get('name')}",
             f"topic_id：{c.get('topic_id')}",
             f"类型：{c.get('type')}　分数：{c.get('score')}　总榜第 {c.get('rank')} 名",
             f"平台：{'、'.join(platforms(c)) or '—'}",
             f"理由：{reason_detail(c)}"]
    if stats:
        lines.append(f"素材：可读评论 {stats.get('readable_comments', '?')} 条，资料 {stats.get('doc_chars', '?')} 字")
    if 'traceable_comments' in stats:
        lines.append(f"可回查评论 {stats['traceable_comments']} 条（含短评，价值须读原文判断）")
    links = [l for l in (c.get('links') or [])[:4] if l.get('url')]
    if links:
        lines.append('链接：')
        lines += [f"- {l.get('platform')} {l.get('url')}" for l in links]
    return '\n'.join(lines)


def digest(data):
    cands = data.get('candidates', [])
    rej = data.get('rejected', [])
    blocks = [f"初筛时间：{short_time(data.get('generated_at'))}　候选 {len(cands)} 条　剔除 {len(rej)} 条\n只能从下列候选的 topic_id 中选 1 个。"]
    blocks += [candidate_block(i, len(cands), c) for i, c in enumerate(cands, 1)]
    if rej:
        blocks.append('剔除（仅供参考，不可选）：\n' + '\n'.join(f"- {r.get('name')} — {r.get('reason')}" for r in rej[:15]))
    text = '\n\n'.join(blocks)
    return text if len(text) <= DIGEST_MAX else text[:DIGEST_MAX - 20] + '\n[…已截断…]'


def tool_run(inputs):
    take_lock()
    try:
        cmd = os.environ.get('PHT_RUN_COMMAND')
        args = json.loads(cmd) if cmd else ['cmd.exe', '/d', '/c', os.path.join(ROOT, 'run_all.cmd')]
        log('开始：' + ' '.join(args))
        started = time.time()
        proc = subprocess.run(args, cwd=ROOT, stdout=sys.stderr, stderr=sys.stderr, stdin=subprocess.DEVNULL,
                              env=dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PHT_REVIEW_MODE='1'))
        code = proc.returncode
        log(f'run_all 退出码 {code}，用时 {time.time() - started:.0f} 秒')
    finally:
        try:
            os.remove(LOCK)
        except FileNotFoundError:
            pass
    if code not in (0, 1):
        raise Fail('RUN_FAILED', f'run_all.cmd 失败，退出码 {code}（0 正常，1 候选不足，其他为异常）', {'exitCode': str(code)})
    data = read_shortlist()
    status = 'ok' if code == 0 else 'insufficient'
    fields = {'status': status, 'exitCode': str(code), 'digest': digest(data),
              'generatedAt': str(data.get('generated_at')), 'candidateCount': str(len(data.get('candidates', []))),
              'shortlistFile': SHORTLIST}
    head = (f"初筛完成：入选 {fields['candidateCount']} 条，剔除 {len(data.get('rejected', []))} 条，生成于 {short_time(fields['generatedAt'])}。"
            if status == 'ok' else f"初筛候选不足：只有 {fields['candidateCount']} 条，文件已写出。")
    items = [f"{i}. {c.get('name')}（{c.get('type')}，{c.get('score')} 分）" for i, c in enumerate(data.get('candidates', []), 1)]
    text = head + ('\n\n' + '\n'.join(items) if items else '')
    return text, fields, [{'path': SHORTLIST, 'kind': 'shortlist'}], []


# ---------- pht.pack ----------

def tool_pack(inputs):
    topic_id = req(inputs, 'topic_id')
    _, c, pack = find_candidate(topic_id)
    with open(os.path.join(pack, '素材.md'), encoding='utf-8') as f:
        material = f.read()
    warnings = []
    if len(material) > MATERIAL_MAX:
        material = material[:MATERIAL_MAX - 20] + '\n[…已截断…]'
        warnings.append(f'素材.md 超过 {MATERIAL_MAX} 字，已截断')
    fields = {'topicId': topic_id, 'topicName': str(c.get('name')), 'packDir': pack, 'material': material}
    return f"已读取素材包：{c.get('name')}（{len(material)} 字）", fields, [], warnings


# ---------- pht.save-draft ----------

def req(inputs, key, limit=None):
    v = inputs.get(key)
    if not isinstance(v, str) or not v.strip():
        raise Fail('BAD_INPUT', f'缺少输入 {key}')
    if limit and len(v) > limit:
        raise Fail('BAD_INPUT', f'输入 {key} 超过 {limit} 字')
    return v.strip()


def run_check(pack, title, text):
    check = os.path.join(pack, 'check-agent')
    for sub, name, body in (('c1', 'job.xhs.json', {'title': title}), ('x', 'job.x.json', {'text': text})):
        os.makedirs(os.path.join(check, sub), exist_ok=True)
        write_text(os.path.join(check, sub, name), json.dumps(body, ensure_ascii=False, indent=2))
    if not os.path.isfile(CHECK_COPY):
        return None, f'未找到 check_copy.py（{CHECK_COPY}），未校验'
    proc = subprocess.run([sys.executable, CHECK_COPY, check], capture_output=True, text=True, encoding='utf-8',
                          errors='replace', env=dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8'))
    out = (proc.stdout + proc.stderr).strip()
    return proc.returncode == 0, (out or f'exit {proc.returncode}')[-1500:]


def written_elsewhere(topic_id, pack):
    db_path = os.path.join(ROOT, 'data', 'snapshots.sqlite')
    if not os.path.isfile(db_path):
        return None
    import sqlite3
    db = sqlite3.connect(db_path)
    try:
        rows = db.execute("SELECT name,item_ids,at,pack_dir FROM topic_history WHERE status='written'").fetchall()
    except sqlite3.OperationalError:
        rows = []
    finally:
        db.close()
    for name, ids, at, pdir in rows:
        try:
            hit = topic_id in json.loads(ids)
        except Exception:
            hit = False
        if hit and (datetime.now(TZ) - datetime.fromisoformat(at)).days < 30:
            return f'{name}（{at}，{pdir}）'
    return None


def tool_save_draft(inputs, run_id):
    topic_id = req(inputs, 'topic_id')
    rationale = req(inputs, 'rationale', TEXT_MAX)
    manuscript = req(inputs, 'manuscript', TEXT_MAX)
    _, c, pack = find_candidate(topic_id)
    digest_hex = hashlib.sha256(manuscript.encode('utf-8')).hexdigest()
    receipt_path = os.path.join(pack, RECEIPT)
    receipt = None
    if os.path.isfile(receipt_path):
        with open(receipt_path, encoding='utf-8') as f:
            receipt = json.load(f)
        if receipt.get('status') == 'saved':
            if receipt.get('sha256') == digest_hex:
                log('同稿已保存过，返回原回执')
                return '同一稿件已保存过，未重复写入。', receipt['fields'], [], ['幂等：返回上次回执']
            raise Fail('TOPIC_ALREADY_WRITTEN', f'该素材包已保存过另一篇稿件（{receipt.get("savedAt")}），不覆盖')
    elif any(os.path.exists(os.path.join(pack, n)) for n in ('草稿.md', '选题理由.md')):
        raise Fail('PACK_HAS_DRAFT', '素材包里已有人工写的 草稿.md 或 选题理由.md，不覆盖')
    other = written_elsewhere(topic_id, pack)
    if other:
        raise Fail('TOPIC_COOLDOWN', f'该话题 30 天内已写过：{other}')

    title = next(line.strip() for line in manuscript.splitlines() if line.strip())
    passed, check_out = run_check(pack, title, manuscript)
    check_result = 'pass' if passed else ('skipped' if passed is None else 'fail')
    intent = 'https://x.com/intent/post?text=' + urllib.parse.quote(manuscript, safe='')
    if urllib.parse.unquote(intent.split('text=', 1)[1]) != manuscript:
        raise Fail('INTENT_MISMATCH', 'intent 链接解码后与正文不一致')
    warnings = []
    if '实测' in manuscript and not any(n in manuscript for n in ('没有实测', '未实测', '没实测', '没做实测', '没有做实测')):
        warnings.append('正文出现「实测」，请人工确认确实实际运行过')

    rationale_file = os.path.join(pack, '选题理由.md')
    draft_file = os.path.join(pack, '草稿.md')
    write_text(rationale_file, f"# 选题理由：{c.get('name')}\n\n> 由 Agent 工作台工作流生成（{now()}，运行 {run_id}）。topic_id：`{topic_id}`\n\n{rationale}\n")
    draft = [f"# X 草稿：{c.get('name')}", '',
             f"> 由 Agent 工作台工作流生成（{now()}，运行 {run_id}）。**未发布**：Liu 读稿后自己点发布。", '',
             f"- topic_id：`{topic_id}`", f"- 素材包：{pack}", f"- 标题（正文首行）：{title}",
             f"- 文案体检（check_copy）：{check_result}", '', '```text', check_out, '```', '']
    if warnings:
        draft += ['## 提醒', ''] + [f'- {w}' for w in warnings] + ['']
    draft += ['## 正文', '', '```text', manuscript, '```', '', '## 一键预填链接', '',
              f'正文 {len(manuscript)} 字，链接 {len(intent)} 字符；打开后是 X 发帖预填页，不是已存草稿。', '', intent, '']
    write_text(draft_file, '\n'.join(draft))
    artifacts = [{'path': rationale_file, 'kind': 'rationale'}, {'path': draft_file, 'kind': 'draft'}]
    base = {'status': '', 'packDir': pack, 'draftFile': draft_file, 'rationaleFile': rationale_file,
            'intentUrl': intent, 'checkResult': check_result}
    if passed is False:
        base.update(status='check_failed', markWrittenExit='not_run')
        write_text(receipt_path, json.dumps({'status': 'check_failed', 'sha256': digest_hex, 'savedAt': now(), 'runId': run_id,
                                             'fields': base}, ensure_ascii=False, indent=2))
        raise Fail('CHECK_FAILED', '文案体检未通过，已写出草稿供查看，但没有登记已写：\n' + check_out, base)

    proc = subprocess.run([sys.executable, os.path.join(ROOT, 'shortlist.py'), '--mark-written', topic_id, '--pack', pack,
                           '--note', f'agent-workbench {run_id}'], cwd=ROOT, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', env=dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8'))
    log((proc.stdout + proc.stderr).strip()[-800:])
    base.update(status='saved' if proc.returncode == 0 else 'mark_failed', markWrittenExit=str(proc.returncode))
    write_text(receipt_path, json.dumps({'status': base['status'], 'sha256': digest_hex, 'savedAt': now(), 'runId': run_id,
                                         'fields': base}, ensure_ascii=False, indent=2))
    artifacts.append({'path': receipt_path, 'kind': 'receipt'})
    if proc.returncode != 0:
        raise Fail('MARK_FAILED', f'草稿已写出，但登记「已写过」失败（退出码 {proc.returncode}）', base)
    return f"已保存草稿并登记已写：{c.get('name')}\n{draft_file}", base, artifacts, warnings


TOOLS = {'pht.run': lambda i, r: tool_run(i), 'pht.pack': lambda i, r: tool_pack(i), 'pht.save-draft': tool_save_draft}


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def main():
    try:
        sys.stdin.reconfigure(encoding='utf-8')
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except AttributeError:
        pass
    try:
        req_obj = json.loads(sys.stdin.read() or 'null')
    except json.JSONDecodeError as e:
        emit({'ok': False, 'error': {'code': 'BAD_REQUEST', 'message': f'stdin 不是 JSON：{e}'}})
        return 64
    if not isinstance(req_obj, dict) or req_obj.get('protocol') != 1 or req_obj.get('tool') not in TOOLS \
            or not isinstance(req_obj.get('inputs', {}), dict):
        emit({'ok': False, 'error': {'code': 'BAD_REQUEST', 'message': '需要 protocol=1、已知 tool 和 inputs 对象'}})
        return 64
    try:
        text, fields, artifacts, warnings = TOOLS[req_obj['tool']](req_obj.get('inputs') or {}, str(req_obj.get('runId') or ''))
        emit({'ok': True, 'text': text, 'fields': fields, 'artifacts': artifacts, 'warnings': warnings})
    except Fail as f:
        emit({'ok': False, 'error': {'code': f.code, 'message': f.message}, 'fields': f.fields})
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(2)
