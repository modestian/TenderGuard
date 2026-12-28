# v14 测试报告

## 已验证
1. 后端 Python 文件语法编译通过。
2. FastAPI 健康检查正常。
3. 使用真实报价表 `original_template.xlsx` 调用模板分析 API，返回 HTTP 200。
4. 分析结果包含 Excel 工作表、非空单元格、公式、样式、合并区域等元数据。
5. 对人工选择的单元格生成授权草案，返回 HTTP 200。
6. 草案包含源文件 SHA-256、显式授权对象、默认保护策略及 `DRAFT_REQUIRES_HUMAN_REVIEW` 状态。
7. 前端增加模板分析、对象勾选、草案下载交互。
8. v12 批量检测和既有检测接口保留。

## 未验证
- 未执行 npm install / npm run build，前端生产构建尚未验证。
- Word 复杂文档、浮动文本框、修订记录、嵌套表格和 SmartArt 的完整解析未验证。
- 目前授权草案不是 Word/Excel 原生检测器可直接消费的 Manifest。
