import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { openClawStore } from '../src/state.mjs';
import { makeWeixinClient, tencentOrigin, WeixinError } from '../src/weixin.mjs';
import { notification } from '../src/message.mjs';
import { sendNext } from '../src/worker.mjs';
import { bindSelf } from '../src/bind.mjs';
import { qrMatrix, qrSvg } from '../src/qr.mjs';

const origin = 'https://ilinkai.weixin.qq.com';
const account = { id: 'bot-fixture', owner: 'owner-fixture', token: 'credential-fixture', origin, active: true };
const peer = (messageId, token = 'conversation-fixture') => ({
  from_user_id: account.owner, to_user_id: account.id, message_type: 1, message_id: messageId, context_token: token
});
function fixture(t) {
  const dir = mkdtempSync(path.join(tmpdir(), 'clawbot-test-'));
  const file = path.join(dir, 'store.sqlite');
  const store = openClawStore(file);
  t.after(() => { store.close(); rmSync(dir, { recursive: true, force: true }); });
  return { store, file };
}
const disposition = store => store.overview().recent.map(r => [r.source_id,r.state]);

test('扫码请求官方服务，绑定时只接受受支持的腾讯地址和本人账号', async t => {
  const { store } = fixture(t), seen = [];
  const results = [
    { qrcode:'fixture-code', qrcode_img_content:'https://liteapp.weixin.qq.com/q/example' },
    { status:'need_verifycode' },
    { status:'scaned_but_redirect', redirect_host:'ilinkai.weixin.qq.com' },
    { status:'confirmed', ilink_bot_id:account.id, ilink_user_id:account.owner, bot_token:account.token, baseurl:origin }
  ];
  const client = makeWeixinClient({ fetcher: async (url, init) => {
    seen.push({ url: String(url), method: init.method, body: init.body, headers: init.headers });
    return Response.json(results.shift());
  }});
  const displayed = [];
  await bindSelf({ store, client, show:value => displayed.push(value), askPin:()=> '225512', signal:AbortSignal.timeout(6000) });
  assert.equal(displayed.length, 1);
  assert.equal(seen[0].method,'POST');
  assert.deepEqual(JSON.parse(seen[0].body), {local_token_list:[]});
  assert.equal(seen[0].headers.Authorization,undefined);
  assert.match(seen[2].url,/verify_code=225512/);
  assert.deepEqual(store.account(),account);
  assert.throws(() => tencentOrigin('https://weixin.qq.com.evil.test'));
  assert.throws(() => tencentOrigin('https://a@ilinkai.weixin.qq.com'));
  assert.throws(() => store.bindAccount({...account,owner:'different'}),/其他收件人/);
  assert.equal(JSON.stringify(store.overview()).includes(account.token),false);
});

test('通用通知保留多行正文和不同网站的链接', () => {
  const text = '备份已完成。\n工作报告 https://example.org/reports/backup';
  assert.deepEqual(notification({ text: text.replace('\n', '\r\n') }), { text, key: undefined });
  assert.equal(notification({ text: '完成 ✅' }).text, '完成 ✅');
  assert.throws(() => notification({ text: '   ' }), /文本长度/);
  assert.throws(() => notification({ text: '字'.repeat(2001) }), /2000/);
  assert.throws(() => notification({ text, dedupeKey: 'broken\nkey' }), /单行文本/);
});

test('业务键可跨轮次去重，默认按节点轮次去重，旧队列保持可读', t => {
  const { store } = fixture(t);
  const legacy = store.enqueue('1234', '旧版留下的通知');
  const notice = { text: '备份完成', dedupeKey: '1234' };
  const parsed = notification(notice, 'run-1:step-a');
  const canonical = notification({ ...notice, text: '重复触发时的内容' }, 'run-2:step-a');
  const first = store.enqueue(parsed.key, parsed.text);
  const same = store.enqueue(canonical.key, canonical.text);
  assert.equal(first.id, same.id);
  assert.equal(same.duplicate, true);
  assert.notEqual(first.id, legacy.id);
  assert.ok(store.overview().recent.some(item => item.id === legacy.id && item.state === 'queued'));
  const automaticKey = notification({ text: notice.text }, 'run-1:step-a').key;
  assert.equal(automaticKey, notification({ text: '重试的文案' }, 'run-1:step-a').key);
  assert.notEqual(automaticKey, notification({ text: notice.text }, 'run-1:step-b').key);
});

