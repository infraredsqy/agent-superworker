---
name: sw-cli
description: 告知当前会话本机已安装 superworker（sw）命令行工具，可按需直接通过 shell 调用。
disable-model-invocation: true
---

# sw-cli

当前环境已在 `PATH` 上安装 `sw`（agent-superworker CLI），用于读写项目根目录 `.superworker/` 下的待办依赖图（DAG）、执行线（cycle）、配置与指令清单。

- **仅作能力告知，不启动重流程**：直接响应用户当前请求，不要自动进入需求拆解、建图或节点执行仪式。
- **现查用法**：在 shell 运行 `sw --help` 查看全部动词、命令组与已安装插件词，运行 `sw <词> --help` 查具体参数；不要凭记忆猜命令，也不要直接手改 `.superworker/` 下的 JSON 文件。
- **Windows 转义注意**：参数含双引号或 `|` 时 `sw.cmd` 会剥离它们，改用 `python -X utf8 <checkout>/tools/bin/sw.py ...`（checkout 路径见 `sw version`）。
- **何时升级**：需要正式对齐需求并建图时提示用户用 `/sw-route`；需要跑单节点执行闭环时用 `/sw-conduct`。
