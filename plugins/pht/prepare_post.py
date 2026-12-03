# -*- coding: utf-8 -*-
"""写帖素材包：对候选清单里选中的话题，拉取公开评论与资料，生成 output\\posts\\<时间>_<话题>\\素材.md/.json。
用法：python prepare_post.py <序号或话题ID> [--list output\\潜在热点话题_xxx.json]
只读公开接口；不登录、不发帖、不读取凭据。X 评论暂不接（无 token）。"""
import argparse, html, json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import hot_topics as ht  # noqa: E402

TZ = timezone(timedelta(hours=8))


def strip_html(s):
    s = re.sub(r'<p>', '\n', s or '')
    s = re.sub(r'<[^>]+>', '', s)
    return html.unescape(s).strip()


def get_text(opener, cfg, url, accept='*/*'):
    req = urllib.request.Request(url, headers={'User-Agent': cfg['http']['user_agent'], 'Accept': accept})
    with opener.open(req, timeout=cfg['http']['timeout_seconds']) as r:
        return r.read().decode('utf-8', 'replace')


def clip(s, n):
    s = re.sub(r'[ \t]+\n', '\n', s or '').strip()
    return s if len(s) <= n else s[:n] + '…'


def readme_summary(md, n=1500):
    md = re.sub(r'<!--.*?-->', '', md, flags=re.S)
    md = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', md)          # 图片
    md = re.sub(r'<img[^>]*>', '', md)
    md = re.sub(r'^---\n.*?\n---\n', '', md, flags=re.S)  # front matter
    md = re.sub(r'\n{3,}', '\n\n', md)
    return clip(md, n)


def hn_material(opener, cfg, hn_id, max_comments):
    d = ht.get_json(opener, cfg, f'https://hn.algolia.com/api/v1/items/{hn_id}')
    kids = [k for k in d.get('children', []) if k.get('text') and k.get('author')]

    def count(n):
        return sum(1 + count(c) for c in n.get('children', []))
    # Algolia 不提供评论得分；用回复数作为讨论热度近似，并保留原始顺序作参考
    ranked = sorted(kids, key=lambda k: count(k), reverse=True)[:max_comments]
    return {'title': d.get('title'), 'points': d.get('points'), 'url': d.get('url'),
            'story_text': clip(strip_html(d.get('text') or ''), 1500), 'author': d.get('author'),
            'link': f'https://news.ycombinator.com/item?id={hn_id}',
            'comments_total': count(d),
            'top_comments': [{'author': k['author'], 'replies': count(k),
                              'link': f"https://news.ycombinator.com/item?id={k['id']}",
                              'created_at': k.get('created_at'),
                              'text': clip(strip_html(k['text']), 700)} for k in ranked]}


def article_material(opener, cfg, url):
    """原文页面：标题、meta 描述、正文前 1500 字，以及页面里出现的 GitHub 仓库。"""
    h = get_text(opener, cfg, url, 'text/html,*/*')
    title = strip_html((re.search(r'<title[^>]*>(.*?)</title>', h, re.S | re.I) or [None, ''])[1])
    desc = re.search(r'<meta[^>]+(?:name|property)=["\'](?:og:)?description["\'][^>]+content=["\']([^"\']*)', h, re.I)
    body = re.sub(r'<(script|style|noscript|svg)[^>]*>.*?</\1>', ' ', h, flags=re.S | re.I)
    body = re.sub(r'<(br|p|div|li|h[1-6]|tr)[^>]*>', '\n', body, flags=re.I)
    text = re.sub(r'\n\s*\n+', '\n', strip_html(body))
    repos = []
    for g in ht.GH_RE.finditer(h):
        r = f"{g.group(1)}/{re.sub(r'.git$', '', g.group(2))}"
        if r.lower() not in [x.lower() for x in repos] and g.group(1).lower() not in ('sponsors', 'features', 'about'):
            repos.append(r)
    return {'url': url, 'title': title, 'description': html.unescape(desc.group(1)) if desc else '',
            'text': clip(text, 1500), 'github_repos': repos[:5]}


