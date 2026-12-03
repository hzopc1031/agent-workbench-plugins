"""Persistent 48-hour follow-up for the workbench feedback-based writing flow."""
import hashlib
import json
import re
from datetime import datetime, timedelta


def feedback(material):
    unique = {}
    for thread in material['hn'] + material['reddit']:
        for comment in thread['top_comments']:
            text = str(comment.get('text') or '').strip()
            key = comment.get('link') or ''
            if (not key.startswith('https://') or comment.get('author') in (None, '', '[deleted]')
                    or not re.search(r'\w', text) or text.lower() in ('[deleted]', '[removed]', 'nice', 'great', 'thanks', '赞', '好')):
                continue
            unique[key] = text
    return unique


class ReviewPool:
    def __init__(self, db, now):
        self.db, self.now = db, now
        db.execute("""CREATE TABLE IF NOT EXISTS workbench_review (
            id TEXT PRIMARY KEY, first_at TEXT NOT NULL, checked TEXT NOT NULL,
            topic TEXT NOT NULL, sampled TEXT NOT NULL, packed TEXT)""")
        db.execute('DELETE FROM workbench_review WHERE first_at < ?', ((now-timedelta(days=30)).isoformat(),))
        db.commit()
        self.rows = {r[0]: r for r in db.execute('SELECT * FROM workbench_review ORDER BY checked, id')}

    def tracked(self, t):
        return t['topic_id'] in self.rows

    def pool(self, fresh, all_items):
        live = {t['topic_id']: t for t in all_items}
        revisit = []
        for key, first, _, saved, sampled, _ in self.rows.values():
            if self.now - datetime.fromisoformat(first) >= timedelta(hours=48):
                continue
            t = live.get(key)
            if t is None:
                t = json.loads(saved)
                elapsed = (self.now-datetime.fromisoformat(sampled)).total_seconds()/3600
                for item in t['items']:
                    if item.get('age_hours') is not None:
                        item['age_hours'] += elapsed
            self.db.execute('UPDATE workbench_review SET checked=? WHERE id=?', (self.now.isoformat(), key))
            revisit.append(t)
            if len(revisit) == 4:
                break
        self.db.commit()
        ids = {t['topic_id'] for t in revisit}
        return revisit + [t for t in fresh if t['topic_id'] not in ids]

    def inspect(self, t, material, stats):
        key = t['topic_id']
        primary = any(x.get('readme') for x in material['github']) or any(x.get('card') for x in material['huggingface']) or any(x.get('text') for x in material['articles']) or any(x.get('story_text') for x in material['hn'])
        if not primary:
            return '一手资料尚无法回查'
        comments = feedback(material)
        stats['traceable_comments'] = len(comments)
        signature = hashlib.sha256(json.dumps(sorted(comments.items()), ensure_ascii=False).encode()).hexdigest()
        stats['feedback_digest'] = signature
        now = self.now.isoformat()
        row = self.rows.get(key)
        if row and self.now - datetime.fromisoformat(row[1]) >= timedelta(hours=48) and not comments:
            return '观察期已结束，未取得可回查反馈'
        self.db.execute("""INSERT INTO workbench_review VALUES(?,?,?,?,?,NULL)
          ON CONFLICT(id) DO UPDATE SET checked=excluded.checked,topic=excluded.topic,sampled=excluded.sampled""",
          (key, now, now, json.dumps(t, ensure_ascii=False), now))
        self.db.commit()
        if not comments:
            return '待复查：已有原始资料，暂无可回查评论'
        if row and row[5] == signature:
            return '上次已评估这批评论，等待新增反馈'
        return None

    def packed(self, t, stats):
        self.db.execute('UPDATE workbench_review SET packed=? WHERE id=?',(stats['feedback_digest'], t['topic_id']))
        self.db.commit()
