# 与 dsh-superworker 对齐：调查报告

调查对象：本仓 `C:\Users\inf_NAS\agent-superworker`（Python，HEAD `57a6c63`，2026-11-09）
上游 `C:\Users\inf_NAS\dsh-superworker`（TypeScript，HEAD `54e780f`，2026-11-22）

结论先说：**需要同步的不止 description，但也不多**。真正会改变 agent 行为的有 5 项，其余是文档/skill 文本。

---

## 一、两边的真实关系（先摆清楚，它决定了"该抄什么"）

这两份是同一样东西在 11-09 之后被重写了一遍，因此读起来像两条各自演进的分支：

- 本仓停在 `.pf/` → `.superworker/` 改名命令收尾的那一刻（`9b8be73 feat: rename the command to sw`）。它的 `docs/vocabulary.md`、`tools/command/`、`plugins/*/impl.py` 这套形状，上游已经没有了。
- 上游把工具面按"词表"重新做成声明式的（`src/words/table.ts`），把 Python 换成了 TS（`packages/superworker-core/`），把 conduct 的会话开启从脚本改成宿主进程内（`src/host/relay.ts`），把 skill 改成挂在 plugin 下、每个 skill 自带 `shared/superworker/` 副本。
- 所以：**上游 U/I/Y 层的改动不该照搬**（那是 DSH 宿主专属的：Web 面板、`answer` 旋钮、auto-relay、`~/.dsh/skills` 安装清单）。要抄的是**记录形状、词面、和 agent 读的文本**这三层。

判据是时间：本仓最后一条是 11-09，上游在 11-10 到 11-22 之间动过 `superworker-core` 的提交共 22 条，其中与本仓功能重叠的只有下面列出的这些。

---

## 二、主体：description 字段的退役

### 上游是怎么做的

一个提交，`005b5af feat: retire the node record's free-text description field`（2026-11-22 10:29）。核心是**把"节点的一句话说明"从记录里整个拿掉**，理由是它和两个东西重复：`title`（自描述的名字）和 `spec.md`（真正的要求文本）。

上游一共动了 6 处代码 + 2 处 doc + 4 处 skill：

| 位置 | 改法 |
|---|---|
| `types.ts` `NodeRecord` | 删 `description: string` |
| `dag.ts` `add` / `addMany` / `update` / `info` | 删写入、删 patch 分支、删 info 输出格 |
| `dag.ts` `search` | **只搜 title**；同时删掉"标题命中排前、描述命中给 ±20 字摘录"的整套分层逻辑 |
| `ledger.ts` 接口 | `DagAddInput` / `DagAddManyRow` / `DagUpdateInput` / `DagInfo` / `DagSearchHit` 全部去掉该字段 |
| `words/table.ts` | 删 `dag add` 的 `description` 位置参数和 `--desc`；删 `dag update` 的 `--desc`；三条 summary 改写 |
| `words/verbs.ts` | 删 `add` 的描述入参、删 `update` 的 `patch.description`、"No changes" 句子里去掉 `--desc` |
| `plugins/insertion.ts` | **插入的 spec 文本不再经 description 格中转**，只落 `spec.md` |
| `ledgermerge/ideas.ts` | `TEXT_FIELDS` 去掉 `description`（合并时不再有"后写赢"的字段） |
| `docs/api.md` / `docs/merge.md` | 同步 |
| 技能 ×4（en/zh 的 sw-route + toolcraft） | 批次行字段清单去掉 `description`；`--desc` 例子删除 |

**一个容易漏的连带**：`src/model/pool.ts` 里 `readWeights()` 原来从 `title + description` 里正则抠 `P3/P2/P1/P0 = 1/2/4/8`，改完后只读 `title`。这是 Web 层的池子权重表，但我们这边**根本没有这段逻辑**——我们 `plugins/issue/impl.py` 的 `pool_weight` 是直接调 issue 工具取数字（见下），所以这一条对我们**不需要同步**。

### 我们这边需要改什么

`tools/dag/dag-manage.py` 一处文件，6 个点，全部实测确认：

