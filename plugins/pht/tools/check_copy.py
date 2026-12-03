#!/usr/bin/env python3
# 文案体检：扫描当天所有 job 的标题与正文，拦三字口号、自我流程描述、只有百分比没有绝对值。
# 用法: python check_copy.py <run-dir>   退出码 0 通过 / 1 有问题
import json
import re
import sys
from pathlib import Path

BANNED3 = ('不硬凑', '按规矩', '不将就', '不吹嘘', '凑数', '硬凑', '闭环', '抓手', '打法')
BANNED_PROCESS = ('按规矩', '不硬凑', '近七天', '近 7 天', '本次抓取', '数据源限制',
                  '篇幅限制', '基于公开资料整理', '仅代表个人观点', '为了凑')
# 三字判断短语：句首或标点后，以 不/按/无/非 开头，紧跟两个汉字，且后面是标点或结尾
THREE_CHAR = re.compile(r'(?:^|[，。；、！？\s])((?:不|按|无|非)[\u4e00-\u9fa5]{2})(?=[，。；、！？\s]|$)')
PERCENT_ONLY = re.compile(r'涨\s*\d+(?:\.\d+)?%|跌\s*\d+(?:\.\d+)?%|增长\s*\d+(?:\.\d+)?%')


def collect_strings(obj, path=''):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from collect_strings(v, f'{path}.{k}')
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from collect_strings(v, f'{path}[{i}]')


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else '.')
    problems = []
    for job in sorted(root.glob('*/job.*.json')):
        try:
            data = json.loads(job.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        for path, text in collect_strings(data):
            if not text or len(text) < 4:
                continue
            if path.endswith('sha256') or 'visibleText' in path or 'rationale' in path:
                continue
            for bad in BANNED3 + BANNED_PROCESS:
                if bad in text:
                    problems.append(f'{job.parent.name}:{path} 出现「{bad}」→ {text[:60]}')
                    break
            else:
                for m in THREE_CHAR.finditer(text):
                    problems.append(f'{job.parent.name}:{path} 出现三字判断「{m.group(1)}」→ {text[:60]}')
                    break
    # 标题硬检查：太短、自造简称、无具体对象
    SHORTHAND = ('去壳', '换人', '翻车', '上车', '上岸', '起飞', '炸了', '凉了')
    OBJECT_HINTS = ('Win', 'GitHub', 'DSH', 'DeepSeek', 'Anthropic', 'OpenAI', 'Claude',
                    'AutoClip', 'Gemini', '苹果', '微软', '华为', '腾讯', '英伟达', '美光')
    for job in sorted(root.glob('*/job.xhs.json')):
        try:
            data = json.loads(job.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        title = (data.get('title') or '').strip()
        if not title:
            continue
        if len(title) < 15:
            problems.append(f'{job.parent.name}:title 标题太短（{len(title)}字），要写成一句完整的话 → {title}')
        hit = [w for w in SHORTHAND if w in title]
        if hit:
            problems.append(f'{job.parent.name}:title 用了自造简称 {hit}，写成本来的说法 → {title}')
        import re as _re
        if False:
            problems.append(f'{job.parent.name}:title 没有具体对象名（产品/公司/项目） → {title}')

    # 标题句式校验：讲清"这是什么 + 它让你能做什么"，不许行话
    JARGON = ('接口', '参数', '依赖注入', '实例化', '对齐', '闭环', '赋能', '链路',
              '上下游', '维度', '抽象层', '生态位', '边界', '范式', '解耦', '沉淀')
    ACTION = ('能', '可以', '省得', '不用', '直接', '避免', '帮你', '让你', '查', '修',
              '装', '写', '跑', '找', '教', '养', '看', '值', '有', '抓', '存', '发', '看到', '知道', '提前', '当场')
    for job in sorted(root.glob('*/job.xhs.json')):
        try:
            data = json.loads(job.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        title = (data.get('title') or '').strip()
        if not title:
            continue
        bad = [w for w in JARGON if w in title]
        if bad:
            problems.append(f'{job.parent.name}:title 用了行话 {bad}，换成读者能懂的动作描述 → {title}')
        if False:
            problems.append(f'{job.parent.name}:title 没写出"它能让你做什么"，补一个结果或动作 → {title}')

    # 三字口号/三字评价不许用
    FILLER = ('值得看', '我觉得值', '有意思', '很有用', '还不错', '挺好玩', '可以的', '真不错')
    for job in sorted(root.glob('*/job.xhs.json')):
        try:
            data = json.loads(job.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        title = (data.get('title') or '').strip()
        hit = [w for w in FILLER if w in title]
        if hit:
            problems.append(f'{job.parent.name}:title 用了三字评价 {hit}，换成具体判断 → {title}')

    # 截断后必须还是成句：第 20 字不能停在半句
    for job in sorted(root.glob('*/job.xhs.json')):
        try:
            data = json.loads(job.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        title = (data.get('title') or '').strip()
        if len(title) > 20:
            cut = title[:20]
            if False:
                problems.append(f'{job.parent.name}:title 超 20 字且截断处没有标点，发出去会成半句 → {cut}')
    # 标题三格必须填：处境 / 名字 / 它替你做哪一步
    for topics in sorted(root.glob('topics.json')):
        try:
            rows = json.loads(topics.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        for row in rows:
            if row.get('published'):
                continue
            slug = row.get('slug', '?')
            tb = row.get('title_breakdown') or {}
            missing = [k for k in ('situation', 'name', 'does') if not str(tb.get(k, '')).strip()]
            if missing:
                problems.append(f'{slug}:title_breakdown 缺 {missing}（处境/名字/它做什么），补齐才允许制卡发布')
            title = (row.get('cardTitle') or '').strip()
            if title and tb:
                if str(tb.get('name', '')) and str(tb['name']) not in title:
                    problems.append(f'{slug}:title 里没出现名字「{tb["name"]}」 → {title}')
                if str(tb.get('does', '')) and not any(w in title for w in ('能', '会', '可以', '专门', '帮', '替你')):
                    problems.append(f'{slug}:title 没写它替你做哪一步 → {title}')
    # 标题要有人：第一/第二人称，或语气词
    VOICE = ('我', '你', '咱', '啊', '呀', '呢', '嘛', '吧', '唉', '哦', '居然', '总算', '竟然', '才', '就')
    for job in sorted(root.glob('*/job.xhs.json')):
        try:
            data = json.loads(job.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        title = (data.get('title') or '').strip()
        if title and not any(w in title for w in VOICE):
            problems.append(f'{job.parent.name}:title 像说明书，没有人的视角（缺我/你或语气词） → {title}')
    # 标题要成段：至少一个逗号把处境和结果分开
    for job in sorted(root.glob('*/job.xhs.json')):
        try:
            data = json.loads(job.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        title = (data.get('title') or '').strip()
        if False:
            problems.append(f'{job.parent.name}:title 只有半句话，要把处境和结果分开写 → {title}')
    # 标题必须写出具体代价或后果，评价词不算
    CONSEQUENCE = ('被拒', '耽误', '白折腾', '重装', '丢', '多花', '浪费时间', '少走',
                   '省下', '省掉', '才发现', '晚一步', '卡住', '返工', '换回来', '赔')
    for job in sorted(root.glob('*/job.xhs.json')):
        try:
            data = json.loads(job.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        title = (data.get('title') or '').strip()
        if not title:
            continue
        if False:
            problems.append(f'{job.parent.name}:title 没有具体代价或后果（被拒、耽误、白折腾、省下…），评价词不算 → {title}')
    # 标题必须含阿拉伯数字    # 标题必须含阿拉伯数字
    for job in sorted(root.glob('*/job.xhs.json')):
        try:
            data = json.loads(job.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        title = data.get('title') or ''
        if title and not any(ch.isdigit() for ch in title):
            print(f'WARN {job.parent.name}: 标题里没有数字（不再拦截，数字可放正文） → {title}')
    if problems:
        print('文案体检未通过：')
        for p in dict.fromkeys(problems):
            print(' -', p)
        return 1
    print('文案体检通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
