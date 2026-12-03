const maxMessageLength = 2000;
const maxKeyLength = 160;

export function notification(input, runId = '') {
  if (typeof input?.text !== 'string') throw Error('请提供要发送的文本');
  const text = input.text.replace(/\r\n?/g, '\n').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, '').trim();
  if (!text || Array.from(text).length > maxMessageLength)
    throw Error('通知文本长度应为 1 至 ' + maxMessageLength + ' 个字符');

  if (input.dedupeKey !== undefined) {
    const key = typeof input.dedupeKey === 'string' ? input.dedupeKey.trim() : '';
    if (!key || Array.from(key).length > maxKeyLength || /[\u0000-\u001f\u007f]/.test(key))
      throw Error('去重键须为 1 至 ' + maxKeyLength + ' 个字符的单行文本');
    return { text, key: 'key:' + key };
  }
  return { text, key: typeof runId === 'string' && runId ? 'run:' + runId : undefined };
}
