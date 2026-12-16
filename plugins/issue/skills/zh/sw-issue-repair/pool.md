# issue 池（共享口径）

> 供 `sw-issue-scan`、`sw-issue-discuss`、`sw-issue-repair` 共用。命令参数以 `--help` 为准，本页只定义口径。

issue 池存放在项目的 `.superworker/issues/`，是统一的质量债清单。`source` 仅标识来源：`scan`（扫描入池）、`manual`（用户手工记录）、`conduct`（执行会话中发现）。

## 只通过工具访问

操作前先通过 `sw issue --help` 与 `sw issue <verb> --help` 查看命令与参数。

- **所有读写必须走 `sw issue` 命令**。**严禁直接读取 `.superworker/issues/issues.json`**：文件体量大、浪费上下文，且会绕过工具自身的统计口径。
- **问什么用对动词**：要数量用 `sw issue status`（出计数、不出行）；要看按模块的分布用 `sw issue by_module`（返回 `{module: {count, weight}}`，按权重降序）；挑下一个动手用 `sw issue top`。`sw issue list` 是逐行读——一行一条、按状态组头排，默认只列未结的条目（`open` / `acknowledged` / `resolving`）；已结的留在池里当去重记忆，`--all` 才把已结的（`resolved` / `rejected`）连同各自的组头一起打出来。`--verbose` 给出整条记录的 JSON。

## 批量操作

- **批量入池**：`sw issue add --from-file <JSON数组文件> [--auto-id]`（文件为 JSON 对象数组，而非逐行 JSONL；`--auto-id` 为缺失 `id` 的项自动生成 ID）。整批先校验后写入，任一项字段非法会拒绝整批且不写入任何字节；池中已存在的重复 ID 仅告警跳过。批量文件可暂存 `.superworker/meta/batch/`（或扫描临时目录），用完即删。
- **原生多 ID 命令**：`sw issue mark <id1> <id2> ...`（记录扫描存活确认，未知 ID 记入返回结果不中断）与 `sw issue export_plan <id1> <id2> ...`（导出合并执行计划）。
- **单条变更动词**：`sw issue update <id> ...`、`sw issue resolve <id> ...`、`sw issue reject <id> --reason "..."`、`sw issue acknowledge <id> ...`、`sw issue remove <id>` 均只接受单个 `<id>`；修改或结单多条记录时逐条调用。

## 字段与统计口径

- **状态**：`open` / `acknowledged` / `resolving` 属于 **actionable**；`resolved` / `rejected` 不计入。
- **`decision`**：
  - `autofix`：可自主修复。**凡已拍板且条目内写明解法的一律为 `autofix`**——即使落在其他节点或 cycle 中亦同。
  - `external`：存在需用户拍板的取舍。
  - `unknown`：尚未裁定（入池默认值）。
- **加权和**：由 `sw issue weight` 计算，仅统计 actionable 且 `decision != external` 的条目，按严重度权值累加。**权值以插件代码 `plugins/issue/tools/storage.py` 中的 `SEVERITY_WEIGHTS` 为唯一准绳**，不在此处重复抄写。`unknown` 与 `autofix` 同样计入权重；改判 `external` 后移出计数。
- **严重度**：
  - **P0**：存在重复且带 bug 风险，或位于核心业务路径。
  - **P1**：职责越界阻碍迭代（如 UI 含业务逻辑、逻辑层碰 DOM、跨层依赖）。
  - **P2**：结构改进可提升迭代效率（可提取的重复模式、散落配置、单功能需改 3+ 文件）。
  - **P3**：代码整洁度问题（命名、过时注释、死代码、格式）。
- **大规模重构单独立条**：涉及 ≥3 个文件且需改动模块间依赖的重构信号，单独立一条并建议转 `/sw-route` 建节点进图。池中只记债与判据，不展开重构方案。
- **入池前去重**：新条目入池前先用 `sw issue search` 检索池子，相同问题去重合并，避免同一笔债出现多份记录。
