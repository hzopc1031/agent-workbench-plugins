import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
import sqlite3,sys,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import shortlist
from review_pool import ReviewPool
UTC=timezone.utc
class PoolTest(unittest.TestCase):
    def test_observe_then_promote_short_comment_and_skip_unchanged_and_written(self):
        now=datetime.now(UTC); cfg=shortlist.ht.load_config()
        with tempfile.TemporaryDirectory() as td, patch.object(shortlist,'ROOT',td):
            db=shortlist.open_hist()
            t=dict(topic_id='hn:1',name='demo',score=62,rank=1,type='解读型',platforms=['HN'],links=[{'platform':'原文','url':'https://example.org'}],current_data=['new release'],items=[dict(item_id='hackernews:1',age_hours=1)])
            mat=dict(hn=[],reddit=[],github=[{'readme':'release notes'}],huggingface=[],articles=[])
            def scan(hr,items):
                with patch.object(shortlist.pp,'build_material',return_value=mat), patch.object(shortlist.pp,'write_pack',return_value='pack'):
                    return shortlist.select(dict(top=items),cfg,None,db,review=ReviewPool(db,now+timedelta(hours=hr)))
            a,r=scan(0,[t]);self.assertFalse(a);self.assertIn('待复查',r[0]['reason'])
            mat['hn']=[dict(top_comments=[dict(link='https://example.org/1',text='8GB 显存也能跑',author='user')])]
            a,r=scan(2,[]);self.assertEqual(a[0]['stats']['traceable_comments'],1)
            a,r=scan(4,[]);self.assertFalse(a);self.assertIn('等待新增',r[0]['reason'])
            db.execute('INSERT INTO topic_history(name,item_ids,status,at,pack_dir,note) VALUES(?,?,?,?,?,?)', ('demo',json.dumps(['hackernews:1']),'written',now.isoformat(),'pack','draft verified'));db.commit()
            mat['hn'][0]['top_comments'].append(dict(link='https://example.org/2',text='另一个条件',author='B'))
            a,r=scan(6,[]);self.assertFalse(a);self.assertIn('已写过',r[0]['reason'])
            a,r=scan(50,[]);self.assertEqual((a,r),([],[]))
            db.close()
