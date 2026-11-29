# 手动开局与选线

> 何时读本文件：用户手动输入 `/sw-conduct`（无节点参数）、`/sw-conduct status` 或直接描述需求开跑，且**不是** `[pipeline]` 管线派发时。

先执行 `sw cycle list` 查看现有线，再按输入分流：

| 输入与当前状态 | 执行动作 |
|---|---|
| `/sw-conduct status` | 执行 `sw cycle list` + `sw cycle current`，只读汇报，不推进 |
| `/sw-conduct`，恰好 1 条 `running` 线 | 执行 `sw advance --json` 继续推进 |
| `/sw-conduct`，多条 `running` 线且未写默认线指针 | 裸 `sw advance` 回 `ask_user` 并列出候选；把候选报给用户，按用户点名执行 `sw advance --cycle <cycle_id> --json`（`cycle start` 写下的指针会让裸调用直接落到那条线，无需点名） |
| `/sw-conduct`，仅有 `waiting` / `paused` / `archived` / `idle` 线 | 列出候选由用户点名（不要替用户选），确认后直接执行 `sw advance --cycle <id> --json`（线停在闸前：检查点交付先 `sw dag approve <node_id>`，搁置节点先 `sw dag revive <node_id>`，计数到顶先 `sw config unset stop_after_nodes --cycle <cycle_id>`，暂停线先 `sw cycle resume <cycle_id>`；归档线把未完成的活 `sw cycle add` 染回去即可继续） |
| `/sw-conduct`，尚无任何 cycle | 走下方「开机」 |
| 用户直接说要做的事，尚无 cycle | 走下方「开机」，`--title` 填用户原话 |

## 开机（无 cycle 时）

前提：图里必须已有就绪节点；空图直接刹车，提示用户先去 `/sw-route` 建图。

```pwsh
sw cycle start <slug> --title "<用户原话>" --nodes <id1,id2,…>
sw advance --json
```

- 多条线可随时并行创建，无互斥锁；多条线握着节点且未写指针时，裸 `sw advance` 会提示点名 `--cycle <id>`。
- `--nodes` **必填**：它是这条线的第一份子图，此后只有子图里的节点会被排到；其中就绪的按排名钉住（`--kind` 缺省 `code`，`--parallel` 不写就读整条链）。一个就绪节点都钉不了的开线当场拒绝，线不立。`--title` 只填用户原话，仅用作 cycle 名称，不进入任何 prompt。

## `sw advance` 之后的收手规则

`sw advance` 会按图排名钉住可用槽位（最多 `parallel` 个）、落地 prompt 与本轮 run 文档，并调用 spawner（`dsh` / `zcode`，可用 `--spawner <dsh|zcode|path>` 临时指定或由线层 `spawner` 策略决定）开出会话：
- **spawner 派发成功**：新会话已在宿主中打开，本会话到此结束，**不要等待**。
- **派发失败（`spawn_error`）**：spawner 落下降级标记且会话未打开；把 prompt 路径与调用行（`/sw-conduct <node_id> [pipeline]`）交给用户后收手。

收手前告知用户本轮会推进到哪里；全自动模式可说明：「已进入全自动，会持续推进到图里没有就绪节点，或达到本线的 `stop_after_nodes` 上限。」

> 推进边界由节点 `mode`（如 `checkpoint`）、`when_shelved` 与 `stop_after_nodes` 实时推算：到达停点时 `sw advance` 返回 `stop_pipeline` 且不钉新节点，放行对应停点后再 `sw advance --cycle <cycle>` 即可继续（原理见 [`conduct-state.md`](conduct-state.md)）。