test('没有本人会话时保留待发，发送后只记录接口接受', async t => {
  const { store } = fixture(t);
  store.bindAccount(account);
  store.lease('worker');
  const {id}=store.enqueue('1234','定稿');
  store.capture({get_updates_buf:'cursor-a',msgs:[{...peer('x'),from_user_id:'other'}]}, account);
  assert.equal(store.session().cursor,'cursor-a');
  const sent = [];
  const client = makeWeixinClient({ fetcher: async (url, init) => {
    assert.equal(url.pathname, '/ilink/bot/sendmessage');
    assert.equal(init.redirect,'error');
    assert.equal(init.headers.Authorization,'Bearer '+account.token);
    sent.push(JSON.parse(init.body));
    return Response.json({ ret:0, message_id:'server-fixture' });
  }});
  const options = { store, account, worker:'worker', client };
  assert.equal(await sendNext(options),false);
  store.capture({get_updates_buf:'cursor-b',msgs:[peer('x')]}, account);
  await sendNext(options);
  assert.equal(sent[0].msg.to_user_id, account.owner);
  assert.equal(sent[0].msg.context_token,'conversation-fixture');
  assert.equal(sent[0].msg.client_id,id);
  assert.deepEqual(disposition(store),[['1234','accepted']]);
  assert.equal(await sendNext(options),false);
});

test('微信拒发会话只等本人新消息，超时未知不自动再发', async t => {
  const { store, file } = fixture(t);
  store.bindAccount(account);
  store.lease('worker');
  store.capture({ msgs:[peer('a','old')] },account);
  const n=store.enqueue('100','第一条');
  store.enqueue('200','下一条');
  const sent = [];
  const client = { sendText: async (_, msg) => {
    sent.push(msg);
    if (sent.length === 1) throw new WeixinError('拒收', { reason:'weixin',code:-2 });
    if (sent.length === 2) throw new WeixinError('超时', { reason:'transport' });
    return { messageId: 'mock' };
  }};
  const options = { store, account, worker:'worker', client };
  await sendNext(options);
  assert.equal(await sendNext(options),false);
  store.capture({ msgs:[peer('a','old')] },account);
  assert.equal(await sendNext(options),false);
  store.capture({ msgs:[peer('b','new')] },account);
  await sendNext(options);
  await sendNext(options);
  assert.equal(sent[0].clientId,n.id);
  assert.equal(sent[1].clientId,n.id);
  assert.equal(sent[1].contextToken,'new');
  assert.equal(await sendNext(options),false);
  const reopened=openClawStore(file);
  try { assert.deepEqual(Object.fromEntries(disposition(reopened)),{'100':'unknown','200':'accepted'}); }
  finally { reopened.close(); }
  assert.equal(sent.filter(s=>s.clientId===n.id).length,2);
});

test('单个后台进程获得发件资格，进程中断后保留未知状态', t => {
  const { store, file } = fixture(t);
  store.bindAccount(account);
  store.capture({msgs:[peer('a')]},account);
  store.enqueue('100','消息');
  assert.equal(store.lease('old',1000),true);
  assert.equal(store.take('old',2000).text,'消息');
  const second=openClawStore(file);
  try {
    assert.equal(second.lease('new',4000),false);
    assert.equal(second.take('new',4000),null);
    assert.equal(second.lease('new',80000),true);
    assert.equal(second.take('new',80001),null);
    assert.deepEqual(disposition(second),[['100','unknown']]);
  } finally { second.close(); }
});

test('扫码二维码纯本地生成，有静区、版本和固定纠错格式', () => {
  const data='https://liteapp.weixin.qq.com/q/example';
  const m=qrMatrix(data);
  assert.equal(m.length,57);
  assert.ok(m.every(row=>row.length===57&&row.every(v=>typeof v==='boolean')));
  const versionTag=Array.from({length:18},(_,i)=>Number(m[Math.floor(i/3)][46+i%3])).reduce((v,b,i)=>v|(b<<i),0);
  assert.equal(versionTag,0xa4d3);
  assert.match(qrSvg(data), /viewBox="0 0 65 65"/);
  assert.notEqual(qrSvg(data),qrSvg(data+'2'));
  assert.throws(()=>qrMatrix('字'.repeat(200)),/容量/);
});

test('发送失败的服务状态保留精确分类，网络错误不泄露凭据',async ()=>{
  const transport=makeWeixinClient({fetcher:async()=>{throw Error(account.token);}});
  await assert.rejects(transport.sendText(account,{text:'hi',clientId:'id',contextToken:'c'}),
    e=>e.reason==='transport'&&!e.message.includes(account.token));
  const failure=makeWeixinClient({fetcher:async()=>Response.json({ret:0,errcode:-14})});
  await assert.rejects(failure.updates(account,'',undefined), e=>e.code===-14);
  const missing=makeWeixinClient({fetcher:async()=>Response.json({})});
  await assert.rejects(missing.sendText(account,{text:'hi',clientId:'id',contextToken:'c'}),e=>e.reason==='transport');
});
