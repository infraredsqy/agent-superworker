# Git 同步、记录仓库与 Worktree 手册

> 何时读本文件：`worktree_mode` 不读 `off` 期间（准备第 4 步 fork、收尾第 3~4 步合回与清理），或处理 git 同步冲突（准备第 0 步）、提交记录仓库（收尾第 7 步）时。

## 一、`.superworker/` 的同步与冲突处理

记录归跑管线的这台机器：它不进项目仓库（`sw init` 把 `/.superworker/` 写进仓库的 `info/exclude`）。除非它自己立了仓库（存在 `.superworker/.git`）——那时历史、远端与合并都归那一份。记录只在本机时，换机、重克隆与 `git clean -xdf` 都会带走它。

### 准备第 0 步：拉取同步

**两条命令都必须在项目根执行**（fork 模式下切勿在 worktree 目录内执行 `git -C .superworker`）：
- 记录（存在 `.superworker/.git` 且有远端时）：`git -C .superworker pull --rebase`
- 代码（有远端时）：先 `git fetch`；**仅当主树无未提交已追踪改动且无进行中 git 操作时**执行 `git pull --rebase`。主树存在无关在制改动时绝不强拉、绝不自动 stash/reset/checkout，在 `run.md` 记下实际基线 `HEAD` SHA 与落后情况后直接开工。
- 无 `git remote` 的仓库直接跳过 pull 与 push。

### 冲突处理

- `.superworker/` 下的记录 JSON 由自定义合并驱动处理（图、cycle、指令、交接单按领域规则合并；其他带集合键且项含 `id` 的 JSON 按条目求并）。
- `config.json` 显式退出合并驱动，两侧均改时按冲突保留本侧交用户裁定。
- **遇到合并驱动报错或代码冲突**：严禁自行乱合。若卡在 rebase 中途，先 `git rebase --abort`（记录仓库则 `git -C .superworker rebase --abort`）还原现场，再上报用户。
- 若被本地未提交改动阻塞（多为上个会话提交未落地），重试一次；仍失败则停手问用户。

### 收尾第 7 步：提交关节点记录

节点代码与文档已在第 3 步收成主树的一次 `feat:` 提交；第 7 步只收关节点命令写入的图、cycle 与交接单（整盘一份，并行节点可能已顺手提交）：

- **有记录仓库（`.superworker/.git`）**：连同本节点的 `run.md` 与报告集一起提交到记录仓库：
  ```pwsh
  git -C .superworker status
  git -C .superworker add -A
  git -C .superworker commit -m "chore: record node <节点id> close (slip, cycle state)"
  git -C .superworker push        # 有远端才推
  ```
- **没有记录仓库**：跳过此步，记录留在本机磁盘。

`git push` 被拒时：仅当主树干净且无进行中 git 操作时先 `git pull --rebase` 再推（冲突交用户）；若主树有在制改动，只做 `git fetch` 并将落后情况报给用户，绝不强行 rebase/stash。若推送卡死，停手告知用户：修好推送后执行 `sw advance --cycle <cycle>` 即可（节点已 `sw settle`，无需重收）。

### 记录被项目 git 跟踪时

旧工作区可能把 `.superworker/` 提交进了项目仓库；记录不该待在那里，`sw init` 见到这种状态会拒绝落任何字节。修复由 agent 自己敲这两步：

```pwsh
git rm -r --cached .superworker      # 只出索引：磁盘文件与历史都不动
git commit -m "chore: untrack the superworker ledger"
```

再跑一次 `sw init` 补上 `info/exclude` 里那一行，`sw doctor` 的 `record-tracked` 格随之转绿。此后 `.superworker/` 不再被 `git add .` 扫进去。

---

## 二、`worktree_mode` 与 Fork / 合回规程

`worktree_mode` 按 `cycle > project > global > 出厂默认` 解析（用 `sw config describe --node <节点id>` 现读；按线覆盖用 `sw config set worktree_mode <值> --cycle <cycle>`，`sw config unset worktree_mode --cycle <cycle>` 恢复继承）：

| 档位 | 行为 |
|---|---|
| `off` | 主树直做，无 fork 与合回。提交严格限定本节点精确路径（`git --literal-pathspecs add -N` + `commit --only`），严禁裸 `git add -A`/`git commit`；并发写同一路径仍需外部协调 |
| `fork`（git 仓库默认） | 每节点从已提交 `HEAD` 建独立 worktree（允许主树有无关未提交改动），收尾快进 squash 合回并清理后才允许 `sw settle` |
| `reuse` | 工具暂未支持：读到此档停手交用户改档，**严禁手工 `git worktree add` 凑数** |

以下规程适用于 **`fork` 档**。

### 1. Fork（准备第 4 步）

**直接运行一条命令**：
```pwsh
sw fork-worktree <节点id>
```
它允许主树存在无关的未提交改动（从已提交 `HEAD` 建树，绝不清理用户在制内容），同时检查：非进行中 git 操作（merge/rebase/cherry-pick/revert/bisect）、无未合并索引、非分离 `HEAD`、目标目录/已注册 worktree 与分支 `sw/<节点短id>` 均未被占用；全部通过后创建 `.superworker/worktrees/<节点短id>` 与分支 `sw/<节点短id>`，并写入 `.superworker/meta/FORK-<节点短id>.json`。

