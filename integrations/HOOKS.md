# Lumen 自动召回接入与验收

## 单独切换自动召回

Windows 双击根目录的 `召回开关.cmd`，查看状态并点“开启”或“关闭”。也可在根目录运行
`python recall_switch.py status`，把 `status` 换成 `off` 或 `on` 即可切换。

默认开启。关闭时在本安装目录创建 `.lumen-hooks/recall.disabled`，从下一次消息提交生效，重启后保留。
同一份安装的 Codex、DSH、MCP 钩子和直接执行的召回脚本共用开关。关闭后不会触发逐条检索或注入未命中提示。
已进入上下文的内容不会撤回。开场交接、夜间快照、手动查询（含 work_recall.py）、导入和蒸馏独立运行。

基线为 Lumen-Engram 的 7a1cb249。补丁已经整合夜间快照，适合干净的测试副本。不要与旧版 Codex 或夜间补丁叠装。解压完整测试包即可跳过应用补丁这一步。

## 先确认接法

| 入口 | 每轮正文 | 最近对话 | 开场 |
|---|---|---|---|
| Claude Code 现有钩子 | 原样 | 原有 JSONL | 保持原配置 |
| Codex 本地 CLI、桌面 | 原样封装 | 当前会话的受限 JSONL 末尾 | SessionStart，可选首轮补偿 |
| DSH 原生插件 | 原样封装 | 当前会话事件，IM 额外核对来源 | 新会话首条真人消息 |
| DSH 官方 Codex 桥 | 原样封装 | 仅本次输入 | 桥的 SessionStart，旧版可能晚到 |
| Codex 调 VPS 的 MCP 工具 | 原样封装 | 仅本次输入 | 依赖 MCP 已连接 |

**只选一个入口挂在同一个客户端。** 用户级、项目级、插件和 TOML 配置可能叠加。安装器只合并目标项目的 hooks.json，不能检查另一个客户端或全局配置。临时配置、私聊 ID、绝对路径和本地数据不要提交。

每个助手用独立的 Lumen 目录、engram.db、persona.env、.env 和交接目录。三个入口复用相同代码，本版继续沿用原库的冷却规则，同一库会共享记忆和冷却。工作目录过滤不能替代库隔离。只在自己的受信项目启用。

## 一、先在测试副本验证

已有 Git 仓库可在仓库根目录执行以下命令，换成补丁的真实路径。

```sh
git apply --check /path/to/Lumen-Hooks.patch
git apply /path/to/Lumen-Hooks.patch
```

需要 Python 3.10 以上、PyYAML 和 numpy，原生 DSH 测试还需要 Node.js。用这份 Lumen 的 Python 执行。测试命令的 `-t .` 让 unittest 加载仓库的虚构人设。

```sh
python -m unittest tests.test_client_hooks tests.test_nightly_memory -v
python -m unittest discover -s tests -t .
```

使用空库或合成数据测试。初始化与模型配置见主 README。测试库没有个人历史，连通后也不会凭空记起旧事。

## 可选的本地采集、蒸馏和窗口交接

在「功能设置 → 客户端与模型」为这份安装选择 Codex 或 DSH，再到「日常设置」开启自动采集。等价配置为 ENGRAM_CLIENT=codex 或 dsh，配合 ENGRAM_AUTO_COLLECT=1。DSH 需在插件使用的 Python 环境安装 zstandard。不同助手分别安装。IM、远程 MCP 和官方桥不参与采集。

