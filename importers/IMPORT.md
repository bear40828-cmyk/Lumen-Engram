# Lumen 聊天与记忆导入

已有 Lumen-Hooks 安装可将增量包里的 `import_records.py` 和 `importers/` 放在 `recall.py` 旁边，保留原来的数据库、钩子和配置。已有 Muse 导入版请先备份旧模块，再一起替换这两项。完整源码包已包含上述文件。不要把真实导出和归档提交到 Git。已安装的项目请在根目录的 .gitignore 里加上 `imports/`。

## 先用副本试跑

在 Lumen 根目录打开终端，用安装 Lumen 时的 Python 运行。下面的命令先预览，再选前 100 条本人消息写进独立测试库，最后检查整理计划。输入文件名换成本地实际路径。预览不会建库、归档、写打码日志或调用模型。

```powershell
python import_records.py --source chatgpt "export.zip" --user-only --limit 100 --db trial.db --dry-run
python import_records.py --source chatgpt "export.zip" --user-only --limit 100 --db trial.db
python -m extract.distill_slice --plan --db trial.db
```

正式导入前备份目标库，预览与正式运行使用相同的筛选条件和目标库。数据库依次取 `--db`、环境变量 `ENGRAM_DB`、项目根目录的 `engram.db`。归档默认在 `ENGRAM_HOME/imports/`，可用 `--archive-dir` 指定私有目录。

## 支持的输入

| --source | 文件 | 处理方式 |
|---|---|---|
| chatgpt | ZIP、会话 JSON、数字分片 | 取 current_node 活跃路径。缺失时只接受唯一末端。跳过隐藏消息、发往工具的内容和非文本部件 |
| claude | ZIP 或包含 chat_messages 的 JSON | 识别 human、assistant，优先读 text，再取 content 的文本块 |
| jsonl | 每行一个 JSON 对象，含 role 和字符串 content | 可带 conversation_id、id、timestamp。导入助手消息须指定 `--assistant-actor gpt`、`claude` 或本机第三方助手标签 |
| md | Markdown 列表或段落 | 用 `--bank` 命名来源，默认用文件名去掉扩展名 |
| mem0 | JSON 数组或带 results 数组的对象 | 读取 memory、id、created_at 或 updated_at |

```powershell
python import_records.py --source claude "claude.zip" --since 2025-01-01 --until 2026-01-01 --dry-run
python import_records.py --source jsonl "chat.jsonl" --assistant-actor gpt --dry-run
python import_records.py --source md "MEMORY.md" --bank notes --dry-run
python import_records.py --source mem0 "mem0.json" --dry-run
```

日期按 UTC 处理，可显式带时区。起点包含，终点不包含；指定时间范围时跳过没有有效时间的记录。`--limit` 在筛选后、去重前计数，重复运行相同上限不会自动翻页。

## 入库与召回

- 聊天只进入 evidence。普通导入首次写聊天前，若目标库没有蒸馏基线，就将它设成写入前的最大证据 ID。已有基线保持不变。已有的历史积压需要单独评估。请勿在导入后强制重设基线。
- 导入本身不调用模型。历史聊天可能立即符合蒸馏条件，已运行的后台整理任务可能把入库文本发给配置的模型并产生费用。只想本地存档请加 `--archive-only`。该模式写 external，重复导入不会把已存档的记录转为普通聊天。先试用时建议使用独立库。
- `--user-only` 仅保留本人消息。它和 `--archive-only` 都仅用于聊天。聊天入库后还需要原有蒸馏流程产出事实，召回钩子才能按事实检索。
- Markdown 和 mem0 作为二手资料保存，使用 system 证据、secondary 分级、import 命名空间和待核候选，置信度上限 0.4，保留原有防回声检查。
- 本次新增内容按会话和批次归档为打码后的 JSON 数组或 JSONL。只保存定位符、角色、时间和正文，分批导入不覆盖旧文件。识别出的常见密钥会打码，仍需保护其他私密内容。原导出请自行安全保留。旧版已生成的原始归档不会被自动清理。
- 证据按定位符和内容哈希去重，成品记忆还按同一来源的有效正文去重。缺会话 ID 时使用内容指纹，跨版本导出若 ID 或结构变化，可能再次导入。现有来源校验器不支持这些外部定位符，证据保留 unverified。

## 验证范围

仅用合成导出测试。真实平台不同版本、超大导出和附件未验证。ZIP 逐分片读取，解析结果仍占内存。未实现成品记忆确认晋升和跨来源语义去重。

```sh
python -m unittest tests.test_importers tests.test_import_integrity -v
```
