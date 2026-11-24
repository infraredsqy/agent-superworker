# subagent-prompts — 副本（正本位于 `skills/zh/sw-conduct/subagent-prompts/`）

> 本目录存放 `skills/zh/sw-conduct/subagent-prompts/` 角色卡的**镜像副本**：`execute.md`、`fix.md` 与 `review.md`（配套反模式见 `../subagent-anti-patterns/`），与正本保持同步。

**保留副本的原因**：插件按目录独立安装与卸载（安装后链接至 `~/.agents/skills/`）。单独安装 `issue` 插件时，本机可能不存在 `sw-conduct` 目录，而 `sw-issue-repair` 每批 Fix / Review 都需要读取 `fix.md` 与 `review.md`（其中 `fix.md` 引用 `execute.md` 的停手报告格式）。

**维护规则**：修改时**只改正本**（`skills/zh/sw-conduct/subagent-prompts/`），再将更新后的文件同步到本目录，避免两处出现分叉。
