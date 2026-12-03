import { createHash, randomUUID } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { tencentOrigin } from './weixin.mjs';

const stateDir = fileURLToPath(new URL('../.local/', import.meta.url));

export function openClawStore(file = path.join(stateDir, 'clawbot.sqlite')) {
  mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
  const db = new DatabaseSync(file);
  db.exec(`
    PRAGMA busy_timeout=5000;
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS outbox(
      id TEXT PRIMARY KEY, source_id TEXT UNIQUE NOT NULL, text TEXT NOT NULL,
      state TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
      try_generation INTEGER, started_by TEXT, reason TEXT, message_id TEXT
    );
  `);
  const read = key => JSON.parse(db.prepare('SELECT value FROM settings WHERE key=?').get(key)?.value ?? 'null');
  const write = (key, value) => db.prepare('INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value')
    .run(key, JSON.stringify(value));
  function tx(fn) {
    db.exec('BEGIN IMMEDIATE');
    try { const result = fn(); db.exec('COMMIT'); return result; }
    catch (error) { db.exec('ROLLBACK'); throw error; }
  }
  return {
    close: () => db.close(),
    account: () => read('account'),
    session: () => read('session') ?? { cursor: '', generation: 0, token: null },
    bindAccount({ id, owner, token, origin }) {
      if (![id,owner,token].every(value => typeof value === 'string' && value.trim()))
        throw Error('微信未给出完整绑定信息');
      return tx(() => {
        if (read('worker')?.until > Date.now()) throw Error('请先停止 ClawBot 后台进程');
        const previous = read('account');
        if (previous && previous.owner !== owner) throw Error('该连接已绑定其他收件人');
        write('account', { id, owner, token, origin: tencentOrigin(origin), active: true });
        const generation = read('session')?.generation ?? 0;
        write('session', { cursor: '', token: null, generation });
      });
    },
    suspendAccount() {
      const account = read('account');
      if (account) write('account', { ...account, active: false });
    },
    capture(update, account) {
      return tx(() => {
        const session = read('session') ?? { cursor: '', generation: 0, token: null };
        if (typeof update.get_updates_buf === 'string' && update.get_updates_buf) session.cursor = update.get_updates_buf;
        for (const message of update.msgs ?? []) {
          if (message.message_type !== 1 || message.group_id || message.from_user_id !== account.owner ||
              (message.to_user_id && message.to_user_id !== account.id) ||
              typeof message.context_token !== 'string' || !message.context_token) continue;
          const identity = message.message_id ?? message.client_id ?? message.seq;
          const fingerprint = createHash('sha256').update(JSON.stringify([identity, message.context_token])).digest('hex');
          if (fingerprint === session.fingerprint ||
              (Number.isFinite(message.create_time_ms) && Number.isFinite(session.messageAt) &&
               message.create_time_ms < session.messageAt)) continue;
          session.generation++;
          session.token = message.context_token;
          session.messageAt = message.create_time_ms;
          session.fingerprint = fingerprint;
        }
        write('session', session);
      });
    },
    enqueue(source, text, now = Date.now()) {
      const id = 'awb-' + randomUUID();
      db.prepare("INSERT INTO outbox(id,source_id,text,state,created_at,updated_at) VALUES (?,?,?,'queued',?,?) ON CONFLICT(source_id) DO NOTHING")
        .run(id, source, text, now, now);
      const item = db.prepare('SELECT id,state FROM outbox WHERE source_id=?').get(source);
      return { ...item, duplicate: item.id !== id };
    },
    lease(owner, now = Date.now()) {
      return tx(() => {
        const lease = read('worker');
        if (lease?.owner !== owner && lease?.until > now) return false;
        if (lease?.owner !== owner)
          db.prepare("UPDATE outbox SET state='unknown', updated_at=?, reason='interrupted' WHERE state='sending'").run(now);
        write('worker', { owner, until: now + 75000 });
        return true;
      });
    },
    release(owner) {
      tx(() => { if (read('worker')?.owner === owner) write('worker', null); });
    },
    take(owner, now = Date.now()) {
      return tx(() => {
        const lease = read('worker'), session = read('session');
        if (lease?.owner !== owner || lease.until <= now || !session?.token || !read('account')?.active) return null;
        const item = db.prepare("SELECT id,text FROM outbox WHERE state='queued' OR (state='waiting-context' AND try_generation<?) ORDER BY created_at,id LIMIT 1")
          .get(session.generation);
        if (!item) return null;
        db.prepare("UPDATE outbox SET state='sending',started_by=?,try_generation=?,updated_at=? WHERE id=?")
          .run(owner, session.generation, now, item.id);
        return { ...item, contextToken: session.token, generation: session.generation };
      });
    },
    waitForFreshContext(generation) {
      tx(() => {
        const session = read('session');
        if (session?.generation === generation) write('session', { ...session, token: null });
      });
    },
    finish(owner, id, state, reason = null, messageId = null) {
      db.prepare("UPDATE outbox SET state=?,updated_at=?,reason=?,message_id=? WHERE id=? AND started_by=? AND state='sending'")
        .run(state, Date.now(), reason, messageId, id, owner);
    },
    overview() {
      const account = read('account'), session = read('session'), worker = read('worker');
      return { bound: Boolean(account), active: Boolean(account?.active), ready: Boolean(session?.token),
        running: Boolean(worker?.until > Date.now()), counts: db.prepare('SELECT state,count(*) AS count FROM outbox GROUP BY state').all(),
        recent: db.prepare('SELECT id,source_id,state,updated_at,reason FROM outbox ORDER BY updated_at DESC LIMIT 12').all() };
    }
  };
}
