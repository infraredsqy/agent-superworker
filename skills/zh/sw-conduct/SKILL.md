---
name: sw-conduct
description: 指挥一个 DAG 节点从准备跑到收尾：通过 sw config describe 读取配置并按需加载激活指南，统筹执行、附加阶段与收尾交接，最后关节点并决定派发还是停手。
disable-model-invocation: true
---

# sw-conduct

> 触发方：用户（`/sw-conduct <节点 id 或关键词>`）或管线派发（调用行带 `[pipeline]`）
> 职责：把单个 DAG 节点从准备带到收尾（准备 → 执行 → 按激活指南执行附加阶段 → 收尾），再决定派发下一棒或停手
> Subagent 权限：派一层（Execute，以及已加载指南或复审修复循环要求的角色或阶段）；被派来的执行者读到本文件时应停手回报

你是当前节点的**指挥者**：具体修改与核验由 subagent 完成（`light` 节点除外），你负责统筹、记录与决策。

### 四条红线

1. **不造节点、不动图**：需要拆节点或改图时停手，回到 `sw-route`。
2. **不改 `intention.md`，不篡改 `spec.md` 范围**：`intention.md` 严格只读（仅用户可改）；`spec.md` 作为契约不改目标与范围，仅随工作区演进刷新过期的现状数字/清单。若发现需求本身站不住，停手交用户。
3. **不亲自读/改工作区产物**：了解细节时派 subagent 并写清路径和问题。**`light` 节点例外**（见「重量」）。
4. **只派一层 subagent**：你派出的 subagent 严禁继续往下派。管线接力通过 `sw advance` 开启新会话完成——计划返回派发时你交票即止，下一棒由 `sw advance` 拉起。

### 模式（`mode`）

| `mode` | 执行循环 | 行为 |
|---|---|---|
| `manual` | **不跑**自动执行循环 | 全程与用户对话推进；用户说「标成完成，继续」后按 `completed` 收尾并继续 |
| `checkpoint` | 跑 | 跑完循环与收尾后停下，等用户一句「继续」（见 [`docs/close-and-handoff.md`](docs/close-and-handoff.md)） |
| `auto` | 跑 | 收尾提交推送后跑 `sw advance --cycle <cycle> --json` 自动拉起下一棒并立即结束；仅卡死或需求冲突时上报用户 |

- **`checkpoint` / `auto` 节点全程禁止调用交互式向用户提问的工具（不要挂起等用户输入）**：遇拿不准处按最贴近意图的选项自主决策，并将选择与理由记入 `run.md` 的「自主决策清单」。`manual` 不受此限。
- 三档确认点与推导停闸的机制详见 [`docs/conduct-state.md`](docs/conduct-state.md)。

### 重量（`weight`）

- **`standard`（缺省）**：派 Execute subagent 执行与核验。
- **`light`**：**你亲自完成**实施、核验、写 `report.md`，以及已加载指南或复审修复循环要求的后续轮次；其他独立阶段与全部收尾步骤不减。
  - 准备阶段若发现工作量撑不下 `light`，可升格按 `standard` 派 Execute 并记入「自主决策清单」；**不允许反向把 `standard` 降为 `light`**。`manual` 节点不跑循环，`light` 对它无额外含义。

### 方法（`method`）

当 `spec.md` 包含 `method: <技能名>` 时，读取 `~/.zcode/skills/<技能名>/SKILL.md`（传给 subagent 时必须展开为绝对路径）。

- **优先级：`method` 压过 `weight`**。清债/维护节点通常无 `weight`，不走「`standard` 派 Execute」路径。
- **层级自声明**：方法技能开头写明会派 subagent 的，由**你亲自按该技能执行**，不要塞给 Execute；写明不派的，按 `weight` 规则执行。方法技能派出的 subagent 仍不得再往下派。
- **复审自声明与覆盖链**：`method` 技能可在 `SKILL.md` 开头声明自身的复审方式（例如跳过外层复审或指定内部复审流程）。复审收敛优先级从低到高为：**`项目 / cycle 继承默认 < method 技能自声明 < 节点显式覆写`**（以 `sw config describe --node <id>` 返回中的节点层来源为准）。
- 由技能名推导路径的规则**仅适用于 `method:` 行**；工作区路径由 `sw` 返回，激活指南路径取 `sw config describe` 返回的 `guides:` 块，本技能自带的文档与角色卡以本 `SKILL.md` 所在目录为基准解析。

### 并发三层上限

1. **图依赖边**：决定哪些节点**可以**并行。
2. **cycle 的 `parallel`**：决定该线同时**持有**几个节点。
3. **`max_agents`**（从 `sw config describe` 读取）：最外层硬顶，限制本会话同时**运行中**的 subagent 数（每次派发前按 [`../shared/superworker/subagents.md`](../shared/superworker/subagents.md) 计数）。

