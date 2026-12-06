# clawbot 插件规则

用 `clawbot.notify` 发「X 草稿已存好」这类通知之前，先读完这一页。

## 通知文字的格式

固定三行，缺一不可（2026-12-06 Liu 定）：

```
AI实战详解 · AI干货
把动作当工具挂给大模型一整年，Reachy Mini 触发还不到 1%
https://x.com/compose/post/unsent/drafts
```

1. 第一行：哪个任务、哪个栏目，中间用「 · 」连起来。
2. 第二行：稿件的标题，最多 36 个字，超出的加「…」。
3. 第三行：X 草稿箱链接 `https://x.com/compose/post/unsent/drafts`。

有回复来源原帖时（定稿带 `sourceReply`），后面再跟两条短链：

```
原帖 https://is.gd/xxxxxx
回复 https://is.gd/yyyyyy
```

不省第一行，不写内部编号（例如「麦田稿件：一串编号」），不把第三行换成别的内容。

## 怎么拼这三行

通知文字一律由工作台 `src/x-links.mjs` 里的 `xDraftReviewNotice` 拼出，不要另写一套。`editorial.deliver` 和 `maitian.x-draft` 返回的 `reviewText` 就是拼好的，直接接到 `text`。

## 不受这三行限制的

失败提醒、进度通知、其他业务消息（出摊贴、打招呼等）不是「草稿已存好」通知，按各自的格式发。

## 为什么有这条规则

2026-12-06「AI 新闻 · 每小时一条」的通知写成了「标题 + 麦田稿件编号」，和别的任务发出来的不一样。原因就是给这个插件供数据的工具自己拼了文字，没有读到这条格式。
