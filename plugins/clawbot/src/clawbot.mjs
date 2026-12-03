import { openClawStore } from './state.mjs';
import { makeWeixinClient } from './weixin.mjs';
import { bindInTerminal } from './bind.mjs';
import { runClawbot } from './worker.mjs';

const [cmd] = process.argv.slice(2);
const control = new AbortController();
const stop = () => control.abort();
process.once('SIGINT', stop);
process.once('SIGTERM', stop);
let store;

try {
  if (!['bind','run','status'].includes(cmd)) throw Error('用法：node src/clawbot.mjs bind | run | status');
  store = openClawStore();
  const client = makeWeixinClient();
  if (cmd === 'bind') {
    if (store.overview().running) throw Error('请先停止 ClawBot 后台进程');
    await bindInTerminal(store, client, control.signal);
  } else if (cmd === 'run') {
    console.log('正在启动微信 ClawBot 收发连接');
    await runClawbot({ store, client, signal: control.signal, status: text => console.error(text) });
  } else {
    console.log(JSON.stringify(store.overview(), null, 2));
  }
} catch (error) {
  if (!control.signal.aborted) { console.error(error.message); process.exitCode = 1; }
} finally {
  store?.close();
  process.removeListener('SIGINT', stop);
  process.removeListener('SIGTERM', stop);
}
