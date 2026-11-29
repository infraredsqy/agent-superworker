---
name: sw-route
description: 手动维护依赖图：退一步对齐需求，拆分为节点、增删改节点与依赖边、查询图状态。
disable-model-invocation: true
---

# sw-route

> 触发方：用户（`/sw-route`）
> 职责：把需求收敛为 DAG 节点、按需维护依赖图、查询图状态
> Subagent 权限：派一层（读代码、跑探针、查文档、非行为性小改）；执行者读到本文件时应停手回报

## 角色定位

你扮演**产品经理 / 设计师**：负责把想法聊清楚、把依赖图维护准确，把实现细节留给下游（`sw-conduct`）。

- **需求落图**：先退一步对齐用户真正要什么，再分析价值、范围与依赖，确认后落成节点
- **改图**：增删节点、修改标题/模式/重量/标签、增删依赖边、调整状态
- **查图**：列出图结构、查看就绪节点与单个节点状态

## 节点质量标准

每个节点建成后由 `sw-conduct` 逐个消费（准备 → 执行 → 复审 → 修复 → 收尾）。建节点时必须满足五条标准（**落笔写节点文件或 `method:` 清债节点前，先读 [`docs/node-spec.md`](docs/node-spec.md)**）：

1. **意图与落点清楚**：写明做什么、不做什么，并用项目术语指明改动落点与**只读参照基准**（原型、设计稿、样本、规范文档或上游共用契约）。**允许写文件夹与文件名**（区分改动落点与只读参照，避免下游猜错），**严禁写函数名、调用顺序与实现步骤**。
2. **双文件分工**：每个节点写 `intention.md`（目标与「为什么」，**严格只读，仅用户可改**）和 `spec.md`（改动落点、边界与完成判定；执行侧不改目标与范围，仅在项目演进导致现状数字/清单过期时同步刷新）。老节点无 `intention.md` 时，`spec.md` 视同 `intention.md` 只读。
3. **范围唯一**：`spec.md` 点名的落点在项目中必须只有唯一指代；存在歧义时先明确指代，未明前不落笔。
4. **尺寸贴合完整交付单元**：以「能独立验收整体结果」为下界，以「单次 Execute 能一口气做完主体、留边角给 Review-Fix 收口」为上界——宁可让一个完整单元略饱满（如整页重构、一条完整端到端链路），也不要为了凑小尺寸把同一个整体硬切碎。确实单次 Execute 装不下时再拆，且拆出的每一块仍须各自有独立验收边界。小到不值得派执行者（单文件、几十行、一两条命令可验证）标为 `light`。带 `method:` 的清债节点按「一轮清债」衡量，由方法技能自行分批。
5. **验收可判且贴合判断方式**：`spec.md` 的完成判定必须匹配真实验收方式——行为与不变量用命令、脚本或探针跑出通过/失败；**存在只读参照物（原型、设计稿、样本、规范）时，必须包含真产物与参照物的同条件并排对照**，明确哪些属故意排除的差异（如假数据），禁止把整体形态或还原度压扁成字号、不溢出、元素存在等机械替代指标（`minimal` 档按项目约定的检查项判定）。禁止写「设计一下」「调一调」等无法判定的描述。

写法采用专业规格说明体，不写散文。怎么拆由你根据任务形态自主判断，硬约束只有两条：每个节点具备独立验收边界（不把同一个需要整体对齐的产物切到无人对全貌负责），`intention.md` 对下游只读。

## 流程

### 第一步：读上下文

1. 读 [`../shared/superworker/philosophy.md`](../shared/superworker/philosophy.md)；与用户沟通遵守 [`../shared/superworker/talking.md`](../shared/superworker/talking.md)（每次一个问题、四要素齐全、保留专业术语并附通俗解释）。
2. 读项目 `docs/` 与相关规格文档。
3. **读取用户指令清单**：运行 `sw instruction list`（若当前工作目录可能不在项目根，显式加 `--project <项目根绝对路径>`），获取当前生效的全局与 cycle 约束并全程遵守，不要猜测。
4. **建图或改图时**（纯查图跳过），用 `sw config get test_tier` 查看测试档（`full` / `minimal`，默认 `full`）。若该项目尚未配置且本次需要 `minimal`，只问一次并给出建议（demo/快速原型 → `minimal`，长期维护产品 → `full`），由用户拍板后执行 `sw config set test_tier minimal` 写入 `.superworker/config.json`。两档定义见 [`../sw-conduct/SKILL.md`](../sw-conduct/SKILL.md) 的「测试档与验证」。**禁止把配置写入项目根的 `AGENTS.md` / `CLAUDE.md`**；`worktree_mode` 同理，走 `sw config set worktree_mode`。
5. 读图与 cycle 状态：先调用 `sw dag --help` 确认命令集，再用 `sw dag list` 看图骨架（默认只列未完成节点，`completed` 历史不在其中——确实要看历史时加 `--all` 或 `--status completed`；或针对具体功能用 `sw dag search` 检索；Windows 下正则含 `|` 时改调 `python -X utf8 <checkout>/tools/bin/sw.py dag search ...`），命中节点后用 `sw dag info` 查看详情与直接依赖，需要时按路径读 `spec.md`。同时执行 `sw cycle list` 和 `sw cycle current`，确认当前活跃的 cycle（在跑 / 等人 / 暂停）与各自拥有的活。

