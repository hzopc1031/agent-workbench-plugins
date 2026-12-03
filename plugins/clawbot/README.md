# 微信 ClawBot 通知

直接连接腾讯 iLink，把工作流提供的文本发到扫码绑定的微信账号。可用于任务进度、完成结果、告警或日报。需要 Node.js 24，使用 Node 内置 HTTP 和 SQLite 模块。

## 安装与绑定

1. 在 Agent 工作台的「插件管理」登记本目录的 `plugin.json` 并确认文件摘要。
2. 在插件卡片打开「微信连接」，点「扫码绑定」。扫码后在微信 ClawBot 会话发一条消息。工作台会启动收发进程并显示连接状态。
3. 在工作流里添加「发送微信通知」（`clawbot.notify`），把前序节点的消息正文绑定到 `text`。定时运行入队，手动运行仅预览。

也可用命令行管理同一连接。在本目录运行 `node src/clawbot.mjs bind` 绑定，运行 `node src/clawbot.mjs run` 启动收发进程，运行 `node src/clawbot.mjs status` 查看连接和近期回执。

## 输入

```json
{
  "text": "每日备份已完成。\n共备份 3 个项目。",
  "dedupeKey": "backup:2026-12-03"
}
```

`text` 支持多行，最多 2000 个字符。`dedupeKey` 可选，用于跨轮次去重。同一键沿用首次回执，工作流可为键加用途前缀。省略时按工作台节点运行编号去重。

从 0.1 升级时，在前序步骤将旧通知材料组合为 `text`。已入队的文本和原回执继续使用。

微信接口受理记为 `accepted`，手机送达仍需实测。微信拒收旧会话时保留通知，等绑定账号发来新消息再处理。超时或中断造成的未知结果保留为 `unknown`，避免重复发送。凭据、会话和队列数据库保存在本目录的 `.local/`。

## 验证

在本目录运行 `node --test tests/*.test.mjs`。使用替身接口验收本人扫码、收件人校验、重启续接、会话失效、去重和发送结果。正式接入后应在手机上确认刚聊过和长时间未发消息两种情况下的送达。

- [腾讯公开接口协议](https://github.com/Tencent/openclaw-weixin/blob/main/docs/protocol.md)
- 二维码固定使用 QR 版本 10-L、字节模式和掩码 0。纠错块参数参照 [ZXing QR 版本表](https://github.com/zxing/zxing/blob/master/core/src/main/java/com/google/zxing/qrcode/decoder/Version.java)。