def gh_material(opener, cfg, repo, max_issues):
    base = f'https://api.github.com/repos/{repo}'
    info = ht.get_json(opener, cfg, base, {'Accept': 'application/vnd.github+json'})
    out = {'repo': repo, 'link': info.get('html_url'), 'description': info.get('description'),
           'stars': info.get('stargazers_count'), 'forks': info.get('forks_count'),
           'created_at': info.get('created_at'), 'pushed_at': info.get('pushed_at'),
           'license': (info.get('license') or {}).get('spdx_id'), 'homepage': info.get('homepage'),
           'topics': info.get('topics', [])}
    try:
        out['readme'] = readme_summary(get_text(opener, cfg, base + '/readme', 'application/vnd.github.raw'))
    except Exception as e:
        out['readme_error'] = str(e)
    try:
        iss = ht.get_json(opener, cfg, base + '/issues?' + urllib.parse.urlencode(
            {'state': 'all', 'sort': 'comments', 'direction': 'desc', 'per_page': max_issues}),
            {'Accept': 'application/vnd.github+json'})
        out['issues'] = [{'title': i['title'], 'comments': i['comments'], 'state': i['state'],
                          'is_pr': 'pull_request' in i, 'link': i['html_url'],
                          'body': clip(i.get('body') or '', 300)} for i in iss]
    except Exception as e:
        out['issues_error'] = str(e)
    return out


def hf_material(opener, cfg, kind, rid, max_disc):
    api = 'spaces' if kind == 'space' else 'models'
    page = f'https://huggingface.co/{"spaces/" if kind == "space" else ""}{rid}'
    out = {'id': rid, 'kind': kind, 'link': page}
    try:
        info = ht.get_json(opener, cfg, f'https://huggingface.co/api/{api}/{rid}')
        out.update({'likes': info.get('likes'), 'downloads': info.get('downloads'),
                    'created_at': info.get('createdAt'), 'pipeline_tag': info.get('pipeline_tag'),
                    'license': next((t.split(':', 1)[1] for t in info.get('tags', []) if t.startswith('license:')), None)})
    except Exception as e:
        out['info_error'] = str(e)
    try:
        out['card'] = readme_summary(get_text(opener, cfg, f'{page}/raw/main/README.md'))
    except Exception as e:
        out['card_error'] = str(e)
    try:
        d = ht.get_json(opener, cfg, f'https://huggingface.co/api/{api}/{rid}/discussions')
        ds = d.get('discussions', [])
        ds.sort(key=lambda x: (x.get('numComments') or 0) + (x.get('numReactionUsers') or 0), reverse=True)
        out['discussions'] = [{'num': x.get('num'), 'title': x.get('title'), 'comments': x.get('numComments'),
                               'is_pr': x.get('isPullRequest'), 'status': x.get('status'),
                               'link': f"{page}/discussions/{x.get('num')}"} for x in ds[:max_disc]]
    except Exception as e:
        out['discussions_error'] = str(e)
    return out


def reddit_material(opener, cfg, url, max_comments):
    d = ht.get_json(opener, cfg, url.rstrip('/') + '.json?limit=50&sort=top')
    post = d[0]['data']['children'][0]['data']
    cs = [c['data'] for c in d[1]['data']['children'] if c['kind'] == 't1']
    cs.sort(key=lambda c: c.get('score', 0), reverse=True)
    return {'title': post['title'], 'score': post.get('score'), 'link': url,
            'top_comments': [{'author': c.get('author'), 'score': c.get('score'),
                              'link': ('https://www.reddit.com' + c['permalink']) if str(c.get('permalink', '')).startswith('/r/') else '',
                              'text': clip(c.get('body', ''), 700)} for c in cs[:max_comments]]}


def slug(s):
    s = re.sub(r'[\\/:*?"<>|\s]+', '-', s)[:40].strip('-')
    return s or 'topic'


def find_topic(lst, key):
    tops = lst.get('pool') or lst['top']
    if str(key).isdigit():
        k = int(key)
        return next((x for x in tops if x.get('rank') == k), None)
    return next((x for x in tops if x.get('topic_id') == key or any(i['item_id'] == key for i in x['items'])), None)


