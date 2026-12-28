# v18 测试报告

## 端到端验证
使用仓库内真实报价工作簿完成：
1. `POST /api/templates/analyze` 上传原始 XLSX，HTTP 200。
2. `POST /api/templates/{id}/compile` 编译工作表 Manifest，HTTP 200。
3. `POST /api/templates/{id}/detect` 上传候选 XLSX，HTTP 200。
4. 后台批量引擎完成检测，任务状态 `completed`。
5. `GET /api/jobs/{id}/report` 成功取得统一报告。
6. 报告文档数量与工作表任务数一致。

候选文件使用与原始文件完全相同的基准样本，仍产生 `review_required` 人工复核项。这说明引擎当前某些结构/保护项即使未变化也可能触发复核，后续需定位并降低误报；不能把该结果解释为原始文件被篡改。

## 自动化测试
- v18 新增 2 项测试通过：Excel 从分析、编译、候选上传到报告的端到端流程；未编译时拒绝检测。
- v16 编译器原有 4 项回归通过。
- v17 API 回归 4 项通过。
- 所有 Python 文件语法编译通过。

## 未验证
- 前端 npm install / npm run build 未运行。
- 浏览器真实交互未做自动化。
- Word 尚未接入相同闭环。
- 复杂工作簿跨表公式、外部链接、图表、宏、数据透视表尚未完整覆盖。
