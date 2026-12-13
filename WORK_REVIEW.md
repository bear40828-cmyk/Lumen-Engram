# Lumen-Hooks 代码审阅说明

这是 2026-12-14 的源码快照。建议先读 README.md、importers/IMPORT.md 和 integrations/HOOKS.md。压缩包只带示例配置，未包含本机钩子注册文件、密钥、真实聊天、数据库或备份。

## 建议重点检查

1. import_records.py 和 importers/ 负责解析外部记录、区分说话人、打码、去重和归档。请检查缺失时间戳及重复导入时的行为。
2. extract/distill_slice.py 和 extract/from_evidence.py 负责导入聊天的选句和校验。模型选句，程序根据消息编号、说话人和原文还原整句。消息缺少发生时间时保留空值。
3. value_gate.py 和 tests/test_import_distill.py 包含新加的 assessment 类别。用户对具体对象的评价可按 episodic 类型保留为候选。请检查是否会漏掉有用的评价，或把短期状态误当成长期偏好。
4. 可以用合成数据检查多行文本、Markdown 强调符号、否定句、转述和身份纠正。请区分模型没选中、程序过滤和检索没命中这三种情况。

## 功能设置

双击「功能设置.cmd」打开分组面板。19 项开关只保存改动。环境变量覆盖的配置只读。请检查 settings_panel.py 和 tests/test_settings_panel.py。

## 自动召回开关

双击「召回开关.cmd」或运行 python recall_switch.py status。该开关只控制逐条自动召回，详见 integrations/HOOKS.md。

## 本地验证

在解压后的项目根目录执行以下命令，使用内存数据库及模拟模型，无需真实 API Key。

    python -B -X utf8 -m unittest tests.test_import_distill -v