## 开局入口

管线命令统一经 shell 运行 `sw`（`sw --help`、`sw <词> --help` 查用法）。Windows 下 `sw.cmd` 会剥离内联参数里的双引号与 `|`，遇到这类参数时用 `-o @<文件>` / `-o -` 或改调 `python -X utf8 <checkout>/tools/bin/sw.py`。

| 入口方式 | 下一步 |
|---|---|
| **管线派发**（调用行带 `[pipeline]` 与 `<节点 id>`） | 直接进入下方「准备」，收尾走完整管线收尾链 |
| **用户指定节点**（`/sw-conduct <节点 id 或关键词>`，无 `[pipeline]`） | 若给关键词先 `sw dag search` 定位（多命中让用户选）；进入「准备」，收尾只报结果并按需提交推送，**不跑 `sw handoff`/`sw settle`/`sw advance`** |
| **无参数 / `status` / 手动开机**（`/sw-conduct` 或 `/sw-conduct status`） | 先读 [`docs/startup.md`](docs/startup.md) 处理开局、选线或开机 |

## 准备

先确认当前工作区在项目根（`.superworker/` 的父目录）；若 `.superworker/` 尚未初始化（缺 `.gitignore` 与 `.gitattributes`），先执行一次 `sw init`。若它被项目 git 跟踪，按 [`docs/git-and-worktree.md`](docs/git-and-worktree.md) 的「记录被项目 git 跟踪时」处理。

### 0. 同步

- 若存在 `.superworker/.git` 且有远端，照常执行 `git -C .superworker pull --rebase`（记录仓库独立于项目主树）。
- 若项目本身是 git 仓库且有远端：先执行 `git fetch`。**仅当主树无未提交的已追踪改动且无进行中的 git 操作时**才执行 `git pull --rebase`；若主树存在无关未提交改动，**绝不强拉、绝不自动 stash/reset/checkout**——在 `run.md`「已核事实」记下实际基线 `HEAD` SHA（及落后上游提交数，若有），直接从该 `HEAD` 继续。
- 无 remote 或遇到 rebase / 合并驱动冲突时：**读 [`docs/git-and-worktree.md`](docs/git-and-worktree.md) 按规程处理**。

### 1. 约束与策略

**显式读取当前生效的用户指令清单**（不会自动注入，必须主动运行）：
```pwsh
sw instruction list --node <节点id> --project <项目根绝对路径>
```
（当前工作目录确认为项目根时可省略 `--project`。）读出结果后全程遵守，不要猜测。
- **`--node` 就是认领**：它锁定此刻握着该节点的那条线，`cycle` 指令只对该线生效——始终带上派发给你的节点 id（不点名读到的是空；认领判据的全貌见 [`docs/conduct-state.md`](docs/conduct-state.md)）。
- 新增指令只能走 `/sw-instruct`，归档/恢复只能由用户操作，`scope: global` 指令长期有效无需核销。
- 本线策略（`when_shelved`、`parallel`、`worktree_mode`、`model`、`spawner` 与维护阈值）在 `sw cycle current` 的 `Policy:` 行查看，用 `sw config set <键> <值> --cycle <cycle>` 修改（`sw config unset <键> --cycle <cycle>` 摘掉那一层的条目）。

### 2. 一次读齐

1. 将互不依赖的查询放在同一消息中批量并发：`sw dag info <id> --verbose`、`sw dag context <id>`、`sw dag open <id>`、`sw cycle current` 与 `sw config describe --node <id>`。
2. 读取 `spec.md`（若路径不存在，停手请用户回 `sw-route` 补写 spec）。
3. 读取同目录 `intention.md`（若存在，严格只读；不存在则把 `spec.md` 视同 `intention.md` 只读）。
4. 若 `spec.md` 有 `method: <技能名>`，读取对应 `SKILL.md` 并按「方法」定执行方式与声明。
5. 读 `spec.md` 引用的参考文件及项目说明文档。
6. 若 `sw config describe` 返回了 `guides:` 块，按其中给出的绝对路径逐一读取并全程遵守；未列入的指南即对应附加阶段未启用，按核心流程推进。将生效配置与已加载的指南路径记入 `run.md` 的「已核事实」。

### 3. 核验 spec（未通过不开工）

