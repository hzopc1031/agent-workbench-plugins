import { openClawStore } from './state.mjs';
import { notification } from './message.mjs';
import { randomUUID } from 'node:crypto';

let store;
try {
  const chunks = [];
  let bytes = 0;
  for await (const chunk of process.stdin) {
    bytes += chunk.length;
    if (bytes > 64000) throw Error('通知材料过长');
    chunks.push(chunk);
  }
  const request = JSON.parse(Buffer.concat(chunks).toString('utf8'));
  if (request.protocol !== 1 || request.tool !== 'clawbot.notify') throw Error('插件调用格式无效');
  const data = notification(request.inputs, request.runId);
  if (!request.placement?.schedule?.at) {
    console.log(JSON.stringify({ ok: true, text: '手动预览，未加入微信队列。\n\n'+data.text,
      fields: { state: 'preview', noticeId: '', duplicate: 'false' } }));
  } else {
    store = openClawStore();
    const item = store.enqueue(data.key ?? 'notification:' + randomUUID(), data.text);
    const info = store.overview();
    const text = item.duplicate ? '相同去重键已有通知记录，沿用原编号。'
      : info.bound && info.running ? '已加入微信通知队列，等待接口回执。'
      : '已在本地保留通知，等待绑定或启动 ClawBot。';
    console.log(JSON.stringify({ ok: true, text, fields: { state: item.state, noticeId: item.id, duplicate: String(item.duplicate) } }));
  }
} catch (error) {
  console.log(JSON.stringify({ ok: false, error: { message: error.message } }));
  process.exitCode = 1;
} finally { store?.close(); }
