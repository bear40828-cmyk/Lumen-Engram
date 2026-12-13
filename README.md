# Lumen Engram · 长明

**给长期对话助手用的本地记忆系统。** Lumen 把聊天原文、从中挑出的记忆、当前任务和跨窗口交接分别保存。你可以在命令行里查一句话的出处，也可以让客户端在回答前自动取回相关线索。

假设你上周说过“星河项目用青色标记待验收的任务”，今天在新窗口问“星河里青色是什么意思？”你希望助手能找到那条约定。下个月改用橙色，你还需要知道旧说法从哪来、何时变了、哪条值得继续用。这个仓库提供从保存原话到检查、修正和撤回记忆的工具。

[本地试跑](#本地试跑) · [导入历史记录](#导入历史记录) · [配置模型](#配置模型) · [蒸馏与验收](#蒸馏与验收) · [接入客户端](#接入客户端) · [功能设置](#功能设置) · [整理和撤回](#整理和撤回) · [排查问题](#排查问题)

## 先选一条路线

| 你想做什么 | 从哪里开始 | 需要外部模型吗 |
|---|---|---|
| 试一下本地记忆检索 | 用下面的星河示例建库、查原文、验证去重 | 不需要 |
| 整理已有的聊天导出 | 先预览，再选仅存档或提取候选记忆 | 解析、存档不需要，模型蒸馏需要 |
| 让 Codex、Claude Code 或 DeepSeek Harness 带着记忆回答 | 先确认库里有可检索的事实，再接对应的钩子 | 取决于精排、改写和向量配置 |
| 让助手主动查库、追溯证据、记下当前任务 | 启动 [MCP 服务](mcp_server.py) | 基本查库不需要 |
| 人工检查、收起或恢复旧记忆 | 使用 [Obsidian 导出](maintenance/obsidian_export.py) 和 [回收站](maintenance/trash.py) | 不需要 |

**适合个人或单一身份使用。** 数据默认保存在项目目录的 SQLite 数据库里。多个客户端指向同一份库，会共享记忆和重复注入冷却记录。需要互相隔离的身份应使用不同的目录、数据库、配置和交接文件。

## 本地试跑

目标是用一条虚构笔记验证完整的本地检索过程。先在新克隆的目录操作，已有数据库的用户可以直接看[导入历史记录](#导入历史记录)。以下命令都从仓库根目录运行。

### 1. 安装环境

使用 Python 3.10 或更高版本，SQLite 需要支持 FTS5 及其 trigram 分词器。PyYAML 用来读取规则表，NumPy 用于向量和聚类。图形面板需要 Tk，DSH 原生插件测试还需要 Node.js。

**Windows PowerShell**

```powershell
git clone https://github.com/bear40828-cmyk/Lumen-Engram.git
cd Lumen-Engram
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install PyYAML numpy
```

如果终端不允许激活脚本，后续命令里的 `python` 可以直接换成 `.\.venv\Scripts\python.exe`。Windows 双击入口使用系统 PATH 里的 `python.exe`，需要指定虚拟环境时请从终端运行对应的 Python 文件。

**Linux / macOS**

```sh
git clone https://github.com/bear40828-cmyk/Lumen-Engram.git
cd Lumen-Engram
python3 -m venv .venv
. .venv/bin/activate
python -m pip install PyYAML numpy
```

### 2. 用一条笔记验证检索

这一步不需要创建 `.env`。先检查空库，再在 `imports/` 下生成一条 UTF-8 示例笔记。创建示例用的是独占写入，已有同名文件时会停止。

```sh
python recall.py --stats
python -c "from pathlib import Path; p=Path('imports/demo.md'); p.parent.mkdir(exist_ok=True); p.open('x',encoding='utf-8').write('- 星河项目用青色标记待验收的任务。')"
python import_records.py --source md imports/demo.md --bank demo --dry-run
python import_records.py --source md imports/demo.md --bank demo
python recall.py 星河 --why
```

第一次运行 `--stats` 会初始化 `engram.db`。预览应显示“新增待核记忆 1”。正式导入后，检索结果中应能看到下面几个字段，文件名和排序分数可能不同。

```text
星河项目用青色标记待验收的任务。
import:demo｜candidate 置信0.40
出处· …:md:demo:1
原文：星河项目用青色标记待验收的任务。
```

再执行一次带 `--dry-run` 的导入命令，应看到“记忆重复 1”。这同时验证了来源分组、候选写入、全文检索和去重。`import:demo` 表示这是一份外部笔记，不能据此认定用户在聊天中亲口说过这句话。

### 3. 看懂不同的查询结果

```sh
python recall.py --stats
python recall.py 星河 --why -n 5
python cards.py --build
python recall.py --auto "还记得星河项目的颜色约定吗？"
python recall.py --pinned
```

- `--stats` 分别统计证据、各状态的事实、有效事实和钉住的记忆。重复导入或多条原话共同支持一件事时，这些数字不会一一对应。
- 关键词查询适合核对原文，中文尽量用两个字以上。`--why` 展示证据定位符。用 `--who user` 可限定用户本人，但会漏掉示例中 `import:demo` 这种独立来源。
- `python cards.py --build` 在本地建立检索卡片和索引。新库首次使用 `--auto` 或 MCP 卡片检索前先运行一次。添加新事实后可用 `python -m derive_repair --apply` 补齐缺少的卡片、分类和属性映射。
- `--auto` 展示路由、检索卡片和展开结果，也可能记录查询或访问。实际钩子还会做相关性筛选、冷却和输出控制。命令行查得到一条记录，不保证每次对话都会注入它。

## 数据在库里如何流转

```mermaid
flowchart LR
    A[聊天或采集文件] --> B[原话证据]
    B --> C[切片与选句]
    C --> D[核对来源和说话人]
    D --> E[待核事实]
    F[Markdown 笔记或 mem0] --> G[外部来源与二手证据]
    G --> E
    E --> H[有效事实检索]
    H --> I[排序与相关性判断]
    I --> J[回答前注入线索]
    E --> K[人工检查与纠正]
    K --> H
```

| 层次 | 保存什么 | 什么时候用 |
|---|---|---|
| 原话证据 `evidence` | 消息正文、说话人、来源、发生时间和采集时间 | 复核原文、重做提取、定位归属错误 |
| 事实 `facts` | 一条可以单独检索的候选、确认项或历史版本 | 回答过去发生的事、偏好、决定和操作约定 |
| 证据关系 `fact_evidence` | 哪些原话支持哪条事实 | 一条事实有多个来源时逐一核对 |
| 工作记忆 [working.py](working.py) | 当前目标、在办事项、对话话题 | 延续手头的任务，减少把临时进度当成长久偏好的机会 |
| 交接与夜间快照 | 上个窗口的摘要、未完成事项或最近归纳的候选 ID | 新会话开场时补充背景 |

`candidate` 表示待核，仍可能参与召回。`confirmed` 表示已确认。正常的 `live_facts` 视图只纳入未结束的这两类记录。`uncertain`、`superseded` 和 `invalid` 分别用于存疑、已有替代和失效记录。原话是否已核对、事实是否已确认、某个助手是否认同，是三件不同的事。

## 导入历史记录

先看输入的**内容结构**。尤其要区分 Markdown 笔记和以 Markdown 排版的聊天记录。

| 输入 | `--source` | 导入行为 |
|---|---|---|
| ChatGPT 导出 ZIP 或会话 JSON | `chatgpt` | 选当前对话分支，跳过隐藏消息、工具内容和非文本部分 |
| Claude 会话导出 | `claude` | 读取 `chat_messages`，保留用户和助手的区别 |
| 每行一条消息 | `jsonl` | 按 `role` 和 `content` 解析，助手身份需显式指定 |
| 已整理的 Markdown 笔记 | `md` | 按列表项或段落生成外部待核记忆，用 `--bank` 标注来源 |
| mem0 导出的记忆 | `mem0` | 作为二手资料处理，保留来源和较低的置信度上限 |

### 从真实聊天中取一小批

下面以 ChatGPT 导出为例。将 `export.zip` 换成自己的导出文件路径，最好把原始导出放在仓库外。先用独立的 `trial.db`，预览与写入使用同一组参数。

```sh
python import_records.py --source chatgpt export.zip --db trial.db --archive-dir imports/trial --limit 20 --dry-run
python import_records.py --source chatgpt export.zip --db trial.db --archive-dir imports/trial --limit 20
python -m extract.distill_slice --db trial.db --plan
```

此时增加的是**证据**。即使显示“新增证据 20”，也可能没有任何新事实。`recall.py` 默认打开项目的 `engram.db`，不会自动转去查询 `trial.db`。要检查试验库，可直接运行下面的本地统计。

```sh
python -c "import sqlite3; c=sqlite3.connect('file:trial.db?mode=ro',uri=True); print(c.execute('SELECT source_actor, count(*) FROM evidence GROUP BY source_actor').fetchall()); print(c.execute('SELECT status, count(*) FROM facts GROUP BY status').fetchall())"
```

- **只存档**用 `--archive-only`。记录以 `external` 写入，切片蒸馏跳过它。相同消息重复导入不会自动从存档转成普通聊天。
- **只选用户发言**用 `--user-only`。这能减少外发量，也可能丢掉理解“就按第二个来”所需的上下文。
- **按时间筛选**用 `--since` 和 `--until`。起点包含，终点不包含，按 UTC 处理。启用日期过滤时，没有有效时间戳的消息会被跳过。
- **限制数量**时，`--limit` 在筛选后、去重前计数。反复指定 20 会再次检查同一批，不会自动翻到下一页。它也不限制蒸馏命令能处理的已有积压。

### 聊天被保存成了 Markdown

如果文件里反复出现 `**You:**` 和 `**ChatGPT:**`，直接用 `--source md` 会拆散对话。优先使用平台原始导出，或先按说话人标记转换为 JSONL。连续两条消息可能来自同一个人，不能靠奇偶行猜角色。

```jsonl
{"conversation_id":"river","id":"m01","role":"user","content":"星河项目用青色标记待验收的任务。"}
{"conversation_id":"river","id":"m02","role":"assistant","content":"要不要把已验收的任务标成绿色？"}
{"conversation_id":"river","id":"m03","role":"user","content":"绿色先不定。"}
```

```sh
python import_records.py --source jsonl chat.jsonl --assistant-actor gpt --db trial.db --dry-run
```

保留稳定的会话 ID 和消息 ID，跨行正文按 JSON 字符串转义。原消息时间缺失时省略 `timestamp`。上例可以支持“待验收用青色”，不能支持“已验收用绿色”。建议先抽查换行、分支、附件引用和角色，再正式写入。详细规则见 [导入指南](importers/IMPORT.md)。

## 配置模型

初始化、导入、按关键词查事实和核对出处可以在本地完成。**切片蒸馏需要能返回 JSON 的聊天模型**。没有可用的抽取路由时，`--apply` 会提示“没配模型路由，退出”，证据仍留在库里。

### 文件分工

| 文件 | 内容 | 设置时机 |
|---|---|---|
| [persona.env.example](persona.env.example) → `persona.env` | 用户和各助手的内部标签、显示名、别名、会话目录 | 导入前先定好内部标签，已有数据时改显示名即可 |
| [.env.example](.env.example) → `.env` | 模型服务地址、密钥、用途分配和功能开关 | 需要联网处理或调整功能时配置 |
| [keys.yaml](keys.yaml) → `keys.local.yaml` | 属性名称、单值或多值规则以及新旧冲突策略 | 有自定义属性时再配置，这个文件不存 API Key |
| `.lumen-hooks/` | 本机开关状态、接入日志、开场去重记录 | 由工具按需创建，不能随源码公开 |

新安装可以复制模板。**已有配置请只补缺项**。下列命令在目标文件存在时会跳过它。

```sh
python -c "from pathlib import Path; import shutil; [shutil.copyfile(f+'.example',f) for f in ('.env','persona.env') if not Path(f).exists()]"
```

示例文件打开了多项可选功能。第一次只想试蒸馏，也可以直接新建 `.env`，只写下面几项。把示意地址和模型名替换成服务商提供的实际值，主路由填写完整的 Chat Completions 地址。

```dotenv
DIGEST_BASE_URL=https://api.example.com/v1/chat/completions
DIGEST_API_KEY=your-local-key
EXTRACT_MODEL=your-json-model
ENGRAM_RECALL_V2=0
```

`EXTRACT_MODEL` 只指定抽取用途。填写 `DIGEST_MODEL` 后，未单独指定模型的其他用途也可能使用它。可用仅输出布尔值的命令确认路由配置是否齐全，这一步不发请求，也不验证余额和模型权限。

```sh
python -c "import llm; print(bool(llm.routes_for('extract')))"
```

### 哪些内容可能离开电脑

| 操作 | 可能发送的内容 | 配置位置 |
|---|---|---|
| 聊天蒸馏、新旧比对 | 待处理消息、候选事实和相关旧记录 | `EXTRACT_MODEL`、`TIMELINE_CONFIRM_MODEL` |
| 问句改写、聊天模型精排 | 查询、部分近期对话和备选记忆 | `REWRITE_MODEL`、`RERANK_MODEL`、`RERANK_FLASH_MODEL` |
| 新版交叉编码器精排 | 查询及候选文本 | `XRERANK_URL`、`XRERANK_API_KEY`、`XRERANK_MODEL` |
| 向量检索 | 建索引的文本或检索词 | `CF_ACCOUNT_ID`、`CF_API_TOKEN` |
| 跨窗口补写、夜间归纳 | 选取的历史对话或相近记忆 | `HANDOFF_MODEL`、`CLUSTER_MODEL` |

主路由与备用路由的选择见 [llm.py](llm.py)。配置 `FALLBACK_BASE_URL`、`FALLBACK_API_KEY` 和 `FALLBACK_MODEL` 后，可重试的失败可能让请求转发给备用服务商。只允许使用一家服务商时，将备用配置留空。聊天接口可用也不能证明同一服务商支持向量或精排接口。

[redact.py](redact.py) 会处理常见密钥格式，不能保证识别姓名、地址和所有敏感信息。自动召回还会把选中的记忆交给当前客户端。只想离线整理时，使用预览、仅存档和本地关键词查询，并检查是否已有后台任务。

## 蒸馏与验收

蒸馏的作用是从一批对话里挑出以后值得翻看的内容。以下命令沿用前面的试验库。想让用量记录也与正式库隔离，可在专用终端把环境变量 `ENGRAM_DB` 设为试验库绝对路径。若要隔离全部文件和日志，请直接使用单独的项目副本。

```sh
python -m extract.distill_slice --db trial.db --plan
python -m extract.distill_slice --db trial.db --audit
```

`--plan` 不调用模型。确认目标库、模型和待处理范围后，再执行下面的写入命令。运行时可能产生费用。

```sh
python -m extract.distill_slice --db trial.db --apply
python -m extract.distill_slice --db trial.db --audit
```

### 为什么有些消息还在等待

[切片处理器](extract/distill_slice.py) 按来源路径维护进度。首次正常导入聊天时，如果库里没有蒸馏基线，导入器会把基线放在新增证据之前。已有基线时保持不变。**在导入之后强制重置基线会跳过尚未处理的旧记录**。已有采集系统只想从现在开始时，才需要在新消息进入前运行 `--init-baseline`。

| 计划状态 | 含义 | 该做什么 |
|---|---|---|
| `waiting` | 默认要等会话安静 3 小时 | 稍后重新查看计划 |
| `due idle` | 已达到安静时间 | 检查数量，再运行蒸馏 |
| `due cap` | 最早的积压已满 6 小时或消息数达到 300 条 | 可先处理较早部分，保留最近 5 分钟的消息 |
| `settling` | 已达到批量条件，但还没有足够早的消息 | 等最近消息稳定 |
| `backoff` | 上次处理失败，正在等待重试 | 用 `--audit` 查失败原因，先修接口或配置 |

原始消息有时间戳时，历史记录可能立即到期。缺失时间戳时，调度可以借用采集时间计算等待时长，导入聊天提取出的事实仍保留未知发生时间。默认每个会话一次最多处理 8 块。一个块的事实、来源、进度和运行记录一起提交。失败会回滚，达到重试上限的块进入死信列表，后面的消息可以继续处理。修复原因后可用 `--dead-retry 编号` 重试指定块。

### 一条评价会被怎样保存

导入聊天使用专门的选句规则。模型提供消息编号、说话人、类型和引文，程序用原始消息重新核对。比如用户说“这个编辑器同步太慢，离线时根本没法干活”，助手建议“以后只用另一个编辑器”。

- 用户对具体工具的体验可以作为 `assessment` 保留。入库类型为 `episodic`，表达当时的评价。不能据此推断用户永久弃用了这款工具。
- 助手提出的方案不能单凭助手自己的发言记成用户决定。双方达成的约定要有相应证据。导入聊天按单条原句核对，不会把多轮对话拼成一条新的承诺。
- 引文要能回到指定消息，不能截掉否定和条件。图片引用会从导入选句正文中移除，网址会被替换。长句、带格式的引文、依赖上文的短答也可能被漏掉。
- 一般采集路径还支持摘要式抽取、数字检查和实体归属检查。导入选句的限制不代表所有历史记忆都曾按同一规则处理。

抽取后建议同时检查三类样本：希望长期保留的约定、容易混淆的两位说话人、应该跳过的临时问题。比较模型时固定同一组证据，分别统计模型提议、通过校验、实际写入和最终查到的数量。返回空列表、接口拒绝和本地过滤是三种不同结果。

## 接入客户端

**自动召回和聊天采集分开配置。** 注册钩子后，客户端可以在回答前查库。仅有这个动作不会持续把 Codex 或 DSH 的新聊天收进库里。写入来自导入、支持的会话采集器或明确的记忆工具。

### Codex 桌面与本地 CLI

在 Lumen 根目录运行。下面的 `.` 表示只给当前项目接入。要给另一个项目接入，两个命令都换成同一个已存在的受信目录。

```sh
python integrations/setup_hooks.py codex --workspace . --trace
python integrations/setup_hooks.py codex --workspace . --trace --apply
```

第一条打印计划，检查解释器和脚本路径。第二条合并目标项目的 `.codex/hooks.json`。已有配置会先备份为 `hooks.json.lumen.bak`，遇到不同的 Lumen 注册项时会要求手动合并。配置文件可能包含本机绝对路径，请留在本地。客户端信任该钩子并重开会话后，使用项目内的真实消息验收。

建议在独立测试库放一条独特的事实，提问只提项目名，不在问题里写出答案。观察三处结果：

1. `hook.log` 说明是否触发检索、是否因相关性或冷却跳过。这里可能含查询片段。
2. 开启 `--trace` 后，`.lumen-hooks/adapter.log` 记录入口、历史条数和输出段数。`emitted` 大于零表示适配器给出了内容。
3. 确认客户端实际收到带来源的线索。模型答对一次也可能来自当前对话，因此可以关闭召回，在没有同一段历史的新会话做对照。

### 其他入口

| 场景 | 入口 | 需要注意 |
|---|---|---|
| Claude Code 逐条召回 | [hooks_engram_recall.py](hooks_engram_recall.py) | 将脚本注册为 `UserPromptSubmit`，指定正确的 Python 和项目路径 |
| Claude Code 窗口切换 | [handoff_build.py](handoff_build.py) 或 [hooks_handoff_inject.py](hooks_handoff_inject.py) | 前者构建交接，后者读取已有笔记。按用途选择 |
| DeepSeek Harness | [原生插件](integrations/dsh-lumen.mjs) 或 Codex 桥 | 同一个客户端只选一条入口。IM 还需核对绑定和发送者 |
| Work 手动查库 | [work_recall.py](integrations/work_recall.py) | 从标准输入读取问题，返回检索状态和最多三条线索 |
| 远端钩子 | [hook_mcp.py](integrations/hook_mcp.py) | 通过受信的专用 MCP 连接调用，远端单独管理库和开关 |

完整参数、DSH 配置、SSH 示例、开场补偿和撤销步骤见 [客户端接入指南](integrations/HOOKS.md)。

### MCP 工具与工作记忆

将 MCP 客户端的 stdio 命令设为当前虚拟环境的 Python，参数为 `mcp_server.py` 的绝对路径。工作目录设为项目根目录，或显式配置 `ENGRAM_HOME` 和 `ENGRAM_ENV_FILE`。这个服务提供主动调用的工具，与上面的远端钩子工具用途不同。

| 工具 | 用途 |
|---|---|
| `engram_route`、`engram_stats` | 查看路由判断、库内统计 |
| `engram_recall`、`engram_expand`、`engram_think` | 找记忆、展开原文和证据、深入查找 |
| `engram_wm` | 更新当前目标、在办事项和话题 |
| `engram_pin`、`engram_stance` | 钉住重要记忆，或记录助手的认同、否认和悬置 |
| `engram_remember` | 开启 `SELF_REMEMBER` 后可用，写入助手自己的待核记忆 |

例如“正在等设计稿验收”适合放在工作记忆里，验收后更新进度。“这个项目约定青色表示待验收”适合作为有出处的长期记录。开新窗口需要继续昨天的任务时，还可以在接入时指定 `--handoff` 或 `--nightly-subject user`。前者需要交接笔记，后者读取已发布的夜间快照，缺少输入时不会自行生成。

## 功能设置

Windows 双击 [功能设置.cmd](功能设置.cmd)，或运行 `python settings_panel.py`。面板显示每项的当前值和来源。编辑后点「保存修改」只写入改动项，点「重新载入」可放弃未保存的改动。文件在编辑期间被其他程序修改时，面板会提示重新载入，避免覆盖对方的改动。

### 只想暂时关掉自动召回

双击 [召回开关.cmd](召回开关.cmd)，或点击功能设置右上角的「独立召回开关」。命令行也能做同样的事。

```sh
python recall_switch.py status
python recall_switch.py off
python recall_switch.py on
```

总开关默认开启。关闭会在这份安装目录创建 `.lumen-hooks/recall.disabled`，从下一条消息起跳过逐条自动检索和注入，重启后保留。开场交接、夜间快照、手动查询、导入和蒸馏继续独立运行。已经进入当前上下文的内容不会撤回。

### 召回路径怎么选

| `ENGRAM_RECALL_V2` | 何时走新路径 | 适合的场景 |
|---|---|---|
| `0` 或未设置 | 使用原有规则路由，路由放行后再找候选 | 刚开始接入，先检查哪些消息触发召回 |
| `hybrid` | 命中直通专名或特定作品询问时切换，其他消息走旧路径 | 需要增强特定主题的检索，又希望保留日常路由 |
| `1` | 通过前置检查的消息走新版检索和交叉编码器精排 | 已验证精排服务可用，且能接受调用成本 |

**设为 `0` 仍然会召回。** 选路径和关闭钩子是两个动作。钩子还会结合输入类型、称呼与实体、相关性、最近是否注入过同一条记忆来决定最终输出。现有实现通常最多注入两条，重复注入冷却常量为 30 分钟。一次未命中不能证明记忆被删除。

### 面板里的 19 项配置

表里省略了变量前缀 `ENGRAM_`。例如 `RAW_ONLY` 在文件中写成 `ENGRAM_RAW_ONLY=1`。以下 **示例值** 来自 [.env.example](.env.example)，只在复制模板后生效。[flags.py](flags.py) 中 19 项的代码默认值均为关。环境变量优先于配置文件，受环境变量控制的项目在面板中只读。文件路径优先使用进程指定的 `ENGRAM_ENV_FILE`，其次查 `persona.env` 中的同名项，最后读当前目录的 `.env`。

| 分组 | 变量 | 示例值 | 用途和依赖 |
|---|---|---|---|
| 召回与排序 | `RECALL_V2` | `1` | 选择上表中的检索路径 |
| | `RECALL_REWRITE` | `0` | 混合模式下按需改写查询，可能增加一次模型调用 |
| | `METAMEM` | `1` | 判断证据是否足够，检查候选之间的冲突 |
| | `CONTEXT_ROUTE` | `1` | 对话明确指向某个人时，提高相关记录的排序 |
| | `RERANK_FLASH` | `0` | 聊天模型精排优先使用轻量模型 |
| 采集与蒸馏 | `RAW_ONLY` | `1` | 采集时只留原话，适合搭配切片蒸馏 |
| | `DISTILL_SLICE` | `1` | 让采集脚本使用分批蒸馏流程，需另外安排执行 |
| | `VALUE_GATE` | `0` | 增加预过滤、角色检查、价值判断和每批数量限制 |
| | `VALUE_GATE_UNION` | `0` | 开启筛选后，再用旧提示词补抽一次。导入聊天跳过补抽 |
| | `UNIFIED_GATE` | `0` | 用模型合并处理晋升和分类。只存原话时不会直接晋升 |
| 更新与交接 | `TIMELINE` | `1` | 判断新记录是否改变旧事实 |
| | `INVALIDATE_CHAIN` | `1` | 配合比对为旧事实标注“可能过时”，召回时降低排序 |
| | `TIMELINE_CONFIRM` | `1` | 初判命中后再复核一次，需开启新旧比对 |
| | `SELF_REMEMBER` | `1` | 开放 MCP 助手自记工具，身份归属仍受限制 |
| | `HANDOFF_INJECT` | `0` | 启用精简交接读取，还需注册对应入口并准备笔记 |
| 维护与兼容 | `CLUSTER_SUMMARY` | `1` | 允许夜间聚类归纳，需要向量、明确的归纳模型和调度 |
| | `ATOMIC_SPLIT` | `0` | 允许将旧事实拆成多条派生记录，先用副本评估 |
| | `CONSOLIDATE` | `0` | 允许旧版巩固脚本运行，可能改变记忆状态 |
| | `LAYERED_RETRIEVE` | `0` | 在原检索流程中换回分层检索，便于对照或回滚 |

面板会提示部分依赖冲突，不会代你启用其他选项、安装定时任务或探测 API 余额。模型地址、密钥、目录、超时和数量限制需分别配置。每次新启动的钩子会读取当前配置，长期驻留的服务若仍使用旧设置，请重启对应服务。

## 整理和撤回

### 先判断是哪一类问题

| 看到的情况 | 建议处理 |
|---|---|
| 一条记忆从一开始就不准确 | 用 `--why` 回到证据，核对说话人和上下文。确认有误后收起候选 |
| 过去确实如此，后来发生变化 | 保留旧证据，记录新说法和时间。让新旧比对标注可能过时的条目 |
| 内容正确但不想每轮看见 | 检查重复注入、不同客户端是否重复注册，或暂停自动召回 |
| 事情已经做完 | 更新工作记忆中的任务状态，避免把完结的任务继续当作当前目标 |

### 备份和人工检查

先暂停并发写入任务。在项目根目录备份默认库，以下命令会在 `backups/` 下创建一个带时间戳的 SQLite 快照。原始导出、归档、配置和交接文件需另外保存。

```sh
python -c "import sqlite3,datetime,pathlib; d=pathlib.Path('backups'); d.mkdir(exist_ok=True); p=d/datetime.datetime.now().strftime('engram-%Y%m%d-%H%M%S-%f.db'); s=sqlite3.connect('file:engram.db?mode=ro',uri=True); t=sqlite3.connect(p); s.backup(t); print(p,t.execute('PRAGMA integrity_check').fetchone()); t.close(); s.close()"
```

检查输出中的 `ok`。想逐条浏览时，可以导出一份独立的 Obsidian 仓库。在事实正文旁勾选表示收起，缩进的钉住选项表示提升为已确认。先看收集脚本列出的变更，再决定是否写回。

```sh
python maintenance/obsidian_export.py --vault obsidian-vault
python maintenance/obsidian_collect.py --vault obsidian-vault
python maintenance/trash.py list
```

确认勾选无误后，给 `obsidian_collect.py` 命令追加 `--apply`。恢复前可用 `python maintenance/trash.py restore 批号` 预览，再追加 `--apply`。回收站按批次管理，默认保留期 15 天，过期后的恢复需额外处理。到期归档任务需要另行运行。**退出召回、从导出视图收起、彻底抹掉所有副本是三件事**。归档、日志、旧备份和外部同步目录仍可能含原文。

### 让采集与维护定期运行

仓库提供脚本，不会在克隆或保存设置时自动创建计划任务。先对一份测试会话运行 `python -m extract.collect --dry-run` 核对来源。采集器面向支持的会话 JSONL 格式，普通的 `role/content` 文件请走导入器。配置 `ENGRAM_TRANSCRIPT_DIR` 时尽量只指向要采集的目录。

| 脚本 | 主要工作 | 部署时检查 |
|---|---|---|
| [hourly-ingest.sh](hourly-ingest.sh) | 近期采集、按配置蒸馏、补派生数据 | 可每 30 分钟运行一次，先核对基线和模型路由 |
| [auto-ingest.sh](auto-ingest.sh) | 夜间补采、重试、审计 | 检查日志中是否有积压或死信 |
| [nightly-cluster.sh](maintenance/nightly-cluster.sh) | 补向量、归纳相近事实、可选发布快照 | 核对模型、调用上限和快照主体 |
| [rotate_logs.sh](maintenance/rotate_logs.sh) | 轮转日志 | 确认日志位置、保留范围与文件权限 |

这些 Bash 脚本使用 Linux 工具，包括 `flock`、`timeout` 和 GNU 日期参数。原生 Windows 可用任务计划程序调度相应 Python 命令，或在独立的 Linux 环境部署脚本。注意工作目录、解释器和任务账户。手动导入和维护时也要避免多个任务同时写同一库。

## 排查问题

| 现象 | 先检查 | 如何判断 |
|---|---|---|
| 导入几百条却没有可召回的记忆 | `--stats`、目标库、`--archive-only`、蒸馏计划 | 证据增加且事实为空，先看是否已到处理时间和是否配了抽取模型 |
| 模型调用成功，仍然没有新记忆 | 运行报告中的重复、近重复、过滤和失败数量 | 模型可能返回零条，或引文不完整、编号错误、角色不匹配 |
| `no such table: cards_fts` | 是否已建立卡片索引 | 在项目根目录执行 `python cards.py --build` 后再试 |
| 手动能查到，聊天里没有 | `recall_switch.py status`、工作目录、客户端信任状态、两份日志 | 分清没有触发、触发后跳过、已输出但客户端未接收 |
| 钩子重复输出 | 项目级、用户级和插件配置 | 同一客户端只保留一个逐条召回入口 |
| 配置写了没变化 | 面板的来源列、`ENGRAM_ENV_FILE`、进程工作目录 | 服务和终端可能使用不同文件或环境变量 |
| 切换新版后检索异常 | `XRERANK_URL`、模型权限和接口协议 | 临时用 `RECALL_V2=0` 对照旧路径，保留总开关 |
| 看到其他助手说过的话被当成用户事实 | `--why`、原始角色、`persona.env` 和导入类型 | 先排除角色映射、转贴内容及把聊天误当笔记导入的情况 |
| 服务报错或意外产生费用 | 模型路由、后台任务、备用服务、`llm_usage` | 本地计数只覆盖记录成功的调用，实际账单以服务商为准 |

定位代码时，从 [导入入口](import_records.py) 和 [存储层](store/store.py) 看数据流向，从 [选句校验](extract/from_evidence.py) 和 [价值筛选](value_gate.py) 看记忆为何保留或被拒，从 [召回钩子](hooks_engram_recall.py)、[检索器](retrieve.py) 和 [新版召回流程](recall_flow.py) 看排序和最后输出。

## 测试与评测

在干净的项目副本运行。第一组检查导入选句和设置保存，第二组检查客户端适配、开关和夜间快照。完整测试还涉及 Bash、Node.js 和平台相关的文件行为。

```sh
python -m unittest tests.test_import_distill tests.test_settings_panel -v
python -m unittest tests.test_client_hooks tests.test_nightly_memory -v
python -m unittest discover -s tests -t .
```

单元测试能核对程序行为，不能证明真实模型每次都会选中正确的句子。部署后应再用一小批获得授权的样本，分别验收原话、候选、召回结果和客户端实际收到的内容。

### 历史检索评测

仓库曾在 LongMemEval 的 `knowledge-update` 子集上做过 30 题对照。每题单独建库，英文用户消息直接升为候选，取前 10 条交给答题模型。这个过程绕过了中文抽取和晋升规则，因此不能拿分数评价本版的导入选句质量。

| 历史记录 | 旧路径 | 新路径 | BM25 |
|---|---:|---:|---:|
| 2026 年 10 月，三次运行 | 24–25 / 30 | 未测 | 26–28 / 30 |
| 2026 年 11 月，第 1 轮，无向量 | 21 / 30 | 25 / 30 | 25 / 30 |
| 2026 年 11 月，第 3 轮，有向量并调整判分处理 | 27 / 30 | 24 / 30 | 26 / 30 |

后续两轮只复测新路径，分别为 25 / 30 和 24 / 30。样本量小，轮次之间的条件也有变化，现有记录不足以证明某条路径稳定领先。历史原始结果未随仓库发布。复跑参数和结果字段见 [LongMemEval 说明](eval/longmemeval/README.md)。

## 分享与许可

公开问题或提交改动前先看 `git status --short` 和 `git diff --cached`。请用虚构会话复现，保留必要的错误码和版本号。真实聊天导出、带临时签名的图片地址、密钥、数据库、交接笔记、Obsidian 导出和日志都应留在本地。尤其留意未被忽略的 ZIP、JSON、Markdown 和项目钩子配置。

代码按 [MIT License](LICENSE) 发布。
