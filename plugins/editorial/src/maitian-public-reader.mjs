import { setTimeout as delay } from 'node:timers/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

// X may visually wrap a URL across lines and show an ellipsis or omit www.
// Keep all surrounding text verbatim. Restore only independently verified links.
export async function canonicalPostText(tokens, expected, lookup) {
  const original=new Set(expected.match(/https?:\/\/[^\s<>"\u3000]+/g) ?? []);
  const links={}, parts=[];
  for (const token of tokens) {
    if (typeof token.t==='string') { parts.push(token.t); continue; }
    const href=token.href;
    const destination=original.has(href)?href:/^https:\/\/t\.co\/[a-zA-Z0-9]+$/.test(href)?await lookup(href):null;
    if (!original.has(destination)) throw Error('原帖链接的实际目标与定稿不一致');
    links[href]=destination; parts.push(destination);
  }
  if (parts.join('')!==expected) throw Error('公开原帖与定稿全文不一致');
  return {text:expected,links};
}

function visibleTokens(url) {
  const articles=[...document.querySelectorAll('article')].filter(a=>a.getClientRects().length &&
    [...a.querySelectorAll('time')].some(t=>t.closest('article')===a && t.closest('a')?.href===url));
  if (articles.length!==1) return null;
  const body=[...articles[0].querySelectorAll('[data-testid="tweetText"]')].find(e=>e.closest('article')===articles[0] &&
    !e.closest('[data-testid="quoteTweet"],div[role="link"]'));
  if (!body) return null;
  const tokens=[];
  function walk(n) {
    if (n.nodeType===3) { tokens.push({t:n.textContent}); return; }
    if (n.nodeType!==1) return;
    const s=getComputedStyle(n);
    if (s.display==='none'||s.visibility==='hidden') return;
    if (n.tagName==='A') {tokens.push({href:n.href});return;}
    if (n.tagName==='BR') {tokens.push({t:'\n'});return;}
    if (n.tagName==='IMG') {if(n.src.includes('/emoji/'))tokens.push({t:n.alt});return;}
    for(const c of n.childNodes) walk(c);
  }
  walk(body);return tokens;
}

export async function readMaitianPublicPost({account,manuscript,imageCount,url,submissionIntentAt}) {
  if (!process.env.MAITIAN_REPO) throw Error('请将 MAITIAN_REPO 指向麦田源码目录，以便重新核验。');
  const base = pathToFileURL(path.resolve(process.env.MAITIAN_REPO, 'src') + path.sep);
  const load=name=>import(new URL(name+'.mjs',base));
  const [{sharedXRoute},{withSharedXBrowser},{xPublishedCards,expandXPost,publicationMatches},{visibleXIdentity}]=
    await Promise.all(['x-shared-routes','x-shared-browser','x-publication-proof','l1-x-dom'].map(load));
  const route=sharedXRoute('peanut');
  if (account!==route.handle||route.port!==9336||!url.startsWith('https://x.com/'+account+'/status/')||!/^\d+$/.test(url.split('/status/')[1])) throw Error('原帖地址或账号路由不符');
  const cleanup=[];
  const proof=await withSharedXBrowser(route,async page=>{
    await page.goto(url);
    for(let i=0;i<16;i++){
      const identity=await page.evaluate(visibleXIdentity);
      if(identity.login) throw Error('原帖核验账号尚未登录');
      const cards=(await page.evaluate(xPublishedCards)).filter(c=>c.url===url);
      if(identity.handle?.replace(/^@/,'').toLowerCase()===account.toLowerCase() && identity.url===url && cards.length===1){
        const c=cards[0];
        if(c.truncated)await page.evaluate(expandXPost,url);
        else {
          const tokens=await page.evaluate(visibleTokens,url);
          if(tokens?.length){
            const htmlLinks=tokens.filter(t=>t.href).map(t=>t.href);
            if(JSON.stringify(htmlLinks)!==JSON.stringify(c.links.map(l=>l.href)))throw Error('原帖可见链接已变化');
            const {text,links}=await canonicalPostText(tokens,manuscript,async href=>{
              const response=await fetch(href,{method:'HEAD',redirect:'manual',signal:AbortSignal.timeout(8000)});
              return response.status>=300&&response.status<400?response.headers.get('location'):null;
            });
            if(publicationMatches([{...c,text}],{account,text:manuscript,imageCount,submissionIntentAt}).length!==1)throw Error('原帖身份、发表时间或附件数量未核实');
            return {publicVerified:true,account,url,imageCount,links,verifiedAt:new Date().toISOString()};
          }
        }
      }
      await delay(400);
    }
    throw Error('未取得唯一、可核验的公开原帖');
  },{onCleanup:c=>cleanup.push(c)});
  if(!cleanup.length||cleanup.some(v=>!v.closed))throw Error('原帖已核对，但未确认本轮查看页关闭');
  return {...proof,cleanup};
}
