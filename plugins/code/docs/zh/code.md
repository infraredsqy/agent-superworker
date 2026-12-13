# 代码工程套件规程（按需模块）

> 何时读取：当 `sw config describe --node <id>` 的 `guides:` 块返回本文件（即生效的 `code = on`）时由 `sw-conduct` 读取，或由 `sw-route` 在配置 `test_tier` / 执行文档追平时引用。当 `code = off` 时不要读取本文件。

## 旋钮

代码工程套件的三个旋钮均支持四层（`node → cycle → project → global`），生效值与来源层由 `sw config describe --node <id>` 读取（单项查询时传 `sw config get <键> --node <id>`）：

- **`code`**（`on` / `off`）：控制工作区、线或节点是否挂载代码工程套件；为 `off` 时，所有声明 `requires: ["code"]` 的子插件（如 `file-split`、`test-audit`、`issue`，清单见 `sw doctor`）静默不触发。
- **`test_tier`**（`full` / `minimal`）：控制测试编写与每轮/收尾验证深度。
- **`doc_sync`**（`on` / `off`）：控制节点收尾时是否派发文档同步。

## 测试档与验证（`test_tier`）

准备阶段从 `sw config describe --node <id>` 读取 `test_tier` 和 `doc_sync`，随补充信息传给 Execute / Review / Fix（`light` 节点自己遵守）。

| 维度 | `full`（完整套装） | `minimal`（一切从简） |
|---|---|---|
| 是否写测试 | 新增逻辑补测试，**只锁不变量**（不锁公式、快照或实现细节） | **默认不写**；仅当「不验就会静默出错」时补，并说明拦截哪种静默错 |
| 保留什么 | 全套；超标时由维护通道插入维护节点 | 仅保留数值/精度对拍、跨源结构一致性、极难触发的路径 |
| 每轮验证 | 快档（改动文件对应的用例） | 项目约定的检查项 / 探针 / 跑一局 |
| 复审看缺测试 | 该补未补 → 记问题 | 缺普通测试放过；缺防静默错验证 → 记问题 |

- **验证分档与收尾第 4 步**：每轮跑快档，收尾第 4 步由指挥者跑一次全量（均以项目文档为准；`minimal` 档不造测试套件）。快档慢得忍不了时走测试体检插件（`sw doctor` 查看对应插件与方法），不要靠多跑或少跑全量来绕。报告必须附实际命令与计数，`full` 档还需附**默认单轮验证（分档则快档，未分档则全量）的实测耗时秒数**，无证据视同未跑。
- 若 `spec.md` 与项目文档均未写验证命令，停手请用户回 `sw-route` 补齐。
- 若项目为 `minimal` 档而 cycle 配了依赖全量套件耗时的读数，上报矛盾并附上关闭命令：`sw config unset <旋钮名> --cycle <cycle>`（旋钮名从 `sw doctor` 的插件清单查，填读数槽名会被拒）。

## Subagent 代码验证补充

当 `code = on` 时，指挥者将以下要求并入 Execute / Review / Fix 补充说明：

- **Execute / Fix 每轮验证**：运行**本项目的快档命令**（从项目文档获取，不照搬其他项目）加上本轮实际改动文件对应的测试用例；`minimal` 档按项目约定的检查项或探针验证。节点收尾的全量验证由指挥者负责，subagent 不跑全量。
- **并行分组编辑**：只改分配的文件组，不编译、不跑测试、不提交，留待后续串行集成验证统一完成。
- **测试纪律**：遵守 `full` / `minimal` 写测口径；**严禁通过改弱断言或删减测试来绕过失败**。启动服务或拉起进程时，避免弹窗、使用测试端口并将临时输出写入系统临时目录。
- **报告口径**：Execute 报告的第 2 项写明新增测试（`minimal` 档无新增写「无」）。

## 文档同步（`doc_sync`）

- **`doc_sync = on`**：收尾第 1 步派发 Doc-sync subagent（使用同目录下的 [`./doc-sync.md`](./doc-sync.md)，其绝对路径也会由 `sw config describe` 的 `guides:` 块返回，传给 subagent 时必须用绝对路径），**在工作树上跑**（`fork` 在 worktree，`off` 在主树），与写 `run.md` 并行。若本轮只有 `minor` 修复且修复只碰代码、不改公共名称或接口，也可与该轮修复并行。
- **`doc_sync = off`**：跳过文档同步，直接写 `run.md`。