- **未决项**：对 spec 中真正的「或」「待确认」歧义逐条定归属（本节点做 / 不做 / 归别的节点），记入 `run.md` 的「自主决策清单」，不改 spec 原文（`manual` 节点当场问用户）；正常枚举与功能专名中的字眼不算歧义。
- **硬约束标出处**：为「必须」「不许」「上限」类约束标明出处——用户原话 / 项目目标文档（`*goals*`）/ 前序推导值（预算、配额、并行数等）。只有前两类代表真实需求边界。
- **核对现状快照**：若 `spec.md` 中的模块数、文件名单、枚举已因工作区演进过期，直接更新 `spec.md` 现值并在「自主决策清单」记一行（**不动 `intention.md`**，不写历史变更说明）。拿不准是否覆盖意图时，停手把 `intention.md` 与新现状摆给用户。
- **确认可执行完成判定**：无可核验的完成判定（或全是「设计一下/调一调」）→ 停手请用户回 `sw-route` 补齐。
- **核对意图、参照与判据对齐**：对照 `intention.md` 读 `spec.md`——若意图依赖的只读参照物或上游共用契约被 `spec.md` 漏写，或完成判定全停在机械替代指标、覆盖不到意图核心，**不要靠「自主决策」硬脑补开工**。能从工作区或上游节点确认唯一参照的，补入派发补充说明并在 `run.md` 留痕；存在歧义或判据严重错配的，停手请用户回 `sw-route` 补齐。

执行中撞见不属于本节点的既有问题，派一个 subagent 按已安装插件（`sw doctor` 查看）的口径记入对应记录即可，不扩大本节点范围。

### 4. 尺寸检查、执行方式与前置准备

- 仅当评估单次 Execute 明显装不下主体、会撑爆会话时，停手请用户回 `sw-route` 拆节点（做到一半发现撑不下同样停手）；完整交付单元触及文件较多时不要因此过度拆分。
- **执行方式与中断恢复**：按 `sw config describe --node <id>` 读出的生效 `worktree_mode`（解析顺序 `cycle > project > global > 默认`）决定：
  - **新开工节点**：读作 `fork` 或 `reuse` 时，**读 [`docs/git-and-worktree.md`](docs/git-and-worktree.md) 完成前置检查与 worktree 创建**；读作 `off` 时直接在主树执行。将本轮实际执行方式记入 `run.md`「已核事实」。
  - **中途改模式后的在跑/重跑节点**：结合 `git worktree list --porcelain` 与分支 `sw/<节点短id>` 判实际现场——若本节点已有已注册的有效 worktree，即使中途改成 `off` 仍须沿用它完成合回与清理；若本轮已在主树按 `off` 开工，即使中途改成 `fork` 也继续在主树完成；遇到孤儿目录、残留分支或现场矛盾时绝不盲删，保留现场上报用户。
- 若已加载的指南包含执行前准备步骤，按指南完成前置检查与隔离准备；否则直接在当前工作区执行。
- **绝不手动标 DAG 完成**——节点完成状态由收尾命令落笔。

## 执行循环

派发 subagent 后**不要轮询等待**，运行时会在完成后唤醒你；同批互不依赖的 subagent 放同一条消息。每次派发前按 [`../shared/superworker/subagents.md`](../shared/superworker/subagents.md) 检查并发上限。

### Execute

- **`standard` 节点**：派 Execute subagent（可读写、可跑命令），prompt 固定三项：
  1. 读 `<本 skill 目录>/subagent-prompts/execute.md` 并照做
  2. 节点文档：`<intention.md 绝对路径>`（无则省略）与 `<spec.md 绝对路径>`
  3. 补充：`run.md`「已核事实」（工作目录绝对路径、子 agent 上限、已加载指南要求及项目约定）、生效指令清单、只读参照路径（若有）、本节点注意事项及必读文档
- **`light` 节点**：你自己完成实施、核验与写 `report.md`。
- **并行分组编辑**：操作一致时可并行派多个 subagent（受 `max_agents` 限制），它们**只改文件，不验证、不提交**；全数返回后再串行派一个集成验证 subagent 负责总验并出报告。
- 收到 `report.md` 后核对四项是否齐全，含糊则要求补交。

### 附加阶段

- 若 `sw config describe` 返回的激活指南要求在执行后运行附加阶段，按该指南的规则执行；若无此类激活指南或已被 `method` 跳过，直接进入收尾。
- 与指南无关，复审修复循环在节点生效的 `node_review_rounds` 不为零、且 `method` 技能未声明跳过外层复审时运行：**读 [`docs/review-fix.md`](docs/review-fix.md) 并执行其循环**；否则没有复审修复轮——直接进入收尾。

### 报告规范

报告统一放在 `.superworker/nodes/<节点 uuid>/` 根下（不建阶段子目录）：首轮执行 `report.md`、节点总回执 `run.md`、复审修复循环的 `review-{N}.md` / `fix-{N}.md`，以及已加载指南要求写入的各阶段报告。原始输出、长引用与探针数据放同目录 `temp/`，报告只写路径。

- `report.md` 等执行回执保持简洁（几十行）：做了什么、改了哪、核验读数，一行一条；一个节点只留一份 `report.md`。
- 只写读者手上没有的信息；过期读数直接覆盖或删除，不留旧指针。

