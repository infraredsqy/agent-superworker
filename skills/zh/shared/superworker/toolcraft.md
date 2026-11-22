# sw 工具使用技巧

> 本文件描述 DAG 管理工具的高效使用方法。与 `philosophy.md`（WHY）互补，本文件聚焦 HOW。

## 根原则

**先 `--help`，再动手。** 调 `sw dag` 之前，先看 `--help` 了解所有命令和选项，不凭感觉或记忆操作。下面只写帮助页教不了的几个习惯：`search` 按正则匹配节点标题，`search --verbose` 还会读每个候选的 `spec.md` 正文，所以「这个节点是干什么的」在那里可搜。

## 效率规则

### 合并同类查询

`search` 支持正则表达式，相关关键词用 `|` 一次查完：

```
# 坏：5 次调用
search 合并
search 集成
search 迁移
search 整合
search 主项目

# 好：1 次调用
search '合并|集成|迁移|整合|主项目'
```

同理，`info` / `open` / `context` 虽不能合并，但**一次调用获取足够信息**，避免多次往返。

### 优先定向查询，list 是最后手段

`list` 输出全量节点 JSON，DAG 大时信息冗余且消耗上下文。定向查询始终优先：

- 搜节点 → `search <regex>`
- 看详情 → `info <id>`
- 看拓扑 → `context <id>`

只有需要全图排序（如推荐下一步）时才用 `list`，且加 `--limit N` 控制条数。**不要用 `list | grep` 做定向搜索——那是 `search` 的事。**

### pattern 引号

所有 pattern 参数（`dag search` 的 regex、`dag add` 的 title）用双引号包起来，防止 shell 解析特殊字符。
