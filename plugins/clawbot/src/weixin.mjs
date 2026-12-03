import { randomBytes } from 'node:crypto';

const fixedOrigin = 'https://ilinkai.weixin.qq.com';
const version = '3.0.0-beta-1';
const baseInfo = { channel_version: version, bot_agent: 'AgentWorkbench/0.1' };

export class WeixinError extends Error {
  constructor(message, { code, reason } = {}) {
    super(message);
    this.code = code;
    this.reason = reason;
  }
}

export function tencentOrigin(raw = fixedOrigin) {
  const url = new URL(raw.startsWith('https://') ? raw : 'https://' + raw);
  if (url.protocol !== 'https:' || url.port || url.username || url.password ||
      !(url.hostname === 'weixin.qq.com' || url.hostname.endsWith('.weixin.qq.com')) ||
      url.pathname !== '/' || url.search || url.hash)
    throw new WeixinError('微信返回了无效的服务地址', { reason: 'invalid_origin' });
  return url.origin;
}

export function makeWeixinClient({ fetcher = fetch } = {}) {
  async function request(origin, endpoint, { method = 'POST', body, token, timeout = 18000, signal } = {}) {
    const headers = {
      'Content-Type': 'application/json', 'iLink-App-Id': 'bot',
      'iLink-App-ClientVersion': String((3 << 16) | (0 << 8) | 0)
    };
    if (method === 'POST') {
      headers.AuthorizationType = 'ilink_bot_token';
      const uin = randomBytes(4).readUInt32BE();
      headers['X-WECHAT-UIN'] = Buffer.from(String(uin)).toString('base64');
    }
    if (token) headers.Authorization = 'Bearer ' + token;
    let response, result;
    try {
      const timeoutSignal = AbortSignal.timeout(timeout);
      response = await fetcher(new URL(endpoint, tencentOrigin(origin)), {
        method, headers, redirect: 'error',
        signal: signal ? AbortSignal.any([signal, timeoutSignal]) : timeoutSignal,
        ...(body !== undefined && { body: JSON.stringify(body) })
      });
      if (!response.ok) throw new WeixinError('微信接口返回 HTTP ' + response.status, { reason: 'http', code: response.status });
      result = await response.json();
    } catch (error) {
      if (error instanceof WeixinError) throw error;
      throw new WeixinError('微信接口未取得有效响应', { reason: 'transport' });
    }
    if (!result || typeof result !== 'object' || Array.isArray(result))
      throw new WeixinError('微信接口响应格式错误', { reason: 'transport' });
    const code = [result.ret, result.errcode].find(value => Number.isInteger(value) && value !== 0);
    if (code !== undefined) throw new WeixinError('微信接口拒绝请求，代码 ' + code, { reason: 'weixin', code });
    return result;
  }

  const authenticated = (account, endpoint, body, options) => request(account.origin, endpoint, {
    ...options, token: account.token, body: { ...body, base_info: baseInfo }
  });

  return {
    async getQr(signal) {
      const result = await request(fixedOrigin, '/ilink/bot/get_bot_qrcode?bot_type=3', { body: { local_token_list: [] }, signal });
      if (typeof result.qrcode !== 'string' || !result.qrcode ||
          typeof result.qrcode_img_content !== 'string' || !result.qrcode_img_content)
        throw new WeixinError('微信未返回绑定二维码', { reason: 'protocol' });
      return { id: result.qrcode, content: result.qrcode_img_content };
    },
    qrStatus(qr, { origin = fixedOrigin, pin, signal } = {}) {
      const params = new URLSearchParams({ qrcode: qr });
      if (pin) params.set('verify_code', pin);
      return request(origin, '/ilink/bot/get_qrcode_status?' + params, { method: 'GET', timeout: 38000, signal });
    },
    updates(account, cursor, signal) {
      return authenticated(account, '/ilink/bot/getupdates', { get_updates_buf: cursor }, { timeout: 45000, signal });
    },
    async sendText(account, { text, clientId, contextToken }, signal) {
      const response = await authenticated(account, '/ilink/bot/sendmessage', {
        msg: {
          from_user_id: '', to_user_id: account.owner, client_id: clientId,
          message_type: 2, message_state: 2, context_token: contextToken,
          item_list: [{ type: 1, text_item: { text } }]
        }
      }, { timeout: 12000, signal });
      if (response.ret !== 0 && !response.message_id)
        throw new WeixinError('微信未明确接受这条消息', { reason: 'transport' });
      return { messageId: typeof response.message_id === 'string' ? response.message_id : null };
    }
  };
}
