# 码头箱吊具别名检索业务模块和回归

- 领域为 AI/ML - 搜索与推荐。
- 港区配件调度员由集装箱吊具型号台账生成经箱型与载荷校验的吊具替用单。
- 状态路径为 词典版 → 型号召回批次 → 检验证书 → 替换单。

## 功能模块

| 模块 | 工作内容 | 入口 | 核心文件 | 测试 |
| --- | --- | --- | --- | --- |
| M1 吊具变更簿 | 吊具变更簿 | `/api/fittings/lookup` | `src/quay_fittings/equipment_editions/contracts.py` `src/quay_fittings/equipment_editions/index_storage.py` `src/quay_fittings/equipment_editions/service.py` | `tests/test_equipment_editions.py` |
| M2 箱型词典 | 箱型词典 | `/api/fittings/lookup` | `src/quay_fittings/fitter_vocabulary/contracts.py` `src/quay_fittings/fitter_vocabulary/formulation.py` `src/quay_fittings/fitter_vocabulary/service.py` | `tests/test_fitter_vocabulary.py` |
| M3 配件混合召回 | 配件混合召回 | `/api/fittings/lookup` | `src/quay_fittings/spare_postings/contracts.py` `src/quay_fittings/spare_postings/matching.py` `src/quay_fittings/spare_postings/service.py` | `tests/test_spare_postings.py` |
| M4 箱型与承载校验 | 箱型与承载校验 | `/api/fittings/lookup` | `src/quay_fittings/iso_clearance/contracts.py` `src/quay_fittings/iso_clearance/conditions.py` `src/quay_fittings/iso_clearance/service.py` | `tests/test_iso_clearance.py` |
| M5 检周期限 | 检周期限 | `/api/fittings/lookup` | `src/quay_fittings/inspection_clock/contracts.py` `src/quay_fittings/inspection_clock/observations.py` `src/quay_fittings/inspection_clock/service.py` | `tests/test_inspection_clock.py` |
| M6 可换优先级 | 可换优先级 | `/api/fittings/lookup` | `src/quay_fittings/service_priority/contracts.py` `src/quay_fittings/service_priority/selection.py` `src/quay_fittings/service_priority/service.py` | `tests/test_service_priority.py` |
| M7 吊具替用回执 | 吊具替用回执 | `/api/fittings/lookup` | `src/quay_fittings/swap_docket/contracts.py` `src/quay_fittings/swap_docket/receipt.py` `src/quay_fittings/swap_docket/service.py` | `tests/test_swap_docket.py` |
| M8 回执验领 | 回执验领 | `/api/fittings/redeem` | `src/quay_fittings/receipt_redemption/contracts.py` `src/quay_fittings/receipt_redemption/service.py` | `tests/test_receipt_redemption.py` |

## 边界条件与证据

| 类型 | 触发 | 影响 | 处理 | 处理位置 | 测试 |
| --- | --- | --- | --- | --- | --- |
| TRAP-54 | 发布版本与倒排错配 | 变更后历史版误用新倒排 | 按历史版本读取索引并验证回滚 | `src/quay_fittings/equipment_editions/index_storage.py` | `tests/test_equipment_editions.py::TestReleaseLedger::test_release_restores_previous_postings` |
| TRAP-45 | Unicode 展开偏移 | 用归一化字符位置切原文 | 保留原始字符区间 | `src/quay_fittings/fitter_vocabulary/formulation.py` | `tests/test_fitter_vocabulary.py::TestQueryIntake::test_offsets_point_back_to_original_input` |
| TRAP-53 | 批次内输入顺序变化 | 同一个检索被同批其他记录影响 | 按独立查询评分并确定性打破并列 | `src/quay_fittings/spare_postings/matching.py` | `tests/test_spare_postings.py::TestRetrieval::test_permuting_visible_records_keeps_same_order` |
| TRAP-44 | 异常行污染候选 | 无效时钟越过资格筛选 | 逐条掩码和记录原因 | `src/quay_fittings/iso_clearance/conditions.py` | `tests/test_iso_clearance.py::TestEligibility::test_malformed_dates_are_masked_independently` |
| TRAP-42 | 观察数据发生在请求以后 | 未来记录抬高线上值 | 观测和接收时间同时对齐 | `src/quay_fittings/inspection_clock/observations.py` | `tests/test_inspection_clock.py::TestOperationalSignals::test_invalid_source_clock_is_excluded` |
| TRAP-32 | 无效排序数值 | NaN 破坏顺序和 JSON | 在排序前拦截非有限值 | `src/quay_fittings/service_priority/selection.py` | `tests/test_service_priority.py::TestLiveSelection::test_irrelevant_numeric_outlier_does_not_propagate` |
| TRAP-19 | 异常发布中的业务前置条件 | 按正常流程继续下发项目 | 输出领域兜底或对应经核验的备用估算 | `src/quay_fittings/swap_docket/receipt.py` | `tests/test_swap_docket.py::TestIssuedResult::test_malformed_input_yields_an_auditable_fallback` |
| TRAP-55 | 验领身份缺失或被越权 | 经办台借检索令牌领取他人工位吊具 | 从服务端令牌判定验领角色，拒绝先行于读单 | `src/quay_fittings/receipt_redemption/contracts.py` | `tests/test_receipt_redemption.py::TestReceiptRedemption::test_handling_desk_without_verification_role_is_refused` |
| TRAP-56 | 回滚抹掉永久撤销 | 目录回滚后已撤销吊具再次被验领 | 撤销表不参与谱系，验领按当前版本另查撤销表 | `src/quay_fittings/equipment_editions/index_storage.py` | `tests/test_receipt_redemption.py::TestReceiptRedemption::test_permanent_revocation_wins_over_catalog_rollback` |
| TRAP-57 | 验领中断后重复提交 | 同一回执被发放两次 | 按 `request_id` 幂等重放，按行记录一次性生效 | `src/quay_fittings/receipt_redemption/service.py` | `tests/test_receipt_redemption.py::TestReceiptRedemption::test_retry_after_interruption_has_effect_once` |
| TRAP-58 | 词库切换使原单叫法失效 | 已签发回执因改名无法验领 | 回执按稳定标识与存续凭据保存，不经现行词典解析 | `src/quay_fittings/receipt_redemption/service.py` | `tests/test_receipt_redemption.py::TestReceiptRedemption::test_dictionary_change_does_not_invalidate_the_original_slip` |
| TRAP-59 | 同号吊具补签凭据的适用范围 | 全改签耽搁班组，认旧凭据发错件 | 仅箱型变化的行改签，其余沿用原凭据 | `src/quay_fittings/receipt_redemption/service.py` | `tests/test_receipt_redemption.py::TestReceiptRedemption::test_box_type_change_requires_a_resign_for_only_that_line` |
