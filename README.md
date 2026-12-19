# Lumen Engram · 长明

**Lumen 是一个为长期对话设计的本地记忆系统。** 它让助手在新窗口接上最近的进展，在需要时找回久远的细节，也让你能查清一条记忆来自哪次对话、说话人是谁。

记忆有明有暗。随着时间推移，一件事可以从近况里淡出，原话仍然留在库里。

Lumen 把近期背景和长期记录分开管理。新信息能改变助手对当下的判断，同时保留过去的经历。你可以查看依据、纠正错误，也可以决定哪些内容还值得带进下一次对话。

[记忆机制](#记忆机制) · [安装](#安装) · [接入助手](#接入助手) · [日常设置](#日常设置) · [历史导入](#历史导入) · [模型与数据边界](#模型与数据边界) · [维护与恢复](#维护与恢复) · [验证与排查](#验证与排查)

## 记忆机制

### 不同时间尺度的记忆

| 层次 | 保留的内容 | 如何进入对话 |
| --- | --- | --- |
| 工作记忆 | 当前目标、在办事项和话题 | 助手通过 MCP 读取、更新和结束任务 |
| 近期记忆 | 近况、变化、尚未聊完的话题、明确纠正和用户直接表达的感受 | 在新窗口首轮提供一份简短背景 |
| 长期记忆 | 有出处的经历、偏好、决定、约定和规则 | 根据当前问题检索相关条目 |
| 原始证据 | 消息正文、说话人、来源位置、发生时间和采集时间 | 核对记忆、追溯出处、重新整理时读取 |

主库采用 SQLite。`evidence` 保存原话，`facts` 保存可单独检索的记忆，`fact_evidence` 记录二者的关系。一条记忆可以有多份证据，同一段对话也可以支持多条记忆。

**说话人、记忆描述的对象和确认状态分别记录。** 助手提出的建议、用户亲口表达的偏好、双方确认的约定，需要不同的证据。Lumen 在抽取和写入时核对归属，在召回时识别转述，降低模型反复引用自己的说法、最终把它当成用户事实的风险。

### Dreaming · 跨窗口的近期记忆

Dreaming 在对话结束后整理最近发生的事。它以客户端、工作目录和会话身份划分范围，同一范围内的多个窗口可以共同更新一份摘要。切换窗口后，助手可以在收到第一条真人消息时获得近期背景，无需用户先说出检索关键词。

**Dreaming 默认关闭。** 开启后，后台整理会调用 DeepSeek Flash 并产生费用。新窗口读取已有摘要时不会再次调用整理模型。

| 环节 | 当前实现 |
| --- | --- |
| 触发 | 原生采集完成后等待约 5 分钟，合并期间新增的内容。每份安装按本地自然日最多尝试一次 |
| 输入 | 上次摘要和最近 14 天内尚未处理的用户原话。每批最多扫描 100 条，原话合计不超过 12,000 字 |
| 输出 | 最多 8 项，每项最多 90 字，关联来源编号、日期和内容指纹。摘要与处理进度保存在 `.lumen-hooks/dreaming.sqlite` |
| 更新 | 有合适的新材料才调用模型。调用失败或输出校验失败时保留原摘要和进度，等待后续触发 |
| 淡出 | 读取时重新检查来源和时效。超过 14 天的条目退出近期摘要，原始证据继续保留 |

摘要独立于长期事实，模型生成的归纳不会自动获得「已确认」状态。助手答复、工具输出和历史导入队列不参与这条后台整理流程。

开场时，Lumen 还会优先提供近期明确的更正。开启 Dreaming 后，可同时带入同一范围内最多 3 条已确认的置顶事实。没有这些背景时，原生交接可以读取同一范围内上一个窗口最近 4 条对话，限 14 天内、合计 1,200 字。交接摘录保留双方的说话人标签。

### 分级召回

Lumen 在用户提交消息时判断是否需要访问长期记忆。常见问候和简单应答可以跳过检索。其余消息按内容选择检索深度。

- **本地检索**使用 SQLite FTS5、中文双字与三字匹配、专名索引。已有明确命中时，直接使用本地结果。
- **混合检索**在提问或要求回忆、且本地匹配不足时补充向量结果，合并不同来源的候选。
- **深度检索**处理历史时间、原话和事件细节等追问。根据模型配置按需改写查询、精排候选。

自动召回会检查说话人归属、有效状态、过时标记和近期重复注入，每轮最多附带两条长期记忆。近期摘要和窗口交接另计。命令行与 MCP 支持主动查询，不受自动注入条数的限制。

### 纠正与时间变化

过去成立的内容，今天可能已经改变。Lumen 在两个时间点处理这类变化。

**对话当下**，原生适配器在本地检查当前消息和近期短消息中的明确纠正。对能识别的现居变化，询问当前住址时优先提供最新用户原话，并抑制冲突的旧住址。这个过程无需等待 Dreaming。当前规则只覆盖部分表达，无法识别所有领域的纠正。

**长期整理时**，切片蒸馏可以调用配置好的模型判断新旧记录是否描述同一件事。初判命中的冲突可交给第二个模型复核。自动流程给旧记录加上「可能过时」标记，保留原文和历史状态。Codex 与 DSH 的原生本地提取不会触发这条模型比对流程。

`candidate` 表示待核，仍可能被召回。`confirmed` 表示已确认。`uncertain`、`superseded` 和 `invalid` 分别用于存疑、已有替代和失效的记录。来源校验可以确认依据在哪里，记忆是否准确、是否仍然适用，还需要结合原文和时间判断。

## 安装

需要 Python 3.10 或更高版本，以及支持 FTS5 和 trigram 的 SQLite。图形设置面板使用 Tk。以下命令从仓库根目录运行。

```sh
git clone https://github.com/bear40828-cmyk/Lumen-Engram.git
cd Lumen-Engram
```

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install PyYAML numpy
```

**macOS / Linux**

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install PyYAML numpy
```

初始化本地数据库并检查状态。

```sh
python recall.py --stats
python recall_switch.py status
```

首次运行会创建 `engram.db`。空库的证据和事实数量为零，自动召回总开关默认显示 `on`。此时尚未向客户端注册钩子，也没有开始采集。建库、笔记导入和本地关键词检索无需 API 密钥。

## 接入助手

Lumen 提供两种接入方式。**Hook** 在客户端指定的时机自动补充上下文。**MCP** 把检索、追溯和维护能力交给助手主动调用。两者可以配合使用，同一客户端只需注册一个逐轮召回入口。

| 客户端 | 入口 | 支持范围 |
| --- | --- | --- |
| Codex 桌面版与本地 CLI | [项目钩子](integrations/setup_hooks.py) | 自动召回、原生采集、首轮交接、Dreaming |
| DeepSeek Harness | [DSH 原生插件](integrations/dsh-lumen.mjs) | 标准主会话支持原生采集和交接，读取压缩会话需要 `zstandard` |
| Claude Code | [逐轮召回](hooks_engram_recall.py) · [窗口交接](hooks_handoff_inject.py) | 可读取交接笔记，历史 JSONL 另走采集和切片蒸馏 |
| 支持 stdio MCP 的客户端 | [本地 MCP 服务](mcp_server.py) | 主动查询、展开证据、管理任务与记忆 |
| 仅支持远程 MCP 的网页或手机端 | 需另行部署可访问的远程服务 | 能力取决于服务端开放的工具，连接 MCP 本身不会触发本地首轮注入 |

### Codex 项目钩子

从 Lumen 安装目录运行。`--workspace .` 会把钩子装到当前仓库。要接入其他项目，请将两条命令中的 `.` 换成目标项目的绝对路径。

```sh
python integrations/setup_hooks.py codex --workspace . --trace
python integrations/setup_hooks.py codex --workspace . --trace --apply
```

第一条预览注册内容，第二条写入项目配置。核对解释器和脚本路径，在客户端信任对应钩子，重新打开项目会话。开启采集后，适配器会核对会话身份、目录和消息时间，读取本轮用户消息与最终答复，跳过工具输出、推理过程和可识别的凭据。

其他客户端的安装、工作区限制、夜间快照、日志与回滚步骤见[接入与验收指南](integrations/HOOKS.md)。

### 本地 MCP 服务

将客户端的 stdio 启动命令设为虚拟环境中 Python 的绝对路径，参数为 `mcp_server.py` 的绝对路径，工作目录设为 Lumen 安装目录。

| 工具 | 用途 |
| --- | --- |
| `engram_stats`、`engram_route` | 查看库内统计和路由判断 |
| `engram_recall`、`engram_think` | 直接查找或深入检索 |
| `engram_expand` | 根据记忆编号展开全文 |
| `engram_wm` | 维护目标、任务进度和话题 |
| `engram_pin`、`engram_stance` | 置顶，或记录认同、否认与悬置 |
| `engram_remember` | 经授权后写入助手自己的待核记忆 |

## 日常设置

Windows 双击 [功能设置.cmd](功能设置.cmd)，也可以在虚拟环境中运行 `python settings_panel.py`。先在「客户端与模型」选择 Codex 或 DSH，再按需打开日常功能。

| 开关 | 新安装默认 | 控制范围 |
| --- | --- | --- |
| 自动采集 | 关 | 保存所选客户端的新对话，并在本地提取明确偏好与决定 |
| 自动召回 | 开 | 在已接入的客户端按需检索，控制原生窗口的近期背景与交接摘录 |
| Dreaming | 关 | 采集后调用模型整理近期记忆 |
| 助手主动写入 | 关 | 向本地 MCP 开放 `engram_remember` |

- **暂停召回**可以直接运行 `python recall_switch.py off`，恢复用 `python recall_switch.py on`。它与面板共用同一份状态，不影响自动采集、手动查询和已单独注册的文件交接。
- **停止后台整理**请关闭 Dreaming。关闭自动召回不会停止已启用的采集和整理。
- **限制写入权限**时要单独检查 MCP 的工具列表。关闭助手主动写入后，工作记忆、置顶和表态工具仍可修改数据。远程服务需独立授权。
- **隔离不同助手**请为每个助手准备独立安装目录与数据库。切换客户端只会改变采集来源，已有长期记忆仍在同一份库中。

## 历史导入

先根据数据结构选择入口。聊天保留双方的发言顺序和原话，整理后的笔记则直接作为外部来源的候选记忆。

| 输入格式 | `--source` | 导入方式 |
| --- | --- | --- |
| ChatGPT 导出 ZIP 或会话 JSON | `chatgpt` | 沿当前会话分支取文本，过滤隐藏消息和工具内容 |
| Claude 会话导出 | `claude` | 读取 `chat_messages` 并区分说话人 |
| 逐行 JSON 聊天 | `jsonl` | 读取 `role` 和 `content`，有助手发言时通过 `--assistant-actor` 指定身份 |
| Markdown 笔记 | `md` | 按列表项和段落提取候选，支持 `--bank` 标注来源 |
| mem0 导出 | `mem0` | 保留二手来源，限制置信度 |

**用 Markdown 保存的聊天记录需要先按说话人和轮次转换。** 直接使用 `md` 会把段落当成笔记，破坏对话归属。

### 从原话到长期记忆

1. **预览。** `python import_records.py --help` 查看参数。指定来源和文件，先加 `--dry-run` 检查解析量、角色和时间范围。用 `--limit`、`--since`、`--until` 或 `--user-only` 控制范围。
2. **导入。** 确认后去掉 `--dry-run`。建议首次使用 `--db` 和 `--archive-dir` 指定独立试验库与归档目录。聊天先写入证据，此时事实数量可以为零。只想存档时使用 `--archive-only`，记录将跳过切片蒸馏。
3. **查看计划。** 运行 `python -m extract.distill_slice --plan`。如果导入时指定了试验库，后续蒸馏命令必须带上同一个 `--db`。默认等待会话安静 3 小时，较早的历史消息可能立即到期。
4. **蒸馏。** 配置抽取模型并确认待处理范围后，运行 `python -m extract.distill_slice --apply`。这一步会向模型发送待处理片段并产生费用。用 `python -m extract.distill_slice --audit` 查看积压、退避和失败记录。

`--limit` 只限制本次导入读取的数量，重复运行会重新检查同一批。它不限制蒸馏时处理的已有积压。导入前请核对目标库，导入后避免强制重置蒸馏基线，否则可能跳过已导入的记录。

具体格式、去重和归档规则见[导入指南](importers/IMPORT.md)。

## 模型与数据边界

**数据库在本机。哪些内容会离开本机，取决于接入的客户端和启用的模型服务。** 自动注入的记忆会随对话进入当前客户端的模型上下文。即便所有检索都在本地完成，也要考虑客户端如何处理收到的内容。

| 功能 | 可能发送的内容 | 配置位置 |
| --- | --- | --- |
| Dreaming | 近期用户原话与上次摘要 | `.lumen-hooks/deepseek.env` 中的 `DIGEST_API_KEY`，固定调用 DeepSeek 官方 `deepseek-flash` |
| 历史聊天蒸馏 | 待处理消息片段 | `.env` 中的 `EXTRACT_MODEL` |
| 新旧比对、冲突复核 | 新候选和相关旧记录 | `TIMELINE_MODEL`、`TIMELINE_CONFIRM_MODEL` |
| 深度查询改写、模型精排 | 当前查询、部分近期对话或候选记忆 | `REWRITE_MODEL`、`RERANK_MODEL`、`RERANK_FLASH_MODEL` |
| 向量检索 | 建索引的文本或查询词 | 环境变量或 `.env.jev` 中的 `CF_ACCOUNT_ID`、`CF_API_TOKEN` |
| 夜间归纳、交接笔记生成 | 相近记忆或选取的会话片段 | `CLUSTER_MODEL`、`HANDOFF_MODEL`，单独运行 |

常规模型配置参考 [.env.example](.env.example)。在本机 `.env` 中填写 `DIGEST_BASE_URL`、`DIGEST_API_KEY` 和所需用途的模型名。主路由使用完整的 Chat Completions 地址。通用模型 `DIGEST_MODEL` 可能被多个用途继承，配置 `FALLBACK_*` 后部分失败请求可能转到备用服务商。设置面板只检查配置，不验证接口权限、网络或余额。

身份标签与别名见 [persona.env.example](persona.env.example)。已使用的库应保持说话人标签一致。不要公开 `.env`、`persona.env`、`.lumen-hooks/`、数据库、原始导出、归档、备份或日志。凭据过滤无法识别所有个人信息。

## 维护与恢复

**先核对出处。** 在项目根目录运行 `python recall.py "关键词" --why`，查看命中条目、来源位置和关联原话。`python recall.py --pinned` 列出置顶项。命令行默认查询当前安装的 `engram.db`。

**再判断应该改什么。** 抽错了就核对原话和说话人，收起错误候选。情况发生变化时保留旧证据，补上带时间的新说法。任务完成后更新工作记忆。仅仅不想在对话中看到某段内容时，可以先暂停自动召回。

### 备份与人工整理

批量操作前用 SQLite 的备份接口创建一致副本。以下命令只备份主库并检查副本完整性。配置、原始归档和近期摘要需另行保管。

```sh
python -c "import sqlite3,datetime,pathlib; d=pathlib.Path('backups'); d.mkdir(exist_ok=True); p=d/datetime.datetime.now().strftime('engram-%Y%m%d-%H%M%S-%f.db'); s=sqlite3.connect('file:engram.db?mode=ro',uri=True); t=sqlite3.connect(p); s.backup(t); print(p,t.execute('PRAGMA integrity_check').fetchone()); t.close(); s.close()"
```

可以在 Obsidian 中批量审阅记忆，勾选需要收起或置顶的条目，再回到终端预览变更。

```sh
python maintenance/obsidian_export.py --vault obsidian-vault
python maintenance/obsidian_collect.py --vault obsidian-vault
python maintenance/trash.py list
```

核对预览后，给 `obsidian_collect.py` 追加 `--apply` 才会写入。回收站按批次管理，默认保留期 15 天。使用 `python maintenance/trash.py restore 批号` 预览恢复，确认后追加 `--apply`。收起一条记忆不会清除原始证据、历史导出、日志或备份。

### 可选后台任务

[定期采集](hourly-ingest.sh)、[夜间补采与审计](auto-ingest.sh) 和 [聚类归纳](maintenance/nightly-cluster.sh) 需要另行调度。这些脚本依赖 Linux 工具。安装项目或保存设置不会创建计划任务。处理旧事实的[拆分工具](maintenance/split_atomic.py)只应在独立数据库副本上运行。

## 验证与排查

| 现象 | 先看哪里 |
| --- | --- |
| 导入成功，检索为空 | 区分证据数和事实数，检查目标库、`--archive-only`、`--plan` 和 `--audit` |
| 手动能查到，聊天里没出现 | 核对 `python recall_switch.py status`、项目路径和钩子信任状态。启用 `--trace` 后查看 `.lumen-hooks/adapter.log` |
| 新窗口没有延续上一段对话 | 确认客户端、工作目录和身份一致。检查日志中是否有 `session complete`，以及近期记录是否仍在有效期内 |
| Dreaming 没有更新 | 检查采集、独立密钥、当日调用次数和新增用户原话。`dream-empty` 表示没有适合整理的增量，`dream-deferred` 表示本轮未启动新的整理 |
| 记忆重复出现 | 检查用户级、项目级和插件入口是否重复注册 |
| 发现层提示缺少 `cards_fts` | 在对应库所在的安装目录运行 `python cards.py --build` |

适配器日志中的 `emitted` 表示输出了多少段上下文。它只能证明钩子生成了内容，无法证明客户端最终采用了这些内容。

### 测试与评测

在干净副本中运行核心回归测试。客户端集成测试的部分用例还需要 Node.js 和 `zstandard`。

```sh
python -m unittest tests.test_settings_panel tests.test_dreaming tests.test_import_distill tests.test_hook_context_router
python -m unittest tests.test_session_sync tests.test_client_hooks
```

[LongMemEval 评测指南](eval/longmemeval/README.md) 记录了检索模式、运行方式与输出字段。历史对照使用 30 道知识更新题，直接将英文用户消息写成候选，绕过中文抽取流程。各轮向量配置与判分条件有变化，原始结果未随仓库发布。这些记录适合研究特定检索路径，无法据此推断长期真实对话中的记忆准确率。

<details>
<summary>历史对照成绩与适用范围</summary>

| 运行条件 | 当时的原检索路径 | 当时的实验路径 | BM25 |
| --- | ---: | ---: | ---: |
| 2026 年 10 月，三次运行 | 24–25 / 30 | 未测 | 26–28 / 30 |
| 2026 年 11 月，第一轮，关闭向量 | 21 / 30 | 25 / 30 | 25 / 30 |
| 2026 年 11 月，第三轮，开启向量并调整判分 | 27 / 30 | 24 / 30 | 26 / 30 |

后续单独复测实验路径，成绩为 25 / 30 和 24 / 30。表中数据属于当时的实现，未覆盖当前分级召回和 Dreaming。

</details>

## 许可

[MIT License](LICENSE)
