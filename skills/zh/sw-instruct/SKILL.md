---
name: sw-instruct
description: 向项目指令清单追加一条约束，供后续管线会话遵循（仅限管线会话内使用）。
disable-model-invocation: true
---

# sw-instruct

> 适用对象：用户，仅限 `sw-route` / `sw-conduct` 会话内（后续管线会话在开局运行 `sw instruction list` 读取并遵循）。
> 职责：将用户的一句话**原话**记入项目指令清单。
> 是否派发 subagent：否。

若在非管线会话中调用，直接提示调用位置不对，不写入清单。

所有管线命令均经 shell 运行 `sw`（`sw --help` 或 `sw instruction --help` 查看用法）。

将调用行中的约束**原话照抄**写入清单，`--scope` 决定该条指令的可见范围（缺省 `global`——写的时候照样点名，让落盘的那行调用自己说明白这是个决定）：

```pwsh
# global：从任何认领得到的位置都可见——会话读清单时用 --node 报上自己手上的节点——持续生效
sw instruction add --text "<用户原话>" --scope global

# cycle：正在做这条线节点的会话看得见（各自读清单时报上节点）；线的手一空，就没人读得到了
sw instruction add --text "<用户原话>" --scope cycle --cycle <id>
```

- **仅两级作用域**：`global` 与 `cycle`。只针对单个节点的约束不入清单，写入该节点的 `spec.md`。
- **几条线并排**：`--cycle <id>` 要点名，绑不上工具会拒收。
- **开工读一次**：干活的那一趟开工时读一次清单；你中途记的，已经在跑的那一趟看不见，下一趟起生效。
- **停机条件不入清单**：类似「跑够 3 个节点就停」的运行边界是线自己的旋钮，用 `sw config set stop_after_nodes 3 --cycle <cycle>` 写入（`sw config unset stop_after_nodes --cycle <cycle>` 撤掉计数）。它只是给这条线附加一个停点，节点自身的 `mode` 仍优先（`checkpoint` 照常停）；清单里的条目不参与停机，记在这儿也不会让它停。
- **回执**：写入完成后，向用户报出条目的 `id` 与 `scope`。
