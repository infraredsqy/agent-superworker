# 落线、校验与起跑

> 何时读本文件：第五步收尾时，用户要求**立刻起跑**（未说「先别跑」）。若只建图/改图不起跑，跳过本文件。

落线与起跑分两步：**落线只写记录、不开会话；起跑才开出 `/sw-conduct` 会话**。所有涉及恢复旧线或开新线的决策，必须在第三步经用户确认，这里只负责执行。

## 1. 落线

- **复用已有线**：先把新活染进它的子图（`sw cycle add <line> <node…>`；`sw hold <node> --cycle <line>` 则染色与认领一次完成），记下线名，第 4 步用 `sw advance --cycle <line>` 推进（若该线停在闸前——检查点交付、搁置节点、暂停位或派生归档——先清闸：`sw dag approve <node>` / `sw dag revive <node>` / `sw cycle resume <line>`；往归档线上染未完成的活，本身就是解除归档）。
- **开新线（常规，一条命令：建线、染色、钉住就绪的）**：
  ```pwsh
  sw cycle start <slug> --title "<用户原话>" --nodes <id1,id2,…>
  ```
  `--nodes` 里就绪的节点成为开线的格子，按排名钉住、至多到线的宽度（`--parallel` 不写就读整条链）。这条命令同时写下默认线指针，此后不带 `--cycle` 的调用都落到这条线。
- **开新线（两步式，暂不钉节点）**：
  ```pwsh
  sw cycle create <slug> --title "<用户原话>" --kind <code|art|doc|none>
  sw cycle add <slug> <node…>
  ```
  再由第 4 步的 `sw hold` 钉住点名的节点。

`--nodes` 在 `cycle start` 上必填：它是这条线的第一份子图，此后只有子图里的节点会被排到（`--kind` 缺省 `code`；`none` 是纯执行——按类型订阅的插件在这种线上一概不被问）。一个就绪节点都钉不了的开线当场拒绝，线不立；已交付的节点在任何门上都拒收。`sw cycle current` 的 `Node:` 行与 `sw cycle start` 输出的 `STARTED:` 仅表示线已握住的节点，会话要到第 4 步才会真正打开。

## 2. 提交

按主文件第五步提交「现在就做」的产出。记录留在本机（或提交进 `.superworker/.git` 那份仓库），不进项目仓库；起跑不依赖它入库。

## 3. 校验就绪状态

运行：
```pwsh
sw plan --cycle <line> --json
```
（默认线就是你要的那条时可省略 `--cycle`——`cycle start` 写下了指针。）

- 输出必须指向一个可派发的节点。
- 若图里没有就绪节点，先回去补图；若被闸门、暂停位或归档拦下，照实向用户说明 `reason`（暂停用 `sw cycle resume <line>` 解除；已归档的线要 `sw cycle add` 染回未完成的活才再跑）——**绝不递出一条跑不动的指令**。
- 若用户点名了具体节点，额外用 `sw dag info <node_id>` 核对：必须为 `todo` 且所有依赖均为 `completed` 才能起跑；否则向用户说明当前阻塞状态，等就绪后再跑。

## 4. 起跑

- **未点名具体节点（默认）**：
  ```pwsh
  sw advance --cycle <line> --json
  ```
  钉住当前线的可用槽位、落地各自 prompt（`/sw-conduct <node_id> [pipeline]`）并交给 spawner 开出会话（只有一条线时可省略 `--cycle`；需要临时指定宿主时可附 `--spawner <dsh|zcode|path>`）。
- **用户点名了某一节点**（「开启这个节点」「直接开它」）：
  ```pwsh
  sw hold <node_id> --cycle <line>
  sw dispatch <line> --json
  ```
  跳过排名直接钉住并派发该节点。
- **线手里已握着其他节点**（`sw cycle current` 的 `Node:` 已有节点）：**不要再 `sw hold` 第二个**（`sw dispatch` 会把手里所有节点一起派出去）。先把现状摆给用户，由用户决定先跑哪一个。
- **遇到 `spawn_error`**：说明 spawner 派发失败并落下降级标记，会话未打开、节点仍处于待跑状态。转第 5 步交钥匙，并在报告中如实说明。

## 5. 交钥匙（仅当第 4 步未能开出会话时使用）

在报告末尾给出一条可直接回车运行的指令：
- 指向具体节点：`/sw-conduct <node_id> [pipeline]`
- 由正在跑的线自动按序挑选：`/sw-conduct`

**`[pipeline]` 不可省略**——省略后该会话只跑完当前单个节点即停，不会接续收尾、提交推送与下一节点。若闸还立着或图上无就绪节点，不要给运行指令：报出你落的这条线与仍立着的闸，把现状说清。
