import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { deliverColumn } from '../src/maitian-column.mjs';
function setup(t, mode) {
  const jobs = mkdtempSync(path.join(os.tmpdir(),'studio-column-'));
  t.after(()=>rmSync(jobs,{recursive:true,force:true}));
  const activationFile = path.join(jobs,'active.json'), history = path.join(jobs,'history.json');
  writeFileSync(activationFile,'{"active":true}'); writeFileSync(history,'{"runs":[]}');
  const at = '2026-06-01T08:00:00.000Z', rule = '定时';
  const policies = { w:{ nodeId:'end', rule, mode, handle:'demo', column:'专栏', jobs, activationFile, times:['16:00'],
    timezone:'Asia/Shanghai', keyPrefix:'', slotPrefix:'column:', checkFiles:[history] } };
  const placement = { workflowId:'w',nodeId:'end',terminal:true,schedule:{ at,rule } };
  const submission = { title:'样稿', content:'原稿 https://example.org/one', sourceUrls:['https://example.org/one'], author:'作者', images:[],reviewOnly:false,format:'post' };
  let post; const writes = [];
  async function request(route,b) {
    if (route === 'contract') return { columns:[{name:'专栏'}],xPublishAccounts:[{id:'default',handle:'demo'}],fillModes:['publish','draft'],publishPlatforms:['x'] };
    if (route === 'status') return { rows:[] };
    if (!b) return { post };
    writes.push(b);
    if (b.type === 'create') {
      post = { id:'P', accountId:'default', note:b.note,column:b.column,master:b.input,editions:{x:{...b.input,state:'prepared'}} };
    } else if (b.type === 'check') {
      Object.assign(post.editions.x,{preparationId:'A',record:{id:'A'}}); return {post,validation:{ok:true}};
    } else if (b.type === 'fill') {
      const x = post.editions.x;
      x.state = b.mode === 'draft' ? 'draft_saved':'published';
      x.record = {id:'A', url:'https://x.com/demo/status/123',evidence:b.mode === 'draft' ? {savedAsDraft:true,submitted:false,imageCount:0} : {submitted:true,publicVerified:true}};
    }
    return { post };
  }
  return { opts:{ inputs:{submission,decision:'approved'},placement,policies,request,now:()=>Date.parse(at),runId:'qa'},writes,history,jobs,post:()=>post };
}
for(const mode of ['publish','draft']) test('定时栏目按已有权限交稿并按原 ID 去重 '+mode,async t=>{
  const f=setup(t,mode);
  const first=await deliverColumn(f.opts), again=await deliverColumn(f.opts);
  assert.deepEqual(first,again);
  assert.deepEqual(f.writes.map(x=>x.type),['create','check','fill']);
  assert.equal(f.writes.at(-1).mode,mode);
  assert.equal(JSON.parse(readFileSync(f.history)).runs.length,1);
});
test('手动运行预览，错误的节点、审核、时段和重复来源都不会外发', async t=>{
  const f=setup(t,'publish'), o=f.opts;
  assert.equal((await deliverColumn({...o,placement:{...o.placement,schedule:null}})).fields.state,'preview');
  for(const placement of [{...o.placement,nodeId:'other'},{...o.placement,terminal:false},
    {...o.placement,schedule:{...o.placement.schedule,rule:'other'}}]) await assert.rejects(deliverColumn({...o,placement}));
  await assert.rejects(deliverColumn({...o,inputs:{...o.inputs,decision:'no'}}));
  writeFileSync(f.history,JSON.stringify({runs:[{sourceUrl:o.inputs.submission.sourceUrls[0]}]}));
  await assert.rejects(deliverColumn(o),/历史/); assert.equal(f.writes.length,0);
});
test('单篇要求审稿降为草稿，Article 不降为普通帖', async t=>{
  const f=setup(t,'publish');
  await assert.rejects(deliverColumn({...f.opts,inputs:{...f.opts.inputs,submission:{...f.opts.inputs.submission,format:'article'}}}),/长文/);
  f.opts.inputs.submission.reviewOnly=true;
  await deliverColumn(f.opts); assert.equal(f.writes.at(-1).mode,'draft');
});
test('发布后可以接已登记的本地记账节点，分支或其他后续工具不会放行', async t => {
  const f = setup(t, 'publish');
  const { placement, policies } = f.opts;
  policies.w.afterDeliveryTool = 'pht.save-draft';
  placement.terminal = false;
  for (const nextTool of [undefined, 'another.tool']) {
    await assert.rejects(deliverColumn({ ...f.opts, placement: { ...placement, nextTool } }), /未登记/);
  }
  assert.equal(f.writes.length, 0);
  const result = await deliverColumn({ ...f.opts, placement: { ...placement, nextTool: 'pht.save-draft' } });
  assert.equal(result.fields.state, 'published');
  assert.equal(f.writes.filter(w => w.type === 'fill').length, 1);
});
test('切换发布模式时已到点的轮次仍按原草稿模式，后续时段直接发布', async t => {
  const before = setup(t, 'publish');
  before.opts.policies.w.publishFrom = '2026-06-01T12:00:00Z';
  assert.equal((await deliverColumn(before.opts)).fields.state, 'awaiting-user-review');
  const after = setup(t, 'publish');
  after.opts.policies.w.publishFrom = '2026-06-01T08:00:00Z';
  assert.equal((await deliverColumn(after.opts)).fields.state, 'published');
});
test('发送结果未知保留原 ID，再次运行只读核对', async t=>{
  const f=setup(t,'publish');
  const request=async (route,b)=>{
    const v=await f.opts.request(route,b);
    if(b?.type==='fill'){v.post.editions.x.state='unknown';throw Error('connection lost');} return v;
  };
  await assert.rejects(deliverColumn({...f.opts,request}),/connection lost/);
  await assert.rejects(deliverColumn({...f.opts,request}),/unknown/);
  assert.equal(f.writes.filter(v=>v.type==='fill').length,1);
});
test('未核对公开原帖不能登记为已发布', async t=>{
  const f=setup(t,'publish');
  const request=async (route,b)=>{
    const v=await f.opts.request(route,b);
    if(b?.type==='fill')v.post.editions.x.record.evidence.publicVerified=false;
    return v;
  };
  await assert.rejects(deliverColumn({...f.opts,request}),/未核实成功/);
  const [item]=JSON.parse(readFileSync(f.history)).runs;
  assert.equal(item.status,'unknown'); assert.equal(item.maitianPostId,'P'); assert.notEqual(item.published,true);
});
test('草稿截断只读重开核验，仍只有一次 fill',async t=>{
  const f=setup(t,'draft'); let reads=0;
  const request=async(route,b)=>{
    const v=await f.opts.request(route,b);
    if(b?.type==='fill')Object.assign(v.post.editions.x,{state:'unknown',record:{id:'A',
      error:'草稿列表未读到唯一全文匹配的记录',operations:[{kind:'draft',state:'unknown'}]}});
    return v;
  };
  const result=await deliverColumn({...f.opts,request,readDraft:async ({account,manuscript,imageCount})=>{
    reads++;assert.equal(manuscript,f.opts.inputs.submission.content);return {account,textMatches:true,imageCount};
  }});
  assert.equal(result.fields.state,'awaiting-user-review');assert.equal(reads,1);assert.equal(f.writes.filter(w=>w.type==='fill').length,1);
});
test('建稿回执丢失后下一时段也不会重投同一来源', async t=>{
  const f=setup(t,'draft'),o=f.opts;
  const request=(route,b)=>{if(b?.type==='create')throw Error('建稿连接中断');return o.request(route,b);};
  await assert.rejects(deliverColumn({...o,request}),/连接中断/);
  o.placement.schedule.at='2026-06-02T08:00:00.000Z'; o.now=()=>Date.parse(o.placement.schedule.at);
  await assert.rejects(deliverColumn(o),/历史/); assert.equal(f.writes.length,0);
});
test('回执恢复不建新稿，仅允许查询已经投递的原编号',async t=>{
 const f=setup(t,'publish'),placement={...f.opts.placement,reconcileOnly:true};
 assert.equal((await deliverColumn({...f.opts,placement})).fields.state,'not_attempted');assert.equal(f.writes.length,0);
 await deliverColumn(f.opts);
 const request=(route,body)=>{assert.equal(body,undefined);return f.opts.request(route);};
 assert.equal((await deliverColumn({...f.opts,request,placement})).fields.state,'published');
});
test('仅全文显示差异时核实发布回执，不重新 fill',async t=>{
 const f=setup(t,'publish'),url='https://x.com/demo/status/123';
 const request=async(route,b)=>{const v=await f.opts.request(route,b);if(b?.type==='fill') Object.assign(v.post.editions.x,{state:'unknown',record:{id:'A',operations:[{kind:'publish'}],
   evidence:{submitted:true,publicVerified:false,candidateUrls:[url],verificationCheck:{issues:['full_text']}}}});return v;};
 const readPublic=async({account,url,imageCount})=>({account,url,imageCount,publicVerified:true});
 assert.equal((await deliverColumn({...f.opts,request,readPublic})).fields.state,'published');
 assert.equal(JSON.parse(readFileSync(f.history)).runs[0].maitianState,'unknown');assert.equal(f.writes.filter(w=>w.type==='fill').length,1);
});
