# sw-test-audit 反模式

开始前对照自查。规则正文见 [`./SKILL.md`](./SKILL.md)、[`./garbage-patterns.md`](./garbage-patterns.md) 与 [`./compression-criteria.md`](./compression-criteria.md)，本页仅保留症状与纠正信号。

## `test-audit-conductor-reads-code` · 指挥者直接读测试源码

**症状**：指挥者直接用 Read 翻看测试源文件。
**纠正信号**：subagent 汇报的内容，指挥者事先已经读过源码。

## `test-audit-only-shuffles-lanes` · 只做快慢搬家，不动垃圾也不做提速

**症状**：扫描到 A 类硬垃圾或明显的串行/`beforeEach` 冷启动/固定 `sleep`，却不删不优化，只把用例挪进慢档交差。
**纠正信号**：报告里全是 `move`，没有 `optimize` 或 A 类删除，且默认验证之外的慢问题原封不动。

## `test-audit-keeps-garbage-for-coverage` · 拿「唯一覆盖」当借口保留硬垃圾

**症状**：对 `constant-or-enum-bound`、`trivial-init`、`field-roundtrip` 等 A 类硬垃圾以「别处没测过该常量/默认值」为由拒绝删除。
**纠正信号**：A 类命中项被覆盖门槛拦下而保留。

## `test-audit-splits-when-disabled` · 违反 `test_audit_split = off` 或无需分档时强行分档

**症状**：生效配置为 `test_audit_split = off`，或删减与优化后耗时已低于阈值，却仍新建慢档目录/标签。
**纠正信号**：在不允许或已达标的情况下引入了快慢分档配置。

## `test-audit-trades-coverage-for-time` · 用删除真业务测试换取耗时压缩

**症状**：为了压低实测耗时，直接删掉验证真实业务不变量的慢测试（未命中 A 类，且在 `conservative` 下删 B 类）。
**纠正信号**：待删条目 `quality.class` 为 `none`，或在 `conservative` 模式下删除了 B 类条目。

## `test-audit-ships-without-verifying` · 改动后不实测耗时即收尾

**症状**：改完测试代码后不构建、不回归剩余测试，或估算耗时而非实测。
**纠正信号**：收尾报告缺少构建结果或默认单轮验证的实测墙钟秒数。

## `test-audit-deletes-a-whole-mixed-case` · 混合用例整段删除

**症状**：一个用例里只有部分断言命中垃圾模式，却把整个用例删掉。
**纠正信号**：按整段删除了用例，但其中仍包含验证真实业务不变量的断言。

## `test-audit-empties-a-file-without-the-build` · 清空文件后未同步构建系统

**症状**：删光内容的测试文件留在原处，构建系统或测试收集器仍在引用它。
**纠正信号**：测试文件已空，但构建或收集清单中仍列着它。

## `test-audit-moves-one-lane-only` · 只改快档、不同步慢档

**症状**：在 `split = on` 下将测试移出快档，但未同步慢档命令、标记或收集清单，或未回归验证慢档。
**纠正信号**：被移出的用例在快慢两档中均消失，或报告里缺少移档后的回归读数。

## `test-audit-scanner-decides` · scan 返回越权裁定

**症状**：scan subagent 在返回结果里直接写「建议删除」「可以删掉」，却缺少判据命中事实。
**纠正信号**：结构化返回中混入最终裁定，而非客观事实与优化建议。

## `test-audit-asks-the-human` · 将裁定推回用户

**症状**：报告里写「请勾选要删哪些」「等你确认后再动手」，或中途停线询问。
**纠正信号**：本应自主执行到底的审计报告出现待用户确认的问句。
