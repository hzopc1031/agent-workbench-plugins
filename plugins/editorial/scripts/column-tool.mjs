import { deliverColumn } from '../src/maitian-column.mjs';
try {
  const chunks = [];
  for await (const part of process.stdin) chunks.push(part);
  const { protocol, tool, inputs, runId, placement } = JSON.parse(Buffer.concat(chunks));
  if (protocol !== 1 || tool !== 'editorial.deliver') throw Error('栏目插件请求无效');
  // Earlier desktop hosts have no placement field; their calls are preview-only.
  const result = !placement ? { text: '预览，未投递。\n\n' + String(inputs?.submission?.content ?? ''), fields:{ state:'preview',postId:'' } }
    : await deliverColumn({ inputs,runId,placement });
  console.log(JSON.stringify({ ok:true,...result }));
} catch (e) { console.log(JSON.stringify({ ok:false,error:{message:e.message} })); process.exitCode=1; }