| # | 位置 | 现状 | 改成 |
|---|---|---|---|
| 1 | `:1183-1186` 解析器 | `add` 有 `description`（`nargs='*'`）位置参数 + `--desc` | 两个都删 |
| 2 | `:530-533` `cmd_add` | 从位置参数或 `--desc` 取描述 | 删 |
| 3 | `:540` `cmd_add` 落盘 | `'description': desc or ''` | 删这一格 |
| 4 | `:649-651` `cmd_update` | `if args.desc is not None: node['description'] = ...` | 删 |
| 5 | `:680` "No changes" 句子 | 含 `--desc` | 去掉 |
| 6 | `:952` `cmd_info` 输出 | `'description': node.get('description','')` 夹在 `mode` 与 `depends_on` 之间 | 删，键序随之与上游一致 |
| 7 | `:1050-1118` `cmd_search` | 搜 title **+ description**，分两层，带 ±20 字摘录 | 只搜 title（见第四节，先定要不要保留旧记录兼容） |
| 8 | `:1211` / `:1214` / `:1295` 解析器 help | `Update title and/or description` / `--desc` / `Search nodes by title/description` | 改写为上游的句子 |
| 9 | `tools/conduct/ledger_merge/ideas.py:9` 与 `:87` | `title/description/mode/tags` 后写赢 | 去掉 `description` |
| 10 | `tools/conduct/tests/harness_fast.py:306` / `:327` | `add` 的 `_SPEC` 有 `description` 位置参数，`_VARIADIC` 有它 | 一并改，否则 `TestContract` 会红 |

**实测到的、比上游更该修的一件事**：`add` 的 `title` 是单值位置参数，后面 `description` 又是 `nargs='*'`，于是

```
sw dag add my multi word title
→ title = "my"，其余进了 description
```

我实测过：`dag list` 出来的是 `"title": "my"`。真正的问题在标题这一格能收几个词：上游的 `title` 是**恰好一个词**，多余的就报 `unrecognized arguments`（`argparse.ts:436`），于是"多词标题要不要报错"这件事由解析器自己回答；我们这边第二个词往下掉进 description，标题就被截断了。**删掉 description 位置参数后，这个坑自动消失**（多余词会变成 `unrecognized arguments`），所以两件事一起做正好。

另外实测发现的两点，属于顺手就能修好、但上游确实不同的：

- `dag update` 无改动时打印错误却 **exit 0**（`sys.exit(0)`），上游是 exit 2。
- `dag status` **成功时什么都不打印**，上游打 `STATUS: <id> → <status>`。agent 靠这行确认落盘。

这两条不在 description 里，但都在这一个文件、都是"改一次顺手"，建议同时做。

### 记录里的老数据怎么办

上游的做法是**完全不迁移**：读侧全是 `node.description ?? ''` 从 `??` 改掉，旧记录里多出来的 `description` 键被当成未知字段忽略。我们若照做，老 `ideas.json` 里那批 description 就变成**死数据**（还在盘上，没人读，`--from-file` 也不再允许写）。

建议**不要照做**，理由是我们没有上游那个 Web 面板可以靠，那些 description 是当初用 `dag add <标题> <说明>` 一句句敲进去的，直接丢会让老图失去唯一的说明。两个选项：

- **A（推荐）**：删字段，但写一条一次性迁移：把非空 `description` 挪进该节点的 `spec.md`（若 `spec.md` 不存在或为空），然后从 `ideas.json` 摘掉。这正好符合上游"spec.md 是唯一落点"的新口径，数据也不丢。
- **B**：只删写侧，读侧保留兼容（`node.get('description')` 仍读），否则就是死数据。缺点是两份口径，与上游"一个字段一个家"的做法相反。

---

## 三、description 之外，必须同步的（按影响排序）

### 3.1 `dag add --from-file`：整批登记（**最大的一处缺口**）

上游有、我们完全没有。上游 `dag add` 是：

- `title` 位置参数**可选**，或者 `--from-file <rows.json>`（JSON 数组，一行一个节点）
- 行字段白名单：`ref` / `title` / `mode` / `weight` / `tags` / `depends_on`
- 本批内的边用 `ref` 互相指名；整批是**一次图写**，任何一行坏、悬空依赖、成环 → 整批拒绝，**一个字节都不落**
- 逐行回执：`Node created: <id>  (ref <ref>)`
- `--from-file` 与逐节点选项（`--mode/--tags`…）同时给会拒绝："`--from-file takes the rows' own fields; drop --mode, --tags`"

影响：sw-route 的建节点流程已经被上游改成"一次 `dag add --from-file` 落一批，然后按 id 各写 `intention.md` + `spec.md`"。**没有这个命令，那套流程在我们这儿跑不起来**——这也是为什么我们 `skills/en/sw-route/SKILL.md:299` 至今只写"工具会印出 spec 路径，你直接写它"，没有批量这一步。它是 3.1~3.4 里唯一一处"不改代码就没法同步文档"的。

> 注：`plugins/issue/tools` 的 `issue add --from-file` 是**有的**，少的是 dag 侧。

### 3.2 `dag search --verbose`：深搜 spec 正文

同样的提交链：`005b5af` 先把描述搜删掉，18 分钟后 `1033d97` 补了一个更好的替代——`--verbose` 读每个候选节点的 `spec.md` 正文来匹配。输出形状：