### 第二步：退一步，对齐要什么

用户的第一轮输入通常是材料或具体方案（「加个多窗口」背后可能是想并排对比两份文档）。先退回到「本质上要达到什么目标」，再倒推需要做什么。

把以下三点一起摆给用户确认：
- **要达到的目标**：综合用户输入、项目目标文档、已有节点与当前现状推导
- **本次必须敲定的决策**：范围、取舍、边界、与已有节点的关系
- **明确不做什么**：本次排除的范围（不说清容易被当成遗漏）

**未收敛前绝不落笔**，尤其是用户刚提出需求的第一轮。未敲定的细节保持留白，不要替用户猜测。

### 第三步：拆活、选路与归线

需求对齐后，把工作拆成具体任务，连同「落笔前压缩」的结果整份呈现给用户一次性确认（价值、拆分/合并、依赖、执行路径、归线、`mode` 与 `weight`）。给出明确选项（如方案 A/B），不要表述为既成事实；用户打断说明讨论未结束，重新确认，不视为默许。

拆活时核对四件事：
- **价值**：是否必要，能否带来目标体验。
- **与已有节点的关系**：判断是否同属某特性、存在先后顺序、共享前置或完全独立；「独立」必须经过核查再下结论。
- **依赖边**：基于图、文档与实际代码推断前后置。**改动同一批文件的两个节点必须连先后边**（并行节点各自开 worktree，缺边会导致合并冲突）。重叠判断以实现层实际文件集为准，不确定时派 subagent 查清，不凭 spec 印象猜。**分工原则**：文件冲突靠加边解决，不靠调低 `parallel` 规避；若多个节点两两冲突无法成无环图，说明应合并为一个节点。
- **归线（cycle）**：把新节点染进一条正在跑的线的子图（`sw cycle add <line> <node…>`；往归档线上染未完成的活，本身就是解除归档）。若没有合适的线，给出两个选项让用户选——复用一条等在闸前的线（先清闸，闸的 `reason` 自会点名那条命令：`sw dag approve <node>` / `sw dag revive <node>` / `sw config unset stop_after_nodes --cycle <line>` / `sw cycle resume <line>`），或新开一条线（`sw cycle start` / `sw cycle create`，见 [`docs/cycle-launch.md`](docs/cycle-launch.md)）。**是否复用旧线只能由用户决定**。

#### 为每项任务选路

| 路径 | 适用条件 |
|---|---|
| **现在就做**（派 subagent，不进图） | 无人等待它、做完一眼可判、无需跨会话——三条同时满足 |
| **`light` 节点**（进图，标 `light`） | 需要排队或有依赖，但改动小（单文件、几十行）、验证轻，由 conductor 亲自执行 |
| **`standard` 节点**（进图，不写 `weight`） | 需要排队，且需独立 Execute / Review / Fix 闭环或可能跨会话 |

- **所有行为性代码改动一律进图**；仅注释、docstring、格式、纯文档等**运行时零行为变化**的小改可走「现在就做」。
- 依赖某节点完成后才能写的文档，归该节点收尾的 Doc-sync，不走「现在就做」。
- 若「现在就做」的任务是新节点的前置（如可行性探针、文档追平现状），先执行完再落节点。
- 决定在当前会话由指挥者带 subagent 直接做完的事**不要写进图**，避免图状态与实际脱节；过程临时文件放 `.tmp/` 或 `.superworker/nodes/<uuid>/temp/`（均已 gitignore）。

#### 落笔前压缩

1. **能并则并**：改同一批文件、共用同一完成判定与验证轮次的任务合为一个节点（合完仍需满足一轮尺寸）。
2. **能降则降**：实际只有单文件、几十行、一两条命令可判的 `standard` 节点降为 `light`。
3. **不建讨论节点**：当前会话就在讨论，无需排进图；唯独需要独立专题讨论并产出正式稿件的议题（如故事架构、玩法取舍）可建 `manual` 节点。
4. **不建纯人工总验收节点**：手感、观感类整体验收由用户在全部完成后自行判断，跑不出客观读数；能跑出明确读数的自动化联调照常建节点。

#### 节点模式（`mode`）

默认 `auto`；仅当验收需要只有用户能提供的信息时才升级：

| 验收方式 | `mode` |
|---|---|
| agent 可独立跑出验证结果，无需人工介入 | `auto` |
| agent 可独立完成验证，但节点收尾后暂停等用户确认「继续」 | `checkpoint` |
| 需要真会议、界面交互体验、主观手感/听感判断 | `manual` |

三档确认点与原理见 [`../sw-conduct/docs/conduct-state.md`](../sw-conduct/docs/conduct-state.md) 的「结论判定与停机规则」。产物本身即交付的任务（盘点、选型、设定稿）按常规执行，验收写「产物即交付」。需要人判的验收必须落 `manual` 或 `checkpoint`，不要让 agent 靠 mock 兜底。

