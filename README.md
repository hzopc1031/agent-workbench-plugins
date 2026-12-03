# Agent Workbench Plugins

Agent 工作台的外部工具插件。每个插件有自己的清单、执行入口和测试。工作台内置工具继续随主程序维护。

| 插件 | 工具 | 登记入口 |
| --- | --- | --- |
| 潜在热点话题 | `pht.run`、`pht.pack`、`pht.save-draft` | [插件说明](plugins/pht/README.md) |
| 麦田栏目交稿 | `editorial.deliver` | [插件说明](plugins/editorial/README.md) |
| 微信 ClawBot 通知 | `clawbot.notify` | [插件说明](plugins/clawbot/README.md) |

在工作台「插件管理」选「登记插件」，填入插件 `plugin.json` 的本机绝对路径并确认预览。插件 ID 保持兼容。重新登记同名插件会切换到新位置，切换前先核对在用工作流、迁移本机状态并做隔离验收。插件和工作台的 Git 仓库分别维护。

## 本地配置

密钥、账号配置、生产排期、稿件、运行日志和数据库留在本机。仓库提供示例与测试数据。插件包内容更新后，需要在工作台重新确认摘要并登记。

微信能力见 [ClawBot 通知插件评估](docs/wechat-clawbot.md)。
