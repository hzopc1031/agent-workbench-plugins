# -*- coding: utf-8 -*-
"""模拟宿主：按 plugin.json 调用 pht_tool.py，复刻工作台宿主的检查（入参、声明输出、写盘路径）。"""
import json
import os
import subprocess
import sys

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def manifest():
    with open(os.path.join(os.path.dirname(PLUGIN_DIR), 'plugin.json'), encoding='utf-8') as f:
        return json.load(f)


def expand(p, root):
    return os.path.abspath(p.replace('${packageRoot}', root).replace('${pluginDir}', PLUGIN_DIR))


def inside(path, root):
    path, root = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(root))
    return path == root or path.startswith(root + os.sep)


def call(tool_id, inputs, env=None, root=None, timeout=60):
    m = manifest()
    tool = next(t for t in m['tools'] if t['id'] == tool_id)
    root = root or os.path.abspath(os.path.join(PLUGIN_DIR, m['package']['root']))
    for spec in tool['inputs']:
        v = inputs.get(spec['name'])
        if spec.get('required') and (not isinstance(v, str) or not v.strip()):
            return {'host': 'failed', 'reason': f"缺少输入 {spec['name']}"}
        if isinstance(v, str) and spec.get('maxChars') and len(v) > spec['maxChars']:
            return {'host': 'failed', 'reason': f"输入 {spec['name']} 超长"}
    req = json.dumps({'protocol': 1, 'tool': tool_id, 'runId': 'mock-run', 'inputs': inputs}, ensure_ascii=False)
    proc = subprocess.run([sys.executable, os.path.join(PLUGIN_DIR, 'pht_tool.py')], input=req.encode('utf-8'),
                          capture_output=True, timeout=timeout, env=dict(os.environ, **(env or {}), PHT_ROOT=root))
    stderr = proc.stderr.decode('utf-8', 'replace')
    if proc.returncode != 0:
        return {'host': 'failed', 'reason': f'退出码 {proc.returncode}', 'stderr': stderr}
    try:
        res = json.loads(proc.stdout.decode('utf-8'))
    except json.JSONDecodeError:
        return {'host': 'failed', 'reason': 'stdout 不是 JSON', 'stdout': proc.stdout}
    if not res.get('ok'):
        return {'host': 'failed', 'reason': res.get('error', {}).get('code'), 'result': res, 'stderr': stderr}
    missing = [o['name'] for o in tool['outputs'] if o.get('required') and not isinstance(res['fields'].get(o['name']), str)]
    if missing:
        return {'host': 'failed', 'reason': '声明的输出未返回：' + '、'.join(missing), 'result': res}
    roots = [expand(p, root) for p in tool['permissions']['write']]
    bad = [a['path'] for a in res.get('artifacts', []) if not any(inside(a['path'], r) for r in roots)]
    if bad:
        return {'host': 'failed', 'reason': '写出路径越界：' + '、'.join(bad), 'result': res}
    return {'host': 'finished', 'result': res, 'stderr': stderr}
