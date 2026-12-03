import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

// The local Maitian installation owns the account routing, profile validation,
// editor text reader and cleanup. Load it only for an inconclusive draft check.
function sourceModules() {
  if (!process.env.MAITIAN_REPO) throw Error('请将 MAITIAN_REPO 指向麦田源码目录，以便重新核验。');
  return pathToFileURL(path.join(path.resolve(process.env.MAITIAN_REPO), 'src') + path.sep);
}

async function waitFor(check, message) {
  for (let i = 0; i < 24; i++) {
    const value = await check();
    if (value) return value;
    await delay(400);
  }
  throw Error(message);
}

// This function runs inside an owned, account-checked X drafts page.
function draftRow(prefix, open) {
  if (location.href !== 'https://x.com/compose/post/unsent/drafts') return null;
  const rows = [...document.querySelectorAll('[role="dialog"] button[role="button"]')]
    .filter(row => row.getClientRects().length && getComputedStyle(row).visibility === 'visible'
      && row.innerText.replace(/\s+/gu, '').startsWith(prefix));
  if (rows.length !== 1) return { matches: rows.length };
  const row = rows[0];
  if (open) {
    row.scrollIntoView({ block: 'center' });
    const box = row.getBoundingClientRect();
    if (!row.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2))) return null;
    row.click();
  }
  return { matches: 1, previewLength: [...row.innerText].length };
}

export async function readMaitianXDraft({ account, manuscript, imageCount = 0 }) {
  const source = sourceModules();
  const load = name => import(new URL(name, source));
  const [{ sharedXRoute }, { connectDedicatedBrowser, editorView }, { withOwnedXPage }, { visibleXIdentity }] =
    await Promise.all(['x-shared-routes.mjs','x-draft-editor.mjs','x-shared-browser.mjs','l1-x-dom.mjs'].map(load));
  const route = sharedXRoute('peanut');
  if (account !== 'PeanutPair' || route.handle !== account || route.port !== 9336) throw Error('麦田的 Peanut 专用入口未核实');
  const prefix = [...manuscript.replace(/\s+/gu, '')].slice(0, 48).join('');
  // This recovery is for long, truncated previews. Never select a short UI label.
  if ([...prefix].length < 16) throw Error('稿件过短，无法用摘要唯一定位');
  const browser = await connectDedicatedBrowser(route.profile, route.port);
  try {
    return await withOwnedXPage(browser, async page => {
      async function identity(url) {
        const actual = await page.evaluate(visibleXIdentity);
        if (actual.login || (actual.handle && actual.handle.replace(/^@/, '').toLowerCase() !== account.toLowerCase()))
          throw Error('草稿核验窗口的当前账号不符');
        return actual.url === url && actual.handle;
      }
      const home = 'https://x.com/home', drafts = 'https://x.com/compose/post/unsent/drafts';
      await page.goto(home);
      await waitFor(() => identity(home), '未核实 Peanut 登录身份');
      await page.goto(drafts);
      await waitFor(() => identity(drafts), '未核实 Peanut 草稿箱');
      const candidate = await waitFor(async () => {
        const row = await page.evaluate(draftRow, prefix, false);
        if (row?.matches > 1) throw Error('有多个草稿摘要与本篇相同');
        return row?.matches === 1 && row;
      }, '草稿箱没有唯一匹配的摘要');
      const opened = await page.evaluate(draftRow, prefix, true);
      if (opened?.matches !== 1) throw Error('草稿候选发生变化');
      await waitFor(() => identity('https://x.com/compose/post'), '重开草稿后的账号或页面未核实');
      const view = await waitFor(async () => {
        const state = await page.evaluate(editorView, '[data-testid="tweetTextarea_0"]',
          'input[type="file"][data-testid="fileInput"]', null, manuscript, imageCount);
        return state?.ready && state.textMatches === true && state.imageCount === imageCount && state;
      }, '重开草稿后的正文或附件与麦田稿件不符');
      return { account, textMatches: view.textMatches, imageCount: view.imageCount,
        previewLength: candidate.previewLength, checkedAt: new Date().toISOString() };
    });
  } finally { browser.close(); }
}