- 默认层：`{id,title,status,ready}`（只 memory 里比 title，节点目录下的文件一个都不打开）
- 深搜层：`{id,title,status,ready,match:'title'}` 或 `{...,match:'spec',snippet:'…'}`，snippet 是 ±40 字、空白压成一行、两头 `...`

**这是 description 退役后的对口替代品**：想"按内容找节点"的诉求从记录里的 description 挪到了 spec.md，而 `--verbose` 就是找它的方式。所以删 `cmd_search` 的描述分层时不该"只删"，而应**同时把深搜层建起来**，否则老图那份说明丢了、又没有新的按内容搜的办法，能力是净损失。

### 3.3 `intention.md` / `spec.md` 两份文件的分工

`0460a0c docs: split a node's requirements into intention and spec`（11-18）。这条**比 description 更伤**，因为它是整条链的判据变了：

- 每个节点写两份：`intention.md`（用户点头的那份，**只有用户能改**，agent 不动）+ `spec.md`（某一刻的展开，会过期，执行侧可以改）
- 复审要问**两个**问题："意图达到了吗" 和 "判据还覆盖盘上现状吗"，两者打架 → 判 critical
- 我们 `skills/en/sw-conduct/subagent-prompts/review.md` 现在只问一个

连带还有一条我们**说反了**的规矩：我们 `sw-route/SKILL.md` 写"函数名、文件路径、行号一律不写"，上游改成"函数名、调用顺序、实现步骤不写，**文件夹与文件名可以写**"（`0460a0c`）。

这条要不要现在就同步，是**产品决定**：它意味着我们图里已有的节点都少一份 `intention.md`。上游给了向后兼容口径（没有 `intention.md` 的节点，把 `spec.md` 整份当意图读），所以可以渐进。

### 3.4 常驻指令不再"各会话自己去读"，改由宿主注入

`4e0dec3` / `c8dbc71` / `50f4c3b`（11-10）四条提交把 `instruction` 从引擎搬到独立插件，并且**宿主随每轮上下文注入**。我们这边是相反的口径：

- `tools/conduct/pipeline/planner.py:42-44` 仍然 `live_instructions(project, target='boundary')` 然后读 `ins.get('stop_after_nodes')`
- 三个 subagent 角色卡的第一句仍然是"第一件事：跑 `sw instruction list --project <project root>`"

上游把这两处都删了：停手上限搬到**线自己的 `stop_after_nodes` 策略**上，角色卡里那句删除。这条**不能只改文档**——`planner.py` 的停手逻辑和文档是一体的，要改一起改。

### 3.5 线策略集合变了：`spawner` 出局，`stop_after_nodes` / `model` 进来

我们 `tools/conduct/state/cycles.py:75-95` 是 `when_shelved` / `parallel` / `spawner`；
上游 `cycles.ts:79-89` 是 `when_shelved` / `parallel` / `stop_after_nodes` / `model`。

`advance` / `dispatch` 的 `--spawner` 也随之变成 `--model`，`dispatch` 多了 `--dry-run`。这条量不小且动 dispatch 主路径，**建议单独评估**，不和其他项捆在一起。

---

## 四、其余（文档/skill 层，量小但会误导 agent）

| 项 | 上游现状 | 我们现状 |
|---|---|---|
| `sw-route` 反模式 | 15 条，新增 `route-reads-a-landed-line-as-a-started-node`、`route-hands-over-a-command-without-pipeline` | 13 条，缺这两条（其余 id 与上游逐字一致，不需要重排） |
| `talking.md` 通用卡 | 新增，讲"怎么把人话交给一个人"（一团乱麻→四行、`answer` 档位、收尾三段式）；每个 skill 自带副本 | **没有**，`answer` 旋钮也没有 |
| `toolcraft.md` | 新增"不相关的几行放**同一条消息**"、"一个动作对 N 条记录用词自己的批量形" | 无；且仍在教"add 的 title/description 要加引号" |
| `sw-conduct` 的 FORK 记录 | **删除**，改成"工具靠 `.git` 里的 `gitdir:` 认工作树，不靠记录" | 还在教 agent 手写 `.superworker/meta/FORK-*.json`，并让 `settle` 依赖它 |
| `docs/vocabulary.md` | 已退役，无对应文件 | 我们独有 |
| `docs/tool-modules.md` | 已退役 | 我们独有（讲 `tools/shared/loader.py`） |
| `conduct-state.md` / `conduct-dsh-dispatch.md` | 搬到 `sw-conduct/docs/`，且内容有 6 处与我们的说法**相反** | 在 `docs/`，还是旧的 spawner 脚本口径 |
| skill 打包规则 | 每个 skill **整份**拷进技能目录，自带 `shared/superworker/` 副本和 `subagent-prompts/` 副本 | 全仓共一份 `skills/<lang>/shared/superworker/`，靠 `install.ps1` 单链；插件的 skill 反而反向引用 `../shared/…` |
| `dag validate` | 多一个 `no_duplicate_edges` 检查 + isolated 节点读数 | 只有 `no_cycles` / `no_dangling` |
| 退出码 | 统一的 `EXIT.refused = 2`（"这行字收不了"） | 一律 1；`dag update` 无改动甚至是 0 |
| 插件来源目录 | 项目的 `plugins/`（`pluginsDirOf`） | 仓的 `plugins/`（`plugin_registry.py:160`），项目自己带不了插件 |

