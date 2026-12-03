# 派发通路与 spawner 机制（DSH / ZCode）

> 本文件说明 `sw` 管线开会话的**壳层 spawner 架构、鉴权与失败模式**，供排障与跨宿主理解；操作步骤见 [`../SKILL.md`](../SKILL.md) 与 [`./close-and-handoff.md`](./close-and-handoff.md)，状态与恢复见 [`./conduct-state.md`](./conduct-state.md)。
>
> 实现位于 `tools/conduct/spawn/`：`dsh-spawn.ps1`（DSH 宿主）、`zcode-spawn.ps1`（ZCode 宿主）共用外壳 `spawn-common.ps1`，由 `conduct_spawn.py` 统一拼装参数。

## 1. 唯一开会话入口

`tools/conduct/pipeline/writer.py` 的 `spawn_session()` 是管线**唯一**开会话的入口：经 `spawn/conduct_spawn.py` 调用对应的 spawner 脚本，把已经落盘的 prompt（`.superworker/meta/launch/<cycle>/<node>/prompt.txt`）注入新会话。

- **调用方**：`sw advance`（认领、落材料、开会话一步完成）与 `sw dispatch <cycle>`（只为当前已持有节点开会话）。`sw plan` 只读、`sw settle` 只做记录，两者都不 spawn。
- **强约束**：`-PromptFile` 必填，没有 prompt 的调用当场报错退出；conductor 自己不手敲宿主 API，所有开会话动作一律走工具。
- **技能自跑链**：`spawn/chain-spawn.py` 复用同一套 spawner 入口与降级标记机制，但其 prompt 落在自有目录（`.superworker/repair/chain/…`），不经过管线 claim 互斥。
- **会话 ID 回写**：spawner 成功时输出的末行 `spawned: session <id> (…)` 是链上唯一报出会话 ID 的地方，管线据此将其写入该节点仅在本机有效的会话交接单。

## 2. Spawner 选路与策略

选哪一份 spawner 由工具按「最具体优先」自动解析（`writer.resolve_spawner` + `spawn/host.py`），不由调用方硬拼：

1. **当场点名**：命令行 `--spawner <dsh|zcode|path>`（`sw advance` / `sw dispatch` 均支持）。
2. **线层策略**：`sw config set spawner dsh|zcode --cycle <cycle>`（**只收枚举词、不收本机路径**，避免把机器本地路径写进共享记录）。
3. **本机环境变量**：机器级覆盖。
4. **宿主自认**：探测当前 shell 所属宿主，答不上来时默认回退到 `dsh`。

会话使用的模型归 spawner 一侧当场定（ZCode 的 `--model` / `DSH_CONDUCT_SPAWN_MODEL` 环境变量）；`sw advance` / `sw dispatch` 的命令行上没有模型参数。

## 3. DSH 通路（`dsh-spawn.ps1`）

### 三处实测校准

1. **斜杠端点**：`workspace/create`、`session/create`、`session/prompt`——必须用斜杠，点号写法（`session.create`）会返回 `not found`。HTTP 形态为 `POST {base}/api/{method}`（`base` 默认 `http://127.0.0.1:3080`）。
2. **信封形状**：`payload` 必须**恰好包含一个普通对象 `args`**，端点参数落在 `args.request` 下；成功响应读 `result.value`，`result.ok=false` 时错误详情在 `result.error`。
3. **先取工作区 ID，再只传 `workspaceId`**：仅传 `cwd` 建出的会话不会进入 GUI 工作区分组（散落在「未分组」）。应先调用幂等的 `workspace/create` 取 `workspaceId`，建会话时**只传 `workspaceId`、不传 `cwd`**（端点拒绝两者同时出现，会话工作目录自动继承该工作区）。

### 鉴权方式

`/api` 端点走浏览器会话 cookie 鉴权。`dsh-spawn.ps1` 读取本机 DSH 已落盘的持久签名密钥（`~/.dsh/.credentials.yaml` 中 `client-connection/browser-session` 的 `secret`），经 `New-BrowserSessionCookie` 签出与 `dsh web` 同形的 cookie。

**不用 launch token**：launch token 在每次重启 `dsh web` 时都会重新生成且不会回写旧日志，重启即 401，无法支撑跨重启的长链路；持久签名密钥跨重启依然有效。

## 4. ZCode 通路（`zcode-spawn.ps1` + `zcode-dispatch.py`）

> **实验性支持，不做长期保证**：该通路直接写入 ZCode 桌面自有数据库，ZCode 升级改变表结构或字段语义时可能静默失效，改动前需先在临时库沙箱（`ZCODE_DATA_BASE_DIR` + `cases_zcode.py`）验证。

- **机制**：不走 HTTP，而是往 `~/.zcode/v2/tasks-index.sqlite` 的 `automations` 表插入一条任务记录，由 ZCode 桌面自己的调度器建出会话，使会话出现在 GUI 任务列表中（外部 CLI 直开的会话不会进入列表）。
- **共用外壳**：参数校验、prompt 校验与降级标记读写均收在 `spawn/spawn-common.ps1`，确保两条通路在失败落标与参数契约上完全一致。
- **默认权限档**：默认写入 `mode = yolo`（完全访问），避免无人在键盘前时会话卡在首次编辑确认；有人盯屏或只读任务时可通过 `--mode` 收紧为 `build` / `edit` / `plan`（验证真实生效档位需看会话本身，任务行不反映真实档位）。
- **模型缺省**：未点名模型时使用 `zcode-dispatch.py` 中的缺省常量；命令行 `--model` 或环境变量可覆盖（注意环境变量为宿主进程启动时的快照，修改后需重启宿主）。

## 5. 失败模式、降级标记与排障

- **旧 session 一律不复活**：每次派发都创建全新会话。
- **退避重试与降级标记**：spawner 对 API 调用自带递增退避重试；全部失败（含环境缺 python 等外壳错误）时，按 `spawn/marker.py` 定义的正本路径与形状写入按线命名的降级标记文件，下次 spawn 成功时自动清除。**标记存在 = 派发链已断**，需按 [`./conduct-state.md`](./conduct-state.md) 的「故障恢复」人工接管。
- **演练开关**：设置环境变量 `DSH_CONDUCT_SPAWN_DRY_RUN=1` 时，`sw dispatch` / `sw advance` 完整走完拼装与上报流程但不真正打开会话。`sw dispatch --dry-run` 是另一扇只读的门：预演插件闸门并打印将开哪些会话，什么都不开、什么都不写——两个开关各管各的，词面上也分得清。
- **排查顺序**：
  - `401`：核对 cookie 签名与 `~/.dsh/.credentials.yaml`。
  - `404`：检查方法名是否误写成点号形式。
  - `result.ok=false`：直接读 `result.error`。
  - 会话已建但在 GUI「未分组」：检查是否误传了 `cwd` 而非 `workspaceId`。
  - 防双派发：遇工具拒绝时先查该节点是否已有会话在运行，切勿强行重派。