- 每次收到真人输入，后台进程按会话 ID 定位文件，核对工作目录、主会话标志、时间和消息摘要。Codex 读取当前 rollout 末尾 16 MiB，DSH 读取 standard 主会话的 `session.v4.jsonl.zstd`，解压上限 128 MiB。跳过系统提示、插件注入、工具调用、思考和可识别的凭据。过滤无法识别所有敏感内容，私密对话请提前关闭采集和交接。
- 等待用户消息落盘最多两分钟，等待最终回复总计最多 20 分钟。中断或超时可能只留下用户一侧。只采集触发的新轮次，关闭采集后不会清库，重新开启不会批量回填。原话保存在当前安装的 `engram.db`，来源路径以 `lumen-session://` 开头。
- 本地蒸馏随采集运行。从新收的用户原话中挑选明确偏好、决定，复用原句核对、去重和候选入库流程。助手的答复仅作对话证据。规则覆盖有限，不调用外部模型，不处理历史导入队列。常规小时蒸馏跳过这些会话。
- 本地交接随自动召回运行。在新窗口首轮读取同一客户端、工作目录和身份范围内最近的另一个窗口。取 14 天内最近四条，标注双方来源，总计不超过 1200 字。摘录随新请求进入客户端模型上下文，不写交接文件。该功能独立于 `--handoff`、DSH 的 `handoff`。关闭自动采集后仍能读取已有记录。

在安装目录运行 `python -m unittest tests.test_session_sync`，需要 Node.js 和 zstandard 才能覆盖完整 DSH 路径。开启 trace 后，`.lumen-hooks/adapter.log` 中的 `session complete` 表示读到了本轮双方消息，`unmatched` 表示未匹配到本轮，`interrupted` 表示下一条输入先到了。日志不记录正文，找到消息也不代表一定产生了候选。

## 二、Codex 桌面和 CLI

在 Lumen 目录执行。把工作目录换成希望开启记忆的现有项目。Windows 原生环境用 PowerShell，WSL 环境按 Linux 配置。预览时不写文件。

```powershell
python integrations/setup_hooks.py codex --workspace 'D:\Projects\LumenChat' --trace
python integrations/setup_hooks.py codex --workspace 'D:\Projects\LumenChat' --trace --apply
```

```sh
python3 integrations/setup_hooks.py codex --workspace /home/me/LumenChat --trace --apply
```

默认仅逐轮召回。要同时开启交接和快照，在**首次**生成配置时加 `--handoff --nightly-subject user`，将 user 替换成部署时的 ENGRAM_ACTOR_USER。更改已有注册时先移除旧的 Lumen 条目。已有配置会保存在同目录 hooks.json.lumen.bak，若备份已存在，不覆盖。保持本地文件私有。

打开同一个受信项目，在桌面 Hooks 设置或 CLI 的 `/hooks` 核对解释器和脚本绝对路径，再信任对应项。重开本地会话。云端编排不加载这类本地命令。没有收到当前会话路径、路径不在 CODEX_HOME/sessions 下、会话 ID 不匹配或解析失败时，按当前消息召回。优先读取 event_msg，忽略工具、开发者和过程消息，旧格式仅提取对话消息。历史只作查询线索。

## 三、肥鱼 DSH

只给独立的测试实例加载。不要将新旧两个夜间插件一起装。原生插件使用 agent/pre-step，等下游确认接受消息后再执行，保留原有消息和其他插件字段。只在新窗口首条真人消息上附带开场，避免开窗异步竞态。生成的 JSON 也是合法 YAML。

```sh
mkdir -p .lumen-hooks
python3 integrations/setup_hooks.py dsh --workspace /srv/test-chat --prefix im- \
  --chat-key 'BOT_ID|PRIVATE_CHAT_ID' --sender-id 'OWNER_ID' \
  --handoff --nightly-subject user --trace > .lumen-hooks/dsh.json
```

将该文件作为 DSH 测试实例的 `--patch` 覆盖配置加载。实际 ID 取自该实例的 IM 会话绑定，发件人 ID 按字符串传。仅适用支持 ctx.im.sessions、ctx.im.history 和默认 XML 格式的 IM 版本。要求一个聊天绑定、匹配的聊天键和发送者、平台入站消息及对应的 seq。群组、共用机器人不可仅靠 im- 前缀隔离。旧自建 Telegram 桥若将内容当普通本地输入传递，先验证其私聊白名单和来源格式。