def build_material(t, lst, cfg, opener, comments=12):
    """对一个话题拉取公开素材，返回 mat 字典（不写盘）。"""
    gh, hf, hn, rd = set(), set(), set(), set()
    for i in t['items']:
        src, iid = i['item_id'].split(':', 1)
        if src == 'github':
            gh.add(i['title'])
        elif src == 'hf_model':
            hf.add(('model', i['title']))
        elif src == 'hf_space':
            hf.add(('space', i['title']))
        elif src == 'hackernews':
            hn.add(iid)
        elif src == 'reddit':
            rd.add(i['url'])
    for l in t['links']:
        g = ht.GH_RE.search(l['url'])
        if g and l['platform'] == '原文':
            gh.add(f'{g.group(1)}/{re.sub(r".git$", "", g.group(2))}')
        h = ht.HF_RE.search(l['url'])
        if h and l['platform'] == '原文':
            hf.add(('space' if h.group(1) else 'model', f'{h.group(2)}/{h.group(3)}'))
    mat = {'topic': {k: t[k] for k in ('name', 'type', 'platforms', 'links', 'current_data', 'velocity', 'score',
                                       'estimated') if k in t},
           'topic_id': t.get('topic_id'), 'rank': t.get('rank'), 'item_ids': [i['item_id'] for i in t['items']], 'list_file': lst.get('_path', ''),
           'list_generated_at': lst.get('generated_at'),
           'fetched_at': datetime.now(TZ).isoformat(), 'hn': [], 'github': [], 'huggingface': [], 'reddit': [],
           'articles': [], 'errors': [],
           'x': 'X 评论程序暂不接入（无 X API token）；如需，由 AI 用公开读取工具另行补充并注明来源'}
    for x in sorted(hn):
        try:
            mat['hn'].append(hn_material(opener, cfg, x, comments))
        except Exception as e:
            mat['errors'].append(f'HN {x}: {e}')
    for l in t['links']:
        u = l['url']
        if l['platform'] == '原文' and not ht.GH_RE.search(u) and not ht.HF_RE.search(u):
            try:
                a = article_material(opener, cfg, u)
                mat['articles'].append(a)
                if not gh and a['github_repos']:
                    gh.add(a['github_repos'][0])
            except Exception as e:
                mat['errors'].append(f'原文 {u}: {e}')
    for r in sorted(gh):
        try:
            mat['github'].append(gh_material(opener, cfg, r, 10))
        except Exception as e:
            mat['errors'].append(f'GitHub {r}: {e}')
    for kind, rid in sorted(hf):
        try:
            mat['huggingface'].append(hf_material(opener, cfg, kind, rid, 10))
        except Exception as e:
            mat['errors'].append(f'HF {rid}: {e}')
    for u in sorted(rd):
        try:
            mat['reddit'].append(reddit_material(opener, cfg, u, comments))
        except Exception as e:
            mat['errors'].append(f'Reddit {u}: {e}')
    if not rd:
        mat['reddit_note'] = '本话题在清单中没有 Reddit 条目（Reddit 接口 2026-12-01 起返回 403/429，未接入）'
    return mat


def material_stats(mat):
    """可读评论条数（正文≥40 字）与资料字数（README/模型卡/原文页/发帖人正文）。"""
    comments = sum(1 for n in mat['hn'] for c in n['top_comments'] if len(c['text']) >= 40)
    comments += sum(1 for r in mat['reddit'] for c in r['top_comments'] if len(c['text']) >= 40)
    docs = sum(len(g.get('readme') or '') for g in mat['github'])
    docs += sum(len(h.get('card') or '') for h in mat['huggingface'])
    docs += sum(len(a.get('text') or '') for a in mat['articles'])
    docs += sum(len(n.get('story_text') or '') for n in mat['hn'])
    return {'readable_comments': comments, 'doc_chars': docs}


def write_pack(mat, root=ROOT):
    ts = datetime.now(TZ).strftime('%Y%m%d-%H%M%S')
    name = mat['topic']['name']
    od = os.path.join(root, 'output', 'posts', f'{ts}_{slug(name.split("：")[0])}')
    os.makedirs(od, exist_ok=True)
    with open(os.path.join(od, '素材.json'), 'w', encoding='utf-8') as f:
        json.dump(mat, f, ensure_ascii=False, indent=2)
    with open(os.path.join(od, '素材.md'), 'w', encoding='utf-8') as f:
        f.write(render(mat))
    return od


def load_list(path):
    with open(path, encoding='utf-8') as f:
        lst = json.load(f)
    lst['_path'] = path
    return lst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('topics', nargs='*', help='候选清单中的序号（1 起）或话题 ID，可传多个')
    ap.add_argument('--auto', action='store_true', help='程序初筛 3～5 条并生成素材包（等同 shortlist.py）')
    ap.add_argument('--list', default=os.path.join(ROOT, 'output', 'latest.json'))
    ap.add_argument('--comments', type=int, default=12)
    args = ap.parse_args()
    if args.auto:
        import shortlist
        return shortlist.main(['--list', args.list])
    if not args.topics:
        ap.error('请给序号/话题ID，或使用 --auto')
    cfg = ht.load_config()
    opener = ht.build_opener(cfg)
    lst = load_list(args.list)
    rc = 0
    for key in args.topics:
        t = find_topic(lst, key)
        if not t:
            print(f'找不到话题 {key}（清单 {args.list}）')
            rc = 1
            continue
        mat = build_material(t, lst, cfg, opener, args.comments)
        od = write_pack(mat)
        print(f'素材包：{od}')
        if mat['errors']:
            print('部分失败：' + '；'.join(mat['errors']))
    return rc