## 收尾

按顺序执行以下 9 步（仅第 1、2 步并行）：

| 步骤 | 动作 |
|---|---|
| 1. 收尾前指南动作 | 若已加载的指南声明了收尾前动作，按指南执行；否则跳过 |
| 2. 写 `run.md` | 在主树写 `.superworker/nodes/<uuid>/run.md`（四节：做了什么、自主决策清单、已知未解决项、已核事实 + 改动清单与报告路径；若有第 1 步产物一并补入） |
| 3. 提交 / 合回 | `fork` 档按 [`docs/git-and-worktree.md`](docs/git-and-worktree.md) 完成合回与路径限定提交；`off` 档在主树严禁裸 `git add -A`/`git commit`——新文件用 `git --literal-pathspecs add -N -- <新文件>`，提交用 `git --literal-pathspecs commit --only -m "feat: <说明>" -- <本节点路径>`（失败仅用 `git --literal-pathspecs reset -- <新文件>` 撤销 `-N`，不动磁盘与其他文件）；非 git 工作区跳过 |
| 4. 最终核验 | 按已加载指南与 `spec.md` 完成判定逐条核验交付物、命令读数与格式标准（勿把共享主树无关模块的在制改动判为本节点故障），失败当场修；合回后他线又合入新提交时重跑。`fork` 档全数通过后清理 worktree 与分支（见 [`docs/git-and-worktree.md`](docs/git-and-worktree.md)） |
| 5. 自查 | 核对指令清单无遗漏；交付物、报告集、`.superworker/nodes/<uuid>/temp/` 各归其位（`temp/` 永不进版本库） |
| 6. 关节点 | 仅 `[pipeline]` 派发执行：`sw handoff --form` → `sw handoff` → `sw settle`（详规见 [`docs/close-and-handoff.md`](docs/close-and-handoff.md)） |
| 7. 提交记录 | 若存在 `.superworker/.git`，提交关节点产生的图、cycle 与交接单（否则记录留在本机） |
| 8. Push | 若处于 git 仓库且有远端，推送所有应推提交（遇拒时：主树干净才 `git pull --rebase` 再推；主树有在制改动则只 `git fetch` 并报告落后情况交用户，绝不强行 rebase/stash）；**全部推成功后才进入第 9 步** |
| 9. 推进 | 执行 `sw advance --cycle <cycle> --json` 并按返回的 `action` 收手或提示（详规见 [`docs/close-and-handoff.md`](docs/close-and-handoff.md)） |

- **进入第 6 步前，读 [`docs/close-and-handoff.md`](docs/close-and-handoff.md)**——第 6、9 步的读数与动作处理以它的章节为准。
- **手动触发（无 `[pipeline]`）**：跳过第 6、9 步，完成提交推送并向用户汇报产物位置即可。
- **面向用户的沟通只发生在为人停下的那一刻**：仅当本轮真的要停下来等人时读取并遵守 [`../shared/superworker/talking.md`](../shared/superworker/talking.md)——`manual` 模式的对话、`checkpoint` 停点，或 `auto` 模式遇卡死 / 需求冲突上报。等 subagent 回来、或 `auto` 模式下正常跑完收尾，都不属于这类停点，不读它。

## 参照与反模式

所有相对路径均以本 skill 目录为基准（可用 `cd ~/.zcode/skills/sw-conduct/ && pwd` 获取绝对路径；传给 subagent 必须用绝对路径）：

- 契约、状态机与不变量：[`docs/conduct-state.md`](docs/conduct-state.md)
- 手动开局与选线：[`docs/startup.md`](docs/startup.md)
- 同步、记录仓库与 worktree 手册：[`docs/git-and-worktree.md`](docs/git-and-worktree.md)（`worktree_mode` 不读 `off` 时在生效）
- 收尾命令、交接单读数与 `sw advance` 动作：[`docs/close-and-handoff.md`](docs/close-and-handoff.md)
- 节点归属与 `unassigned` 收编：[`docs/conduct-node-tags.md`](docs/conduct-node-tags.md)
- 按需复审修复循环：[`docs/review-fix.md`](docs/review-fix.md)（`node_review_rounds` 不为零时）
- 派发通路与 spawner 机制（DSH / ZCode）：[`docs/conduct-dsh-dispatch.md`](docs/conduct-dsh-dispatch.md)
- 角色卡：`subagent-prompts/`（`execute.md`；`review.md` / `fix.md` 供复审修复循环使用；`doc-sync.md` 与套件指南里的 Doc-sync 角色卡是同一份内容的两处存放）
- 生效配置与激活指南：运行 `sw config describe`；插件清单与诊断：运行 `sw doctor`
- **反模式**：开工前读 [`./anti-patterns.md`](./anti-patterns.md) 对照自查。
