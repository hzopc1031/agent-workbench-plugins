import { createInterface } from 'node:readline/promises';
import { stdin, stdout } from 'node:process';
import { randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { mkdirSync, writeFileSync, unlinkSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { qrSvg } from './qr.mjs';
import { tencentOrigin } from './weixin.mjs';

const local = fileURLToPath(new URL('../.local/', import.meta.url));

export async function bindSelf({ store, client, show, askPin, signal }) {
  let qr = await client.getQr(signal), origin, pin;
  await show(qr.content);
  let refreshes = 0;
  while (!signal.aborted) {
    let status;
    try { status = await client.qrStatus(qr.id, { origin, pin, signal }); }
    catch (error) {
      if (signal.aborted || error.reason !== 'transport') throw error;
      await delay(800, undefined, { signal });
      continue;
    }
    pin = undefined;
    if (status.status === 'confirmed') {
      store.bindAccount({ id: status.ilink_bot_id, owner: status.ilink_user_id, origin: status.baseurl || origin, token: status.bot_token });
      return;
    }
    if (status.status === 'binded_redirect') throw Error('微信报告此账号已绑定，本次没有返回新凭据');
    if (status.status === 'scaned_but_redirect') {
      if (typeof status.redirect_host !== 'string' || !status.redirect_host) throw Error('微信未提供确认服务器');
      origin = tencentOrigin(status.redirect_host);
    } else if (status.status === 'expired' || status.status === 'verify_code_blocked') {
      if (++refreshes > 2) throw Error('微信绑定二维码已过期，请重新启动绑定');
      qr = await client.getQr(signal);
      origin = undefined;
      await show(qr.content);
    } else if (String(status.status).includes('need_verifycode')) {
      pin = await askPin();
      if (!/^\d{4,8}$/.test(pin)) throw Error('请使用微信手机端显示的数字验证码');
    } else if (!['wait','scaned'].includes(status.status)) {
      throw Error('微信返回了未识别的绑定状态');
    }
    await delay(500, undefined, { signal });
  }
  throw Error('绑定已取消');
}

export async function bindInTerminal(store, client, signal) {
  const timeout = AbortSignal.timeout(8 * 60 * 1000);
  const deadline = AbortSignal.any([timeout, signal]);
  const file = path.join(local, 'bind-' + randomUUID() + '.svg');
  mkdirSync(local, { recursive: true, mode: 0o700 });
  try {
    await bindSelf({ store, client, signal: deadline,
      show: async value => {
        writeFileSync(file, qrSvg(value), { encoding: 'utf8', mode: 0o600 });
        console.log('请打开本地二维码文件并用微信扫码：' + file);
      },
      askPin: async () => {
        if (!stdin.isTTY) throw Error('微信要求手机验证码，请在交互式终端运行 bind');
        const io = createInterface({ input: stdin, output: stdout });
        try { return (await io.question('请输入手机微信显示的绑定验证码：', { signal: deadline })).trim(); }
        finally { io.close(); }
      }
    });
    console.log('已完成扫码绑定。在 ClawBot 聊天里先发一条消息，即可验证会话连通。');
  } finally {
    try { unlinkSync(file); } catch (error) { if (error.code !== 'ENOENT') throw error; }
  }
}