def render(m):
    t = m['topic']
    L = [f"# 写帖素材包：{t['name']}", '',
         f"抓取时间：{m['fetched_at']}（北京时间）；来源清单：`{os.path.basename(m['list_file'])}`（生成于 {m['list_generated_at']}）。",
         '以下是公开页面/接口原文摘录，未经核实的说法保持原样，写稿时按需核对。', '',
         '## 话题概况', '',
         f"- 类型：{t['type']}", f"- 分数：{t['score']}（是否估算：{t['estimated']}）",
         '- 链接：' + '；'.join(f"{l['platform']} {l['url']}" for l in t['links']),
         '- 当前数据：' + '；'.join(t['current_data']), '- 增速：' + '；'.join(t['velocity']), '']
    for a in m.get('articles', []):
        L += [f"## 原文页面：{a['title']}", '', f"- 链接：{a['url']}", f"- 页面描述：{a['description'] or '无'}",
              f"- 页面中的 GitHub 仓库：{', '.join(a['github_repos']) or '无'}", '',
              '### 页面正文摘要（前 1500 字）', '', '```text', a['text'], '```', '']
    for g in m['github']:
        L += [f"## GitHub：{g['repo']}", '', f"- 链接：{g['link']}", f"- 简介：{g.get('description')}",
              f"- star {g.get('stars')} / fork {g.get('forks')} / 创建 {g.get('created_at')} / 最近推送 {g.get('pushed_at')} / 许可证 {g.get('license')}",
              f"- 主页：{g.get('homepage') or '无'}；topics：{', '.join(g.get('topics') or []) or '无'}", '']
        if g.get('readme'):
            L += ['### README 摘要（原文前 1500 字）', '', '```text', g['readme'], '```', '']
        if g.get('issues'):
            L += ['### Issues / PR（按评论数）', '']
            for i in g['issues']:
                L.append(f"- [{'PR' if i['is_pr'] else 'Issue'}·{i['state']}·{i['comments']} 评论] {i['title']} — {i['link']}")
                if i['body']:
                    L.append(f"  > {i['body'].replace(chr(10), ' ')}")
            L.append('')
        for k in ('readme_error', 'issues_error'):
            if g.get(k):
                L += [f'- {k}: {g[k]}', '']
    for h in m['huggingface']:
        L += [f"## Hugging Face：{h['id']}", '', f"- 链接：{h['link']}",
              f"- 赞 {h.get('likes')} / 下载 {h.get('downloads')} / 创建 {h.get('created_at')} / 任务 {h.get('pipeline_tag')} / 许可证 {h.get('license')}", '']
        if h.get('card'):
            L += ['### 模型卡摘要（原文前 1500 字）', '', '```text', h['card'], '```', '']
        if h.get('discussions'):
            L += ['### Discussions（按评论数）', '']
            for d in h['discussions']:
                L.append(f"- [#{d['num']}·{'PR' if d['is_pr'] else '讨论'}·{d['status']}·{d['comments']} 评论] {d['title']} — {d['link']}")
            L.append('')
        for k in ('info_error', 'card_error', 'discussions_error'):
            if h.get(k):
                L += [f'- {k}: {h[k]}', '']
    for n in m['hn']:
        L += [f"## Hacker News：{n['title']}", '', f"- 链接：{n['link']}；原文 {n.get('url')}",
              f"- {n.get('points')} 分 / 全部评论 {n['comments_total']} 条 / 发帖人 {n.get('author')}", '']
        if n.get('story_text'):
            L += ['### 发帖人正文', '', '> ' + n['story_text'].replace('\n', '\n> '), '']
        L += [
              '### 顶层评论（按回复数排序；Algolia 不提供评论得分）', '']
        for c in n['top_comments']:
            L += [f"**{c['author']}**（{c['replies']} 条回复，{c['created_at']}）— {c['link']}", '',
                  '> ' + c['text'].replace('\n', '\n> '), '']
    for r in m['reddit']:
        L += [f"## Reddit：{r['title']}", '', f"- 链接：{r['link']}（{r.get('score')} 赞）", '']
        for c in r['top_comments']:
            L += [f"**{c['author']}**（{c['score']} 赞） {c.get('link') or ''}", '', '> ' + c['text'].replace('\n', '\n> '), '']
    if m.get('reddit_note'):
        L += ['## Reddit', '', m['reddit_note'], '']
    L += ['## X', '', m['x'], '']
    if m['errors']:
        L += ['## 抓取失败', ''] + [f'- {e}' for e in m['errors']] + ['']
    return '\n'.join(L)


if __name__ == '__main__':
    sys.exit(main())
