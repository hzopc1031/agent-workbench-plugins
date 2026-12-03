# ClawBot 通知插件评估

2026-12-03。目标是发现值得看的 X 原帖后向手机发送通知。通知包含原帖链接、精选真实评论及链接和一条可复制的拟回复。由用户打开原帖并决定是否回复。

**工作台插件部分改动小。** 沿用已有的 `plugin.json` 和子进程协议。内容 Agent 负责选题、评论筛选和拟回复，通知工具只接收结构化内容，按规范化 X 帖子 ID 跨 Bot 去重，将结果和通道回执保存在工作台。可以先接 AI大佬动态。

**发送适配与手机送达需分别验证。**

| 接入 | 工作量 | 验证重点 |
| --- | --- | --- |
| PushPlus 的 ClawBot 渠道 | 小。适配一个 HTTP 发送与结果查询入口，账号通过扫码绑定 | 刚发过消息能收到。隔天没聊或多条通知后是否仍能收到 |
| 直连官方 iLink 聊天通道 | 中到大。官方 OpenClaw 插件可作为参考。如果直接接入工作台，需要维护扫码、账号连接、持续收消息和会话上下文 | 重启能恢复连接，缺少会话上下文时真实送达情况 |
| PushPlus 服务号或企业微信应用 | 工作台插件接口可以复用。企业微信另有管理员配置 | 手机通知可见、原帖链接可点开或复制、通知去重 |

PushPlus 对其 ClawBot 渠道描述了先发起对话、24 小时和 10 条的限制。腾讯公开协议描述了回复沿用入站的会话令牌，未看到对固定窗口和额度的公开保证。API 受理与手机收到分开记录。未收到前保留审阅记录。第一版建议单独验证微信发送，不把结果登记为 X 评论已发。

- [腾讯微信 ClawBot 插件](https://github.com/Tencent/openclaw-weixin)
- [腾讯发送消息协议](https://github.com/Tencent/openclaw-weixin/blob/main/docs/protocol.md#sendmessage)
- [PushPlus ClawBot 渠道说明](https://pushplus.plus/doc/channel/clawbot.html)
- [腾讯官方插件仓库中的实测问题](https://github.com/Tencent/openclaw-weixin/issues/309)
