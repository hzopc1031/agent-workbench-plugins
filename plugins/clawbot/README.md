# 微信 ClawBot 通知

直接连接腾讯 iLink。工作流交付原帖链接、精选评论和拟回复，收件人为本人扫码绑定的微信账号。需要 Node.js 24。使用 Node 内置 HTTP 和 SQLite 模块。

## 安装与绑定

1. 在 Agent 工作台的「插件管理」登记本目录的 `plugin.json` 并确认文件摘要。
2. 在本目录运行 `node src/clawbot.mjs bind`。打开终端显示的本地 SVG，用手机微信扫描。若微信显示绑定验证码，在同一终端输入手机上的数字。二维码文件在结束时清理。
3. 在终端运行 `node src/clawbot.mjs run`，并在微信 ClawBot 会话发一条消息。后台保留最新会话信息，处理待发队列。进程停止时，通知继续留在本机。用 `node src/clawbot.mjs status` 查看绑定、运行状态和近期回执。
4. 在选题通过的分支上添加 `clawbot.notify`。把 Agent 的命名输出 `notice` 绑定到插件的 `notice` 输入。工作台定时触发时进入微信队列，画布手动运行时预览，不写入待发队列。

```json
{
  "sourceUrl": "https://x.com/example/status/123456789",
  "title": "为什么值得看",
  "summary": "简述原帖提供了什么可核实的信息",
  "comments": [
    {"author": "评论作者", "summary": "值得看的原因", "url": "https://x.com/example/status/123456790"}
  ],
  "replyDraft": "可以复制的拟回复"
}
```

评论没有可核验链接时用空数组。插件按原帖 ID 去重。后台接口受理记为 `accepted`，手机收到需实测。微信拒收旧会话时保留原通知，等新的本人入站消息再处理。网络超时或进程中断造成的未知发送结果保留为 `unknown`，自动流程不会重复发送。凭据、会话和队列数据库留在本目录的 `.local/`。

## 验证

在本目录运行 `node --test tests/*.test.mjs`。使用替身接口验收本人扫码、收件人校验、重启续接、会话失效、去重和发送结果。正式接入后应在手机上确认刚聊过和长时间未发消息两种情况下的送达。

- [腾讯公开接口协议](https://github.com/Tencent/openclaw-weixin/blob/main/docs/protocol.md)
- 二维码固定使用 QR 版本 10-L、字节模式和掩码 0。纠错块参数参照 [ZXing QR 版本表](https://github.com/zxing/zxing/blob/master/core/src/main/java/com/google/zxing/qrcode/decoder/Version.java)。
