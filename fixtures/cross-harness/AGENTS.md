# cross-harness — 跨平台共享契约夹具（只读、自包含，供外部宿主与 CLI 对齐）

> 本文件是路牌，上限 15 行：一行一条、一条一个意思——只说这一层有什么、什么时候看；契约细节见引擎的 `docs/cross-harness.md`。

- `schemas/` — `.superworker/` 记录、Sidecar 控制面与统一门牌的 JSON Schema 契约（仅用标准子集）
- `records/` — 与 `schemas/` 一一对应的合成校验样例
- `words.json` — 跨宿主共享的公共词表（程序名、动词与帮助词）
- `check.mjs` — 零依赖契约校验器（`node check.mjs` 校验全部样例与 schema）