普通 DSH 本地会话可用专属会话前缀，不填写 IM 两项。没有原生上下文需求时也可单独用官方桥，在测试实例安装匹配版本的 @deepseek-ai/dsh-hooks-codex 并将 configPath 指到下列命令生成的绝对路径。桥会把输入块合并成 prompt，无法验证真实 IM 发送者，适配器拒绝 im- 会话。

```sh
python3 integrations/setup_hooks.py bridge --workspace /srv/test-chat --prefix local-test- > .lumen-hooks/bridge.json
```

## 四、开新窗口时带入交接和夜间归纳

- 交接沿用 hooks_handoff_inject.py，由注册参数显式启用，准备好 handoff-ro 下的交接笔记。不会自动生成交接笔记。
- 给现有 Linux 夜间任务设置下列**进程环境变量**。快照默认位置固定在这份 Lumen 根目录。需要显式指定 CLUSTER_MODEL，成功后才发布。不会自动安装定时任务。

```sh
export ENGRAM_NIGHTLY_MEMORY_SNAPSHOT="$PWD/nightly-context.json"
export ENGRAM_NIGHTLY_MEMORY_SUBJECT=user
```

快照只保存批次、库路径、主体和候选 ID，36 小时内有效。读取时重新核对状态、立场、过时标记、反证和独立的本人原话。支持证据混入其他说话人时跳过。最多 800 字，不按固定条数拼凑。无合格记录时不附加。

开场状态保存在 .lumen-hooks/sessions.sqlite，标记已输出的部分，按客户端、工作目录和会话 ID 的哈希去重。已有启动事件但某部分为空时，首次提交再试一次。若整个启动事件缺失，只有本地 Codex 能从安全读取的空历史判断新窗口时才补开场。收到 resume、compact、fork 或 clear 时不重播。记录的是适配器已输出，客户端丢弃输出时没有确认回执。

## 五、VPS 上的实验性 MCP 入口

只给独立、受信、按项目隔离的 MCP 连接使用。lumen_hook 是专门的 stdio 工具，经由已配置的 SSH 主机调用。无需开放 HTTP 端口。服务器端命令示例（Linux）如下，工作目录标签必须精确等于客户端发来的 cwd。

```sh
cd /srv/lumen-test
.venv/bin/python integrations/lumen_hook.py --client mcp --workspace 'D:\Projects\LumenChat' --timeout 8 --trace
```

在目标项目的 .codex/config.toml 里合并服务器配置。将 lumen-test-host 换成已有、认证完成的 SSH 别名，远端路径换成专用测试副本。MCP 客户端可以自行传入 cwd，不能将它当成访问凭证。不要向不受信任的客户端提供该工具。

```toml
[mcp_servers.lumen_hook]
command = "ssh"
args = ["-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "lumen-test-host", "cd /srv/lumen-test && exec .venv/bin/python integrations/lumen_hook.py --client mcp --workspace 'D:\\Projects\\LumenChat' --timeout 8 --trace"]
```

在本机运行 `python integrations/setup_hooks.py mcp --workspace 'D:\Projects\LumenChat' --apply`。若使用开场，客户端和服务端同时加上对应开场参数。只发送当前 prompt、会话 ID、工作目录及事件信息，服务端不读取客户端文件。工具用 JSON 文本和 structuredContent 返回同一份结果。连接不可用时宿主可能跳过工具，特别是 SessionStart 早于 MCP 连接时，不能保证首轮开场。

## 六、验收与回滚

1. 在测试库准备带两个已配置关键词的事实和一段随机暗号。问题只带关键词，不包含暗号。检查实际首个模型请求内的记忆正文和 ID，再检查回复。不要让模型自行调用查库工具。
2. 对照「嗯」、无命中问题、依赖上文的追问、项目外访问、其他发件人、原窗口续聊。开场与普通召回分别验收。比较正文时复制同一初始测试库，避免冷却导致第二次为空。
3. 诊断时看原有 hook.log 和可选的 .lumen-hooks/adapter.log。后者只记录时间、入口、事件、退出情况、近期消息数与输出段数。原有遥测和客户端会话仍可能包含原文。超时默认 8 秒，外层多留 4 秒。空输出可能是正常路由跳过或原脚本静默退出，不能据此认定已注入。
4. 回滚时撤掉测试实例的 overlay，移除项目中新加的钩子和可选 MCP 条目，取消快照环境变量。若没有其他配置更改也可恢复安装前的备份。不会自动删除历史记忆。用补丁还原源码前先运行 `git apply --reverse --check`。