记下 fork 时主树所在分支（`git symbolic-ref --short HEAD`）作为**出口分支**及基线 `HEAD` SHA 写入 `run.md` 的「已核事实」（若第 0 步因脏主树只做了 `fetch`，一并记下相对上游的落后情况）。

> **`sw settle` 硬闸门**：`.superworker/meta/FORK-<节点短id>.json` 是 `sw settle` 的检查依据。在收尾第 4 步彻底移除 worktree 目录与分支 `sw/<节点短id>` 之前，`sw settle` 会拒绝关节点，防止未合回清理的节点被误标完成。

### 2. Worktree 内干活与路径约定

- Execute（及启用时的 Review / Fix / Doc-sync）的代码与文档路径一律指向 worktree 绝对路径（`light` 节点同样在 worktree 内操作与核验）。
- **`run.md` 与报告集位置**：一律写在**主树**的 `.superworker/nodes/<uuid>/`（worktree 里没有 `.superworker/`）。
- **`temp/`（探针与原始输出）**：也写**主树**的 `.superworker/nodes/<uuid>/temp/`。
- `sw` 命令在 worktree 内直接执行即可，工具自动识别主树并写入记录。
- 节点内部的多个并行 subagent 共用同一个 worktree，收尾只合回一次。
- 多线在主树执行 git 写操作遇到 `index.lock` 时，等几秒重试，2~3 次仍失败交用户；**严禁手工删除锁文件**。

### 3. 合回与清理（收尾第 3~4 步）

前提：`run.md`（以及启用时的 Doc-sync）已落盘。**以下命令全部在主树根目录执行**，严禁在共享主树做 3-way 冲突处理：

1. **在 worktree 内提交并合入主树最新进展**：
   ```pwsh
   git -C .superworker/worktrees/<节点短id> add -A
   git -C .superworker/worktrees/<节点短id> commit -m "feat: <这个节点做了什么>"
   git -C .superworker/worktrees/<节点短id> merge <出口分支>
   ```
   有冲突在 worktree 内解决：代码工程套件开着就重跑快档，否则按 `spec.md` 的完成判定重新核验。
2. **主树只读预检 + 快进 squash 合回与路径限定提交**：
   - 确认主树无进行中 git 操作与未合并索引（`git ls-files -u` 为空），仍在 `<出口分支>`，且 **`git merge-base --is-ancestor HEAD sw/<节点短id>`** 成功（exit 0）。若出口分支已被他线推进，**零字节碰主树**，回到第 1 步在 worktree 内重新 `merge <出口分支>` 并重验。
   - 生成二进制 NUL 分隔的交付路径清单（`--output` 绕开 PowerShell 编码破坏，`--no-renames` 自动展开重命名新旧路径）：
     ```pwsh
     New-Item -ItemType Directory -Force -Path .superworker/nodes/<uuid>/temp | Out-Null
     git diff --no-renames --name-only -z --output=.superworker/nodes/<uuid>/temp/land-paths.nul HEAD..sw/<节点短id>
     ```
     清单为 0 字节（无净差异）时跳过合回与提交。
   - 快进合回并严格按清单提交（**严禁裸 `git commit`**）：
     ```pwsh
     git merge --squash --ff-only --no-overwrite-ignore sw/<节点短id> && git --literal-pathspecs commit --only --pathspec-from-file=.superworker/nodes/<uuid>/temp/land-paths.nul --pathspec-file-nul -m "feat: <同上>"
     ```
     - `--ff-only` 防止期间他线推进 `HEAD` 时误入 3-way merge；`--no-overwrite-ignore` 保护主树脏文件、未跟踪文件与 ignored 资产不被覆盖；`--literal-pathspecs` + `commit --only` 防止方括号通配符误匹配及混入他线已暂存文件。
     - 若被非快进拒回，回第 1 步在 worktree 内重合并；若因目标路径冲突或 ignored 资产被拒，**严禁 stash/reset/checkout 覆盖本地文件**，直接报冲突路径交用户；若 `merge --squash` 已成功而仅 `commit --only` 失败，检查现场后只重跑 `git --literal-pathspecs commit --only ...`，不要重跑整条 `&&` 链。
     - 核对出口分支当前提交 `git -c core.quotepath=false diff-tree --no-commit-id --no-renames --name-only -r HEAD` 与本次交付路径一致。
3. **主树核验**：
   - 在主树核验本节点交付物 / 目标模块（代码工程套件开着时按项目约定核验；勿把共享脏主树中无关模块的未提交改动判为本节点故障）。报数前确认本节点涉及路径未被他线新提交覆盖。
4. **核验通过后清理，赶在第 5 步自查之前**：`sw settle` 以 `.superworker/meta/FORK-<节点短id>.json` 为检查依据，worktree 或分支 `sw/<节点短id>` 还在时拒绝收尾：
   ```pwsh
   git worktree remove .superworker/worktrees/<节点短id>
   git branch -D sw/<节点短id>
   ```
