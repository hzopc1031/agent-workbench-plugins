# 潜在热点话题

工具保持 `pht.run`、`pht.pack` 和 `pht.save-draft`。先采集和初筛公开话题，再按话题 ID 获取素材包。最后一个工具在本地保存稿件并登记已写。捕获、初筛和登记的数据在本地插件目录的 `data/`、`output/` 和 `logs/`。

- 环境为 Windows 与可从 PATH 找到的 Python 3。无需安装 Python 包。
- 在工作台「插件管理」登记本目录下的 `plugin.json`。
- 可以将 `config.json` 复制成 `config.local.json`，定制来源、代理和阈值。
- 迁移已有安装时先备份并迁移 `data/` 和 `output/`。现有素材索引带绝对路径。迁移后重新运行一次采集和初筛，检查返回的素材索引指向新目录，再切换生产登记。
- 在本插件根目录执行 `python -m unittest discover -s agent-plugin/tests -v`。测试使用临时目录和替身采集器。

初始迁入版本为潜在热点项目 `0adfda6` 的 0.2.0，保留原工具 ID，附带文案体检脚本。
