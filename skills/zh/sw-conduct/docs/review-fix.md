# 独立复审与修复循环（按需模块）

> 何时读取：当 `sw config describe --node <id>` 的 `guides:` 块返回本文件（即生效的 `node_review_rounds != 0`）且节点所用 `method` 技能未声明跳过外层复审时读取。当 `node_review_rounds = 0` 或被 `method` 跳过时，不要读取本文件。

## 收敛控制与优先级链

- **读取与覆盖优先级（由低到高）**：从 `sw config describe --node <id>` 读取 `node_review_rounds` 与 `on_review_limit` 的生效值和来源层；覆盖优先级为 `项目 / cycle 继承默认 < method 技能自声明 < 节点显式覆写`（`sw config set node_review_rounds <值> --node <id>`）。
- **`node_review_rounds` 语义**：
  - **`0`**：直通。Execute 完成后跳过 Review 与 Fix，直接进入收尾。
  - **`N`（正整数）**：最多执行 `N` 轮独立 Review。第 `N` 轮若仍有 `critical > 0`，执行最后一轮 Fix 后**不再回审**，按 `on_review_limit` 决定后续动作：
    - `stop`（默认）：停手并上报用户，附带未解决项与证据。
    - `continue`：将未解决项记入 `run.md` 的「已知未解决项」，按正常收尾继续推进。
  - **`unlimited`**：持续执行 Review → Fix 循环直至 `critical = 0`。

## Review

- 派**一个只读 subagent**，prompt 固定三项：读角色卡 `../subagent-prompts/review.md`（传给 subagent 时展开为绝对路径）/ 节点 `<intention.md 绝对路径>`（无则省略）与 `<spec.md 绝对路径>` / 本轮补充（判尺、只读参照路径、注意事项与本轮报告路径 `.superworker/nodes/<节点 uuid>/review-{N}.md`）。
- **报告口径**：`review-{N}.md` 落在 `.superworker/nodes/<节点 uuid>/` 根下，是判断载体，写清到修复方可直接动手的程度，不以行数卡死。
- **两级结论**：
  - `critical`：阻塞交付的问题（`intention` 未达、错误、违背 `spec` 硬边界或带出处阈值）——清零前不算通过（达到 `node_review_rounds` 上限按 `on_review_limit` 处理除外）。
  - `minor`：不值得再开一轮复审的细节问题——记录后修掉即可，**只有 minor 的轮次修完不再回审**。
- **争议裁决**：不认同某条 `critical` 时**严禁自行判误报**，把争议写成验证 prompt 重跑一次复审；仍无定论交用户。
- **中立原则（禁止泄漏上一轮）**：每轮复审 prompt 严禁包含上一轮问题原文、修复方做了什么或你的评价（直接沿用首轮补充即可）。仅当通用边界本身改变时（如用户调整范围），更新边界描述，不针对单条旧发现下禁令。

## Fix

- **`critical > 0`**：派**新的** Fix subagent（角色卡 `../subagent-prompts/fix.md`，传给 subagent 时展开为绝对路径），prompt 固定三项：
  1. `review-{N}.md` 路径（不要把问题原文抄进 prompt）
  2. 节点 `<intention.md 绝对路径>`（无则省略）与 `<spec.md 绝对路径>`
  3. 补充：工作目录绝对路径、已加载指南与套件测试档位 / 快档命令口径、你已裁定的一句话补充结论与本轮报告路径（主工作树 `.superworker/nodes/<节点 uuid>/fix-{N}.md`；几十行的简洁回执）
  - 若当前轮次 `< node_review_rounds`（或为 `unlimited`），修完回 Review。
  - 若当前轮次 `== node_review_rounds`，修完不再回审，按 `on_review_limit` 执行 `stop` 或 `continue`。
- **`critical = 0, minor > 0`**：派修复但不回 Review；由修复方按项目约定自证并逐条核对。修不动的记入本轮报告与 `run.md` 的「已知未解决项」（在本节点收口，不传给下一节点）。
  - 套件的 Doc-sync 阶段在生效时，若本轮修复只碰代码且不改公共名称或接口，可与收尾第 1 步 Doc-sync 并行派发；否则先修完再派 Doc-sync。
- **`light` 节点**：Review 仍保持独立，且复审的 `critical` 由复审说了算（有争议时重跑一次复审，仍判不出来交用户）；Fix 轮由你亲自按 `../subagent-prompts/fix.md` 的纪律修复并写 `fix-{N}.md`。
- **卡死识别**：同一问题反复修不动，或连续两轮复审的同一性标记落在同一批位置时，停下核对 `intention.md`、`spec.md` 与项目目标文档：
  - 若冲突源于你自己推导出的约束（预算、配额、上限等）：直接修改或删掉该推导约束，记入「自主决策清单」后继续。
  - 若对照 `spec.md` 与目标文档仍无法裁决：停手上报用户，标为「已知未解决」，附证据与已尝试方案。
