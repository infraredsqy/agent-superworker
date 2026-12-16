# 垃圾测试模式

> 供 scan subagent 使用，与 [`./compression-criteria.md`](./compression-criteria.md) 一同读取；指挥者不读本文件。

本清单将低价值测试分为两类：**A 类（硬垃圾）**在任何工程中都应直接清除；**B 类（灰区）**受项目或团队上下文影响，由 `test_audit_delete` 旋钮决定去留。

## A 类：硬垃圾（无条件删除，不设覆盖门槛）

A 类测试只锁住语言保证、字面常量或内部实现胶水，一旦业务合法演进只会带来纯维护噪音。**命中 A 类即具备删除资格，禁止以「别处未测过该常量/默认值」为由保留。**

| # | 模式 | 描述 | 典型示例 |
|---|---|---|---|
| A1 | `constant-or-enum-bound` | 断言常量、配置上限或枚举成员等于某个硬编码字面量 | `expect(MAX_RETRY).toBe(3)`、`REQUIRE(static_cast<int>(Enum::A) == 0)` |
| A2 | `hardcoded-count` | 断言集合、导出列表或方法表的固定长度，而非核心契约 | `expect(methods.length).toBe(10)`、`REQUIRE(result.size() == 36)` |
| A3 | `trivial-init` | 仅验证语言或框架保证的默认初始值 | `expect(obj.count).toBe(0)`、`assert(field is None)` |
| A4 | `field-roundtrip` | 赋值或构造传参后立即回读同一字段，中间无任何计算或转换 | `obj.name = "foo"; expect(obj.name).toBe("foo")` |
| A5 | `container-op` | 测试标准库容器的基本增删查改行为 | `arr.push(x); expect(arr.length).toBe(1)`、`map.erase(k); REQUIRE(map.empty())` |
| A6 | `pure-mock-wiring` | 仅断言内部私有依赖被 mock 调用了几次或传参顺序，未验证任何可观测输出或状态变化 | `expect(spy).toHaveBeenCalledTimes(2)` 且无任何业务结果断言 |
| A7 | `trivial-error` | 仅对明显非法/空入参断言固定错误码，未覆盖业务状态恢复或边界契约 | `REQUIRE(func(bad) == -1)` |
| A8 | `artifact-or-dir-hash-lock` | 对目录树、文档快照或构建产物整体做无语义哈希/整包逐字节锁死（非持久化格式的 roundtrip） | 把 `.superworker/` 目录树的哈希写死在测试里，合法改文档或重新构建即红 |
| A9 | `external-checkout-coupling` | 硬编码依赖相邻仓库路径或兄弟仓易变构建产物的同步校验 | 直接比对兄弟仓 `dist/` 的文件字节或 sha256——兄弟仓重新构建一步即碎（应删，或改为自身 manifest 自洽校验） |

## B 类：灰区（受 `test_audit_delete` 旋钮控制）

B 类测试通常确实触及了部分行为，但信噪比极低、极易随正常重构碎裂，或存在严重重复。

| # | 模式 | 描述 | 典型示例 |
|---|---|---|---|
| B1 | `brittle-ui-snapshot` | 与业务不变量无关的 UI 布局、像素边界、样式类名或大段文案快照断言 | 断言 DOM 节点像素坐标、元素是否溢出固定宽度、整段提示词逐字快照 |
| B2 | `combinatorial-bloat` | 同一逻辑支路铺开大量高度雷同的参数组合，边际防错收益趋近于零 | 同一校验函数换 30 组近似正常字符串跑 30 遍独立慢用例 |
| B3 | `redundant-coverage` | 与同文件或上游集成测试完全重复验证同一业务路径，且无额外边界覆盖 | 已有端到端用例完整覆盖的常规成功路径，又额外起一遍独立环境重复测 |

**B 类裁定与覆盖核查**：

- **仅对 `B2` / `B3`（重复业务用例）执行覆盖核查**：删除前须实际检索相邻用例或集成测试，确认核心路径仍有覆盖；若确为唯一覆盖则降级保留。
- **`B1`（脆弱 UI/布局/快照）不需要业务覆盖核查**，完全按 `test_audit_delete` 处理：
  - `test_audit_delete = strict`：判定为可删除（`entire` 或 `partial`）。
  - `test_audit_delete = conservative`：质量栏标记为 `gray`，**不删除**，交由报告列为「疑似低收益测试」，并允许其进入提速优化或慢档迁移。

## 判定粒度

- 整个 `TEST_CASE` / `it(...)` 均命中可删模式 → `judgment: "entire"`（整段删除）。
- 混合用例（部分断言命中可删模式、其余断言验证真实不变量）→ `judgment: "partial"`（仅删垃圾断言行，保留有效断言）。
- 文件内所有用例均被清空 → 同步从构建配置或测试清单中移除该文件。

## 安全例外（禁止误删）

以下情形验证真实业务不变量，**不属于**垃圾测试，严禁误删：

- 验证字段被业务规则显式初始化为非默认状态，或跨层配置默认值契约
- 验证边界条件行为（如空集合查询不崩溃、负数索引被 clamp、并发竞争保护）
- 验证真实序列化/持久化 roundtrip（落盘或编码后再反序列化核对字段语义一致）
- 验证状态机合法/非法转换及副作用不变量
- 透传真实 I/O（磁盘、网络、数据库等）的计数探针，用于守住缓存命中或防止 N+1 重复读写回归（不属于 A6 `pure-mock-wiring`）

## 返回字段（`quality` 对象）

与 [`./compression-criteria.md`](./compression-criteria.md) 合并为同一份 JSON 返回，每条 finding 的 `quality` 格式如下：

```json
"quality": {
  "class": "A",
  "type": "constant-or-enum-bound",
  "line_start": 15,
  "line_end": 22,
  "judgment": "entire"
}
```

- `class`：`A`（硬垃圾）/ `B`（灰区）/ `none`（有真实业务价值）
- `judgment`：`entire` / `partial` / `gray`（保守模式下保留的灰区项）/ `none`