---

## 五、可以**不同步**的（明确划出去，免得白干）

这些是 U/I/Y 层或语言重写，照搬没有收益：

- Web 面板的一切：`src/client/*`、overview、pool gauge、locales、`answer` 旋钮的 UI 侧
- auto-relay / 宿主进程内开 session（`src/host/relay.ts`、`executor.ts`）：我们走 `dsh-spawn.ps1` / `zcode-spawn.ps1`，那是 ZCode 那侧的既有设计，照原样留着
- 词表的声明式重构（`words/table.ts` 那份 JSON 式表）：我们 argparse 直接写，行为对齐就够了，不必抄结构
- `--json` 在 `init` / `migrate` 上的补全、`LONG_RESULT_LIMIT` 截断提示：小，且和宿主耦合
- `test-audit` 的删减：上游**更松**，我们现在更严，不是落后，别反向同步

---

## 六、建议的动手顺序

分三档，前两档可以现在就做：

**第一档 · 纯删（一处文件 + 一份测试）**
1. `tools/dag/dag-manage.py` 的 9 个 description 点（第二节表格），连带 `harness_fast.py` 的 `_SPEC`/`_VARIADIC`
2. `ledger_merge/ideas.py` 的 `TEXT_FIELDS`
3. 技能文本 3 处（en/zh 的 `sw-route/SKILL.md` 两行、`toolcraft.md` 一行）
4. 老记录迁移（第二节 A 方案）
5. 顺手：`dag update` 无改动改 exit 2、`dag status` 补回执

**第二档 · 补能力（新建）**
6. `dag add --from-file` 批量登记（3.1）
7. `dag search --verbose` 深搜 spec（3.2）

**第三档 · 产品决定，单独评估**
8. `intention.md` / `spec.md` 分工（3.3）
9. 指令注入与 `stop_after_nodes`（3.4）—— 代码+文档一起
10. 线策略与 dispatch（3.5）
11. skill 打包改成"每个 skill 自带卡"（这个会动 `install.ps1` 和三个插件 skill 的引用路径）

我建议先只做第一档 + 第二档 6/7，那是一个自洽的闭环：**记录里没有描述了，所以按内容找节点改由 spec 深搜承担**——这正好是上游那两条提交（10:29 删、14:31 补）的次序。

---

## 七、落地情况

第一档与第二档 6/7 已经落进本仓：

- `tools/dag/dag-manage.py`：description 格子全部退场（写入 / patch / info 输出 / 搜索 / 解析器 / help），
  `done`；顺手把上游那两条也接上了——`add` 的 title 现在是 `nargs='?'` 的一个词（多词标题变成
  `unrecognized arguments`，不再被截断），`update` 无改动走 exit 2，`status` 落盘后有回执。
- `dag add --from-file`：整批一次写，`ref` 只活在批内、不落记录；坏行 / 悬空依赖 / 成环都在写之前拒掉。
- `dag search --verbose`：深搜 `spec.md` 正文，命中带 `match` 与 `snippet`（±40 字窗口）。
- `tools/conduct/pipeline/insertion.py`：插入的 spec 文本改由 `write_spec` 直接落 `spec.md`，
  `add --desc` 那条中转删除。
- `tools/conduct/ledger_merge/`、`tools/conduct/tests/harness_fast.py`：合并的"后写赢"字段与测试替身一并跟上。
- 技能文本：`skills/{en,zh}/sw-route/SKILL.md` 的改图清单与
  `skills/{en,zh}/shared/superworker/toolcraft.md` 的 `search` 口径。

测试：`dag` 71 项 / `shared` 26 项 / `conduct` 705 项 / `plugins/issue` 57 项，全绿。

第三档（`intention.md`、指令注入、线策略、skill 打包）仍未动——它们是产品决定，见对应小节。

---

## 附：本次调查的验证方式

- 上游侧：`git show 005b5af` / `1033d97` / `0460a0c` 全文，加上对 `src/`、`words/table.ts`、`skills/` 的逐一比对
- 本仓侧：`description` 的 133 处命中逐条过，跑通基线 `python -m unittest discover -s dag/tests -t .`（51 tests, 2.9s, OK）
- 实测复现了三件事：多词标题被截成 `title="my"`、`dag update` 无改动 `exit=0`、`dag status` 成功时零输出