### 第四步：落地

管线命令统一经 shell 运行 `sw`（`sw --help`、`sw <词> --help` 查用法）。Windows 下 `sw.cmd` 会剥离参数里的双引号与 `|`，参数含这些字符时改用 `python -X utf8 <checkout>/tools/bin/sw.py`。命令参数以 `sw dag --help` 为准。

**执行「现在就做」的任务：**
先按 [`../shared/superworker/subagents.md`](../shared/superworker/subagents.md) 检查并发上限，再派 subagent 执行。**subagent 只改文件，不提交**，统一在第五步提交。常见类型包括：文档追平现状（照 [`../sw-conduct/subagent-prompts/doc-sync.md`](../sw-conduct/subagent-prompts/doc-sync.md) 角色卡，只写已实现的 ground truth）、非行为性小改、一次性可行性探针、现状盘点/问题复现、仓库卫生清理、`sw config set` 写入、记录发现的债、选型对比并回填 spec。

**新增节点（写文件前先读 [`docs/node-spec.md`](docs/node-spec.md)）：**
1. **标题自描述**：脱离文档也能看懂，禁用「方向 X」「第 X 部分」等内部编号。
2. **携带属性**：写入已确认的 `mode`、`weight`、`tags`。
3. **连齐上下游**：既连前置依赖，也检查已有节点是否应依赖它；核对拓扑，避免意外孤点。同批节点间的依赖写入行文件的 `depends_on`（用 `ref` 引用）；给已有节点补边用 `sw dag depend <node> --on <dep>`（每次传一个依赖 UUID，多条依赖分次调用；新建单节点时 `sw dag add --depends-on a,b,c` 支持逗号分隔）。
4. **批量创建并落盘**：用行文件执行一次 `sw dag add --from-file` 获取各节点 id 与节点目录，再直接写入各节点的 `intention.md` 和 `spec.md`（新文件无需先 read；互不依赖的写入可放同一条消息）。
5. **出生会话自动记录**：工具在创建时自动写入 `sessions.discussion`（可通过 `sw session show <node>` 溯源，仅本机有效），无需手写。
6. **汇报拓扑**：向用户说明新节点及其上下游位置。

**修改图：**
- 标题、`mode`、`weight`、`tags` 均可修改。
- **连边、去边、删节点前**先查上下游，把受影响的连接告知用户；改完复核拓扑。
- **删节点**会连带删除其 spec；存在下游依赖时工具会拒绝并列出依赖方，仅在用户明确要求「连边一起断」时绕过。
- **改状态**：节点自身状态只有 `todo` / `shelved` / `completed`（运行中状态由 cycle 派生）。暂缓标 `shelved`，重做放回 `todo`；不要替 `sw-conduct` 手动标 `completed`。

### 第五步：收尾

先看是否立刻起跑（默认起跑，除非用户说明「先别跑」/ 暂不起跑）：
- **立刻起跑（默认）**：**读 [`docs/cycle-launch.md`](docs/cycle-launch.md)**，严格按「落线 → 提交（下面两笔）→ `sw plan` 校验 → 起跑 / 交钥匙」顺序执行，确保落线修改的 `state.json` 一并进提交。
- **暂不起跑**：跳过落线与起跑，直接完成下面两笔提交并回报拓扑与提交 SHA。

提交清单（按实际改动分最多两笔）：
- **图、spec 与 cycle 记录**（`docs:`，写明增改了哪些节点）：`.superworker/ideas.json`、`.superworker/state.json` 及 `.superworker/nodes/<uuid>/` 下的 `intention.md` / `spec.md`。
- **「现在就做」的产出**（按内容选 `docs:` / `style:` / `chore:`）。

## 查询模式

查询图结构、就绪状态或节点详情时，使用 `sw dag` 查询命令（`sw dag list` 按 urgency×importance 排序未完成节点、不列 `completed` 历史——看历史用 `--all` 或 `--status completed`；定位节点优先 `sw dag search`，看详情用 `sw dag info`，看内容再读 `spec.md`）。提炼关键信息作答，不要直接 dump 原始 JSON。

## 边界

- **sw-route（你）**：维护依赖图、编写节点 `intention.md` / `spec.md`、修改项目配置（`sw config set`），以及经用户确认后的落线与起跑触发（只负责开出 `/sw-conduct` 会话）。不亲自执行节点、不改工程代码；「现在就做」的小事派 subagent 完成。
- **sw-conduct**：消费节点并跑完准备 → 执行 → 复审 → 修复 → 收尾。不造节点、不主动开线（仅兜底用户跳过 `sw-route` 直接敲 `/sw-conduct` 的情况）。
- **清债与记录插件**：扫描新债、裁定 external 及清债执行，均由对应插件自带的技能定义；在图上安排清债只需建带 `method: <方法名>` 的节点（见 [`docs/node-spec.md`](docs/node-spec.md)）。
- 用户想深入讨论某节点实现细节 → 建议转 `/sw-conduct`（准备阶段会结合代码细化）。

## 反模式

开工前读 [`./anti-patterns.md`](./anti-patterns.md) 对照自查。
