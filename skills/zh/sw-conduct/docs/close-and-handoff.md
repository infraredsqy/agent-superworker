# 收尾关节点、交接单与 `sw advance` 动作

> 何时读本文件：`[pipeline]` 派发会话进入收尾第 6 步时。手动触发（无 `[pipeline]`）无需读本文件。

## 一、关节点三步（收尾第 6 步）

`<cycle>` 从 `sw cycle current` 的 `Node:` 行按节点 id 识别；`<node>` 为调用行上的节点 id。

```pwsh
sw handoff --form <cycle>
sw handoff <cycle> <node> completed -s "<一行总结>" -o @<json文件路径>
sw settle <node> --json
```

- **Windows `sw.cmd` 参数说明**：Windows 下的 `sw.cmd` 包装器会在交给 Python 前剥离内联命令行参数里的双引号与 `|`。因此 `-o` 应传 **`@<json文件路径>`**（把按 `--form` 填好的 JSON 写到临时文件如 `.superworker/nodes/<uuid>/temp/outputs.json`）或通过 stdin 传 **`-o -`**；若参数含 shell 特殊标点也可直接调 `python -X utf8 <checkout>/tools/bin/sw.py`。
- `sw handoff --form` 只印形状，不动状态；`sw handoff ... -o` 只写交接单，不关节点；`sw settle` 读取交接单判决，检查 `fork` 模式下的 worktree/分支是否已按 `FORK-<短id>.json` 清理干净，随后更新图状态为 `completed` / `shelved` 并运行收尾插件接缝（可能插入维护节点），但不钉新节点、不开会话。
- 想只读预演收尾去向，可跑 `sw plan --after <node> --json`。
- **异常结单**：需求做不到或 spec 自相矛盾时将 `completed` 换为 `failed`；主动中止换为 `stopped`，并在 `-s` 写清原因。`sw settle` 会自动将节点标为 `shelved`（出局等人），无需手动标。

### 交接单（`-o` JSON）与读数规则

- **字段形状以 `sw handoff --form <cycle>` 实时输出为准**。常见键为 `deliverable`、`acceptance`、`touched`，配了读数的线多出 `reading`。路径使用正斜杠。
- 工具原样存储、不校验缺键，完整度由你自查。`acceptance` 写 1~3 条，说明「少了这个节点项目会缺什么」。
- **`reading` 填报**：仅在 `--form` 印出该槽时填报（例如套件耗时填第 4 步全量实测秒数）。**未测到的读数键必须整键删除——绝不填 0**（缺键代表未知，填 0 会误判债务已清）。由外部来源自动计算的读数不会出现在 `--form` 中，无需填报（插件与读数来源见 `sw doctor`）。

## 二、推进与 `sw advance` 动作（收尾第 9 步）

完成第 7 步提交与第 8 步 push 后，**由本会话自己执行** `sw advance --cycle <cycle> --json`（宿主也会在会话结束时自动运行它；需要临时指定宿主时可附 `--spawner <dsh|zcode|path>`）。按返回结果处理：

| `action` / 情形 | 处理方式 |
|---|---|
| `dispatch`（spawner 已开出下一会话） | **交票即止**：交接单已落盘、节点已 `settle`，下一棒会话已由 `sw advance` 调用 spawner 拉起，本会话直接结束，不再等待、不再重复派发。仅当下一棒未开出时，才由人补跑 `sw advance --cycle <cycle>` |
| 插入了维护节点 | `sw settle` 返回新插入的维护节点及 spec 路径（挂在下一待跑节点之前，不占当前持有，且**可能不止一个**）。照常提交推送后跑 `sw advance --cycle <cycle> --json`，它们会按正常排名被挑出派发。每个维护节点 spec 自带 `method:` 行，接手会话按该技能执行并严守 spec 范围 |
| `stop_pipeline` | 原样向用户转述 `reason`（若有 `attention` 一并念出）并停手。停点由节点与履历实时推算，不写状态位：检查点停手用 `sw dag approve <node>`、搁置停手用 `sw dag revive <node>`，然后 `sw advance --cycle <cycle>` 即可继续 |
| `wait` | 按返回的 `note` / `close_with` 执行（收格命令即 `sw settle <node>`），**绝不轮询** |
| `spawn_error`（或落下降级标记） | spawner 派发失败，会话未打开；照实汇报并将 prompt 路径与 `/sw-conduct <node_id> [pipeline]` 调用行交给用户 |

- `attention` 出现 `node_shelved` 表示节点未交付已出局（下游暂停），重做需先 `sw dag revive <node_id>`。
- `sw handoff` 输出无需读取；`sw settle` 只读插入的维护节点与 `note`；`sw plan` / `sw advance` 只读 `action`、`note`、`close_with`、`reason`、`attention`。除此以外不跑多余命令、不手写状态文件。
- spawner 选路、降级标记与演练（`DSH_CONDUCT_SPAWN_DRY_RUN=1`）细节见 [`conduct-dsh-dispatch.md`](conduct-dsh-dispatch.md)。

## 三、`checkpoint` 节点停手与续跑

`checkpoint` 节点在 `sw settle` 与 push 后，`sw advance` 会按未批检查点判据返回 `stop_pipeline` 且不钉新节点。向用户汇报本轮交付与记录路径，等待确认。用户回复「继续」后按顺序执行：

```pwsh
sw dag approve <node>
sw advance --cycle <cycle> --json
```

本会话至此结束（即使中途换了新会话，记录已在盘上，命令不变）。