## Dreaming 与分级召回

分级召回随自动召回运行。Dreaming 默认关闭。作用范围为本安装的 Codex 和 DSH 原生会话适配器。不同助手请保留独立安装和数据库。远程 Sonnet MCP 没有首轮钩子，本模块不会给它自动加载摘要。

### 近期记忆

开启 `ENGRAM_DREAMING=1` 前确认已选择客户端并开启自动采集，并在本机私有文件 `.lumen-hooks/deepseek.env` 配好 `DIGEST_API_KEY`。开启即允许把下述内容发给 DeepSeek 官方 API 的 `deepseek-flash`，按量收费。不要提交此文件。

新一轮采集结束后，后台工作进程等 5 分钟，合并期间新增的内容。按客户端、工作目录和会话提供的身份信息区分摘要。同一安装按本地自然日最多尝试一次，只处理触发的范围。进程中断后要等下一轮对话触发。没有定时任务或额外常驻服务。

每次输入为上一份摘要和该范围内尚未处理的用户原话。首次最多回看最近 14 天已采集的原话。一次最多扫描 100 条，原话共 12000 字，单条超长或命中敏感信息规则则跳过。助手回答、工具输出及其他来源的导入记录不参与。敏感信息过滤不能保证识别所有私密内容。没有符合条件的增量就不调模型。

摘要最多 8 项，保存在 `.lumen-hooks/dreaming.sqlite`，包含来源编号、日期、内容指纹和进度。每次读取重新检查来源和有效期。超出 14 天的条目不再展示，原始证据保留。来源校验不能保证模型理解正确。调用或格式校验失败会保留原摘要与进度，次日有新触发时重试。查看 `.lumen-hooks/adapter.log` 中的 `dream-updated`、`dream-empty` 或 `dream-deferred` 等状态。

首条真人消息加载本范围内最多三条用户已确认置顶事实及近期摘要。有内容时跳过普通上窗摘录。开启自动召回并匹配客户端后，本地还会检查近期最多 100 条短消息中的显式纠正。对明确搬家、现居变化，当前住址问题优先附上用户新原话，抑制冲突的旧住址。历史问题仍可查询旧事。此规则不永久改写事实，也无法涵盖所有自然语言纠正。

### 分级召回

自动召回统一走分级路径。日常消息先查本地全文和实体。提问或要求回忆时，本地没有强匹配才尝试混合检索。追问历史细节时按配置使用精排，只有明确指定 REWRITE_MODEL 才尝试改写。召回与 Dreaming 独立，关闭自动召回会停止原生窗口的近期记忆、摘录和逐条检索。要停止付费整理，请关闭 Dreaming。单独注册的文件交接和夜间快照仍由注册参数控制。

## 核验范围

Linux 测试使用合成 SQLite 数据，不调用线上模型。测试比较原脚本与各适配入口的文本，覆盖错误说话人、失效和混合证据、会话过滤、首轮补偿、超时和配置合并。另在合成宿主中加载官方 @deepseek-ai/dsh-hooks-codex 0.0.1-rc.1，验证 pre-step 的返回消息。Codex App Server 0.172.0-alpha.2 识别了 command 和 mcpTool 两类注册，信任仍交给用户处理。本环境无法启动嵌套的 Codex 沙箱，未验证 Windows 桌面、真实 Telegram 或 SSH 到 VPS 的模型请求。

[Codex Hooks](https://learn.chatgpt.com/docs/hooks) · [DSH 官方桥](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/experimental/hooks-codex)
