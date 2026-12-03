# -*- coding: utf-8 -*-
"""用模拟宿主在临时目录里测协议与三个工具。不联网、不碰真实 output 和 data。
运行：python -m unittest discover -s agent-plugin/tests -v   （在项目根目录）"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mock_host  # noqa: E402

PROJECT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PY = sys.executable


def make_root():
    root = tempfile.mkdtemp(prefix='pht-test-')
    for f in ('shortlist.py', 'hot_topics.py', 'prepare_post.py', 'config.json'):
        shutil.copy(os.path.join(PROJECT, f), root)
    posts = os.path.join(root, 'output', 'posts')
    cands = []
    for i, tid in enumerate(['hn:111', 'gh:demo/repo'], 1):
        pack = os.path.join(posts, f'20261202-000000_t{i}')
        os.makedirs(pack)
        with open(os.path.join(pack, '素材.md'), 'w', encoding='utf-8') as f:
            f.write(f'# 素材 {tid}\n\n资料正文 {i}\n')
        with open(os.path.join(pack, '素材.json'), 'w', encoding='utf-8') as f:
            json.dump({'topic': {'name': f'话题{i}'}, 'topic_id': tid, 'item_ids': [tid]}, f, ensure_ascii=False)
        cands.append({'rank': i, 'topic_id': tid, 'name': f'话题{i}', 'type': '解读型', 'score': 50 + i,
                      'reason': '测试', 'pack_dir': pack, 'stats': {}, 'links': [], 'item_ids': [tid]})
    sl = {'generated_at': '2026-12-02T10:00:00+08:00', 'candidates': cands, 'rejected': [{'name': 'x', 'reason': '已爆'}]}
    with open(os.path.join(root, 'output', 'shortlist_latest.json'), 'w', encoding='utf-8') as f:
        json.dump(sl, f, ensure_ascii=False)
    # 文案体检替身：CHECK_FAIL=1 时报问题
    stub = os.path.join(root, 'check_stub.py')
    with open(stub, 'w', encoding='utf-8') as f:
        f.write('import os,sys\nprint("stub check", sys.argv[1])\nsys.exit(1 if os.environ.get("CHECK_FAIL") else 0)\n')
    fake_run = os.path.join(root, 'fake_run.py')
    with open(fake_run, 'w', encoding='utf-8') as f:
        f.write('import os,sys\nprint("fake run_all")\nsys.exit(int(os.environ.get("FAKE_EXIT","0")))\n')
    return root, stub, fake_run


MS = '你用 API Key 跑 Claude Code 默认只有 5 分钟缓存，改成 1 小时只要设一个参数\n\n第二段正文 & 符号 # 测试，没有实测。'


class PhtToolTest(unittest.TestCase):
    def setUp(self):
        self.root, self.stub, self.fake_run = make_root()
        self.env = {'PHT_CHECK_COPY': self.stub}

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def call(self, tool, inputs, **env):
        return mock_host.call(tool, inputs, env=dict(self.env, **env), root=self.root)

    def test_run_ok_and_insufficient_and_failure(self):
        cmd = json.dumps([PY, self.fake_run])
        r = self.call('pht.run', {}, PHT_RUN_COMMAND=cmd)
        self.assertEqual(r['host'], 'finished', r)
        f = r['result']['fields']
        self.assertEqual(f['status'], 'ok')
        self.assertIn('topic_id：hn:111', f['digest'])
        self.assertIn('【候选 1/', f['digest'])
        self.assertIn('\n\n【候选 2/', f['digest'])
        self.assertNotIn('排名第', f['digest'].split('理由：')[1].split('\n')[0])
        self.assertIn('topic_id：gh:demo/repo', f['digest'])
        r = self.call('pht.run', {}, PHT_RUN_COMMAND=cmd, FAKE_EXIT='1')
        self.assertEqual(r['result']['fields']['status'], 'insufficient')
        r = self.call('pht.run', {}, PHT_RUN_COMMAND=cmd, FAKE_EXIT='2')
        self.assertEqual((r['host'], r['reason']), ('failed', 'RUN_FAILED'))
        self.assertFalse(os.path.exists(os.path.join(self.root, 'output', '.pht-run.lock')))

    def test_run_busy_lock(self):
        open(os.path.join(self.root, 'output', '.pht-run.lock'), 'w').close()
        r = self.call('pht.run', {}, PHT_RUN_COMMAND=json.dumps([PY, self.fake_run]))
        self.assertEqual(r['reason'], 'BUSY')

    def test_pack(self):
        r = self.call('pht.pack', {'topic_id': 'gh:demo/repo'})
        self.assertEqual(r['host'], 'finished', r)
        self.assertIn('资料正文 2', r['result']['fields']['material'])
        self.assertEqual(r['result']['fields']['topicId'], 'gh:demo/repo')
        self.assertEqual(self.call('pht.pack', {'topic_id': 'nope'})['reason'], 'UNKNOWN_TOPIC')
        self.assertEqual(self.call('pht.pack', {})['reason'], '缺少输入 topic_id')

    def test_save_draft_writes_marks_and_is_idempotent(self):
        inp = {'topic_id': 'hn:111', 'rationale': '为什么选它', 'manuscript': MS}
        r = self.call('pht.save-draft', inp)
        self.assertEqual(r['host'], 'finished', r)
        f = r['result']['fields']
        self.assertEqual((f['status'], f['checkResult'], f['markWrittenExit']), ('saved', 'pass', '0'))
        draft = open(f['draftFile'], encoding='utf-8').read()
        self.assertIn(MS, draft)
        self.assertIn(f['intentUrl'], draft)
        import urllib.parse
        self.assertEqual(urllib.parse.unquote(f['intentUrl'].split('text=', 1)[1]), MS)
        self.assertIn('为什么选它', open(f['rationaleFile'], encoding='utf-8').read())
        db = sqlite3.connect(os.path.join(self.root, 'data', 'snapshots.sqlite'))
        rows = db.execute("SELECT status, item_ids FROM topic_history").fetchall()
        db.close()
        self.assertEqual(rows, [('written', '["hn:111"]')])
        again = self.call('pht.save-draft', inp)
        self.assertEqual(again['host'], 'finished')
        self.assertIn('幂等：返回上次回执', again['result']['warnings'])
        other = self.call('pht.save-draft', dict(inp, manuscript=MS + '改'))
        self.assertEqual(other['reason'], 'TOPIC_ALREADY_WRITTEN')

    def test_save_draft_check_failed_does_not_mark(self):
        r = self.call('pht.save-draft', {'topic_id': 'hn:111', 'rationale': 'r', 'manuscript': MS}, CHECK_FAIL='1')
        self.assertEqual(r['reason'], 'CHECK_FAILED')
        self.assertFalse(os.path.exists(os.path.join(self.root, 'data', 'snapshots.sqlite')))
        self.assertTrue(os.path.exists(r['result']['fields']['draftFile']))
        ok = self.call('pht.save-draft', {'topic_id': 'hn:111', 'rationale': 'r', 'manuscript': MS + '二稿'})
        self.assertEqual(ok['host'], 'finished', ok)

    def test_save_draft_refuses_manual_pack_and_unknown_topic(self):
        pack = os.path.join(self.root, 'output', 'posts', '20261202-000000_t2')
        open(os.path.join(pack, '草稿.md'), 'w', encoding='utf-8').write('人工稿')
        self.assertEqual(self.call('pht.save-draft', {'topic_id': 'gh:demo/repo', 'rationale': 'r', 'manuscript': MS})['reason'],
                         'PACK_HAS_DRAFT')
        self.assertEqual(self.call('pht.save-draft', {'topic_id': '../x', 'rationale': 'r', 'manuscript': MS})['reason'],
                         'UNKNOWN_TOPIC')

    def test_pack_outside_posts_is_rejected(self):
        p = os.path.join(self.root, 'output', 'shortlist_latest.json')
        d = json.load(open(p, encoding='utf-8'))
        d['candidates'][0]['pack_dir'] = self.root
        with open(p, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False)
        self.assertEqual(self.call('pht.pack', {'topic_id': 'hn:111'})['reason'], 'PACK_MISSING')

    def test_protocol_errors(self):
        import subprocess
        tool = os.path.join(mock_host.PLUGIN_DIR, 'pht_tool.py')
        for body in (b'not json', json.dumps({'protocol': 2, 'tool': 'pht.run', 'inputs': {}}).encode()):
            p = subprocess.run([PY, tool], input=body, capture_output=True, env=dict(os.environ, PHT_ROOT=self.root))
            self.assertEqual(p.returncode, 64)
            self.assertEqual(json.loads(p.stdout)['error']['code'], 'BAD_REQUEST')

    def test_missing_declared_output_fails_in_host(self):
        m = mock_host.manifest()
        orig = mock_host.manifest
        m['tools'][1]['outputs'].append({'name': 'notReturned', 'type': 'string', 'required': True})
        mock_host.manifest = lambda: m
        try:
            r = self.call('pht.pack', {'topic_id': 'hn:111'})
        finally:
            mock_host.manifest = orig
        self.assertEqual(r['host'], 'failed')
        self.assertIn('notReturned', r['reason'])


if __name__ == '__main__':
    unittest.main()
