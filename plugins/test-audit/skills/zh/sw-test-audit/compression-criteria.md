# 提速优化与压缩判据

> 供 scan subagent 使用，与 [`./garbage-patterns.md`](./garbage-patterns.md) 一同读取。本判据只看一件事：**如何把默认单轮验证的实测墙钟耗时压回线内**。

## 拖慢默认单轮验证的判定

满足以下任一条即视为拖慢单轮验证：

1. **位于默认验证路径且系统开销高**：每条用例重复拉起子进程、反复建库/启停本地服务、等待真实墙钟 `sleep`、加载重模型、监听端口或发起真实网络请求。
2. **串行放大耗时**：测试彼此独立却未开启 runner 并发，或每条 `it`/`TEST_CASE` 在 `beforeEach` 中重复执行昂贵初始化。
3. **命中项目自身的慢档标准**，或实测单条/单文件耗时占默认单轮验证总耗时比例显著过高。

## 第一优先：提速优化（Optimize）

在考虑拆档或移档之前，**必须优先扫描并实施以下零覆盖损失的提速手段**：

1. **开启或调优测试并行度**：检查测试框架配置（Vitest / Jest / pytest-xdist / CTest `-j` 等），在用例相互隔离的前提下启用文件级或进程级并行，消除无谓的串行排队。
2. **提升夹具作用域（Fixture Hoisting）**：将只读或可安全重置的重量级初始化（如建表、加载只读配置、启动共享 mock/本地服务）从 `beforeEach` 提升至 `beforeAll` / suite 级 fixture。
3. **消除盲等 `sleep`**：将固定时长的 `setTimeout` / `sleep` 替换为事件监听、条件轮询（短间隔 backoff + 超时上限）或注入可控伪时钟。
4. **合并冗余子进程调用**：多条校验同一 CLI 输出或同一构建产物的用例，共享一次执行结果而不是各自冷启动进程。
5. **消除重量级比对与重复整页渲染开销**：用摘要比较或浅层相等替代对大块缓冲区、长字符串、整份文档的 `deepEqual` 级比对（深度比对的失败路径要构造完整 diff，内存易暴涨甚至 OOM）；不在多个单测中反复渲染整页或重复加载整包构建产物。

> 若「删除（A/B 类）+ 提速优化」已使默认单轮验证实测耗时低于 `test_seconds_limit`，**不要新建快慢分档**；已有分档的项目，仅将命中其自身慢档判据的重用例归位。

## 最后手段：拆分与移档（受 `test_audit_split` 约束）

仅当 `test_audit_split = on`，且满足以下任一条件时，才允许执行拆分或移档：

- 删除与提速优化后，默认单轮验证耗时**依然超线**；或
- 项目**已存在明确的快慢分档约定**，且默认快档中混入了命中其自身慢档判据的重型测试（真实子进程、整包产物加载、重量级渲染）。

- **拆分原则（优于整条移档）**：单条重用例常混杂「毫秒级纯逻辑/纯结构断言」与「依赖真实环境/长时等待的断言」。提取完全自洽、不依赖慢档副作用的纯逻辑断言留在默认快档，重部分留在慢档。
- **移档方式**：按项目既有机制（如 `slow` 标签、独立慢档入口或环境开关）将确需真实环境/长时等待的用例移出默认单轮验证，并同步慢档执行命令与收集清单。若项目尚无分档，仅在删除与优化后仍超线且 `test_audit_split = on` 时新建一套轻量的快慢入口，并分别实测。
- **`test_audit_split = off` 时**：严禁新建或修改快慢分档，`compression.action` 不得返回 `move` 或 `split`；仅可输出 `optimize` 或 `none`。

## 禁止事项

- **禁止以删除真业务覆盖换时间**：有真实业务价值且未命中垃圾模式的测试，绝不能为压时间而删除。
- **禁止跳过优化直接移档**：能通过并行、提升夹具或去掉固定 `sleep` 压下去的测试，不得直接甩进慢档掩盖问题。
- **禁止将慢断言搬入快档**：只有毫秒级、自洽的断言可进入快档。

## 合并返回格式

与 `garbage-patterns.md` 合并为同一份 JSON，每条 finding 同时包含 `quality` 与 `compression` 两栏：

```json
{
  "file": "tests/test_example.ts",
  "findings": [
    {
      "test_name": "validates port parsing and starts local server",
      "quality": { "class": "none", "type": "none", "line_start": 15, "line_end": 42, "judgment": "none" },
      "compression": {
        "slows_round_trip": true,
        "reason": "beforeEach 每次冷启动真实子进程并固定 sleep 800ms",
        "optimizations": ["将只读服务启动从 beforeEach 提升到 beforeAll", "将固定 sleep 替换为端口就绪轮询"],
        "splittable": [
          { "what": "端口解析纯逻辑断言", "lines": "18-25" }
        ],
        "action": "optimize"
      }
    }
  ]
}
```

- `compression.action`：`optimize`（优先提速）/ `split`（`split=on` 时拆分快断言）/ `move`（`split=on` 且拆不动时整条移档）/ `none`
- **最终动作由指挥者按三层优先级与策略旋钮裁定**：scan 只报告命中事实与可优化手段，不直接下达「建议删除」。
