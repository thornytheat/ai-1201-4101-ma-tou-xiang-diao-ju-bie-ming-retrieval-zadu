# 码头箱吊具别名检索接口与数据

RRF 合并文字和配件标签召回，配件按证书、载荷和停机预计时间排列。

## 请求与回复

`POST /api/fittings/lookup` 传入 `query`、整数 Unix 秒 `at`、可选 `request_id`、`limit`、`revision`、`previous` 和 `options`。`quay` 选择查询区，示例用 `east`。`options.lift_envelope` 可加边界条件。`spreader_series_filter` 只能选择发布配置登记的来源。完整可运行请求在 `sample_data/request.json`。

输出结果包含判定时刻、发布版、当前生效版、状态、候选脱落原因与结果凭据。每个 `terminal_yard` 都指向明确的行版本。业务测量字段可随记录携带 `design_load_tonnes`、`transverse_clearance_mm`、`safety_margin_pct`、`downtime_minutes`。额外计算值 `lift_reserve_tonnes` 的单位是 `tonnes`，并注明规则版本和参与计算的观察批次。

搜索尽量使用发布版与请求时刻确定的输入。相同请求标识携带不同内容或跨当前版本重放时返回 409。分页游标随目录版本失效。问答引用以 Unicode 字符位置切取原文。

## 发布与查询状态

持久化采用SQLite WAL 增量链和逐记录倒排变更。`base` 控制预期版本，`operation_id` 使写入可重试。`upsert` 写入完整行，`remove` 从目录中撤下，`ban` 是不可由回滚恢复的撤销。`settings` 是合并进版本配置的完整顶层字段集合。普通有效窗口统一使用左闭右开区间。`POST /api/rollbacks` 需要 `base`、`to` 与 `operation_id`，回滚生成新版本。

`GET /healthz` 返回就绪状态和版本。`GET /routes` 返回已启用接口。读取请求须用 `application/json`，变更通过环境变量配置的操作员凭据授权。成功为 200，校验错误包含 `error` 与 `message`，过期游标和状态冲突为 409。

## 回执验领

`POST /api/fittings/redeem` 让仓管凭检索阶段签发的 `receipt` 验领。请求传 `receipt`、整数 Unix 秒 `at` 与可重试的 `request_id`；`terminal_yard` 可只验单上这一件吊具，省略则核整张单。验领人是服务端令牌判定的角色，默认 `storekeeper`，可由发布配置 `receipt_verifier_roles` 覆盖；经办台令牌没有该角色，即使能检索也被拒绝（403）。

回执在签发时按稳定标识记录每行及当时的装配凭据，验领不经过现行词库，词库改版不改变已签发的单。`request_id` 使中断后的重试只生效一次；同一行再次领取返回 409。`ban` 永久撤销优先于回滚，即使目录回滚到撤销前，该行仍判 `revoked`。每行返回 `collected`、`resign-required`、`held`、`revoked` 或 `not-in-catalog`。只有箱型等装配凭据变化才判 `resign-required`（顶层 `resign_scope` 列出需改签的行），其余行按原凭据放行；无变化时凭据标记为 `original`，仅工况改动时标记为 `re-signed`。
