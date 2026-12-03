import { randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';

export async function sendNext({ store, client, account, worker, signal }) {
  if (signal?.aborted) return false;
  const item = store.take(worker);
  if (!item) return false;
  try {
    const receipt = await client.sendText(account, { text: item.text, clientId: item.id, contextToken: item.contextToken }, signal);
    store.finish(worker, item.id, 'accepted', null, receipt.messageId);
  } catch (error) {
    if (error.reason === 'weixin' && error.code === -14) {
      store.finish(worker, item.id, 'waiting-context', 'binding-expired');
      store.suspendAccount();
    } else if (error.reason === 'weixin' && error.code === -2) {
      store.finish(worker, item.id, 'waiting-context', 'weixin:-2');
      store.waitForFreshContext(item.generation);
    } else if (error.reason === 'weixin') {
      store.finish(worker, item.id, 'rejected', 'weixin:' + error.code);
    } else {
      // A connection loss cannot prove the server never accepted the message.
      store.finish(worker, item.id, 'unknown', error.reason === 'http' ? 'http:' + error.code : 'response-unknown');
    }
  }
  return true;
}

export async function runClawbot({ store, client, signal, status = () => {} }) {
  const account = store.account();
  if (!account?.active) throw Error('请先完成微信扫码绑定');
  const worker = randomUUID();
  if (!store.lease(worker)) throw Error('已有 ClawBot 后台进程正在运行');
  const stop = new AbortController();
  const runSignal = AbortSignal.any([signal, stop.signal]);
  const lease = setInterval(() => {
    try { if (!store.lease(worker)) stop.abort(); }
    catch { stop.abort(); }
  }, 15000).unref();

  async function poll() {
    let backoff = 1000;
    while (!runSignal.aborted && store.account()?.active) {
      try {
        const result = await client.updates(account, store.session().cursor, runSignal);
        store.capture(result, account);
        backoff = 1000;
        if (!result.msgs?.length) await delay(350, undefined, { signal:runSignal });
      } catch (error) {
        if (runSignal.aborted) break;
        if (error.reason === 'weixin' && error.code === -14) {
          store.suspendAccount();
          status('微信绑定已失效，请重新扫码');
          break;
        }
        status('微信暂未返回可用的入站消息，将稍后继续轮询');
        await delay(backoff, undefined, { signal: runSignal });
        backoff = Math.min(30000, backoff * 2);
      }
    }
  }

  async function drain() {
    while (!runSignal.aborted && store.account()?.active) {
      await sendNext({ store, client, account, worker, signal:runSignal });
      await delay(1000, undefined, { signal:runSignal });
    }
  }

  const loops = [];
  try {
    loops.push(poll(), drain());
    await Promise.race(loops);
  } catch (error) {
    if (!runSignal.aborted) throw error;
  } finally {
    stop.abort();
    clearInterval(lease);
    await Promise.allSettled(loops);
    store.release(worker);
  }
}
