function originalLink(value) {
  let url;
  try { url = new URL(value); } catch { throw Error('需要可打开的 X 原帖或评论链接'); }
  const allowed = new Set(['x.com','www.x.com','twitter.com','www.twitter.com','mobile.twitter.com']);
  const match = /^\/(?:([a-z0-9_]{1,15})\/status|i\/web\/status|i\/status)\/(\d{1,24})\/?$/i.exec(url.pathname);
  if (url.protocol !== 'https:' || url.username || url.password || url.port || !allowed.has(url.hostname) || !match)
    throw Error('仅接受 X 原帖或单条评论的 HTTPS 链接');
  return { id: match[2], url: 'https://x.com/' + (match[1] ? match[1] + '/status/' : 'i/web/status/') + match[2] };
}

function plain(value, max, label) {
  if (typeof value !== 'string') throw Error(label + '必须为文本');
  const text = value.replace(/[\u0000-\u0009\u000b-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, ' ').trim();
  if (!text || Array.from(text).length > max) throw Error(label + '长度应为 1 至 ' + max + ' 字');
  return text;
}

export function notification(input) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw Error('缺少通知材料');
  const source = originalLink(input.sourceUrl);
  const title = plain(input.title, 100, '标题');
  const summary = plain(input.summary, 300, '原帖看点');
  const reply = plain(input.replyDraft, 500, '拟回复');
  if (!Array.isArray(input.comments) || input.comments.length > 3) throw Error('精选评论须为数组，最多 3 条');
  const seen = new Set();
  const comments = input.comments.map(item => {
    const comment = originalLink(item?.url);
    if (comment.id === source.id || seen.has(comment.id)) throw Error('评论链接重复或指向原帖');
    seen.add(comment.id);
    return plain(item.author, 80, '评论作者') + ' · ' + plain(item.summary, 220, '评论摘要') + '\n' + comment.url;
  });
  const message = ['X 原帖提醒 · ' + title, source.url, summary,
    comments.length ? '精选评论\n' + comments.join('\n\n') : '本轮没有可核验的精选评论。',
    '拟回复（请自行决定是否发送）\n' + reply].join('\n\n');
  return { id: source.id, text: message };
}
