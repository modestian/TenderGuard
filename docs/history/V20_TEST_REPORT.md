# v20 Word 检测闭环测试报告

## 本轮新增
- `POST /api/templates/{template_id}/compile-word`：依据上传的 DOCX 原件哈希、唯一章节边界、段落占位符授权和表格规则编译 Word 原生 Manifest。
- `GET /api/templates/{template_id}/word-manifest`：下载 Word Manifest。
- `POST /api/templates/{template_id}/detect-word`：上传候选 DOCX 并提交后台检测。
- 后台复用 `word/manifest_docx_engine.py`，报告写入统一任务目录，可通过既有 `/api/jobs/{job_id}`、`/report`、`/report.html` 查询。
- Web 页面增加 Word 章节边界、段落相对索引、占位符原文、允许填写正则配置及候选文件上传入口。

## Word 自动化测试
`python test_v20_word_flow.py`：3 项通过。
1. 原始 DOCX 与自身比较：`no_configured_rule_violation`。
2. 仅替换授权占位符“（姓名）”为“张三”：不触发受保护段落篡改。
3. 将固定文字“本人”改为“代理人”：触发 `PROTECTED_CONTENT_CHANGED`，结果为 critical。

## 历史回归
- v19 Excel 准确性测试：5 项通过。
- v18 Excel 端到端测试：2 项通过。
- v17 API 回归：4 项通过。
- v16 编译器回归：4 项通过。
- 所有 Python 文件语法编译通过。

## 未验证与限制
- 未执行 `npm install` / `npm run build`，前端生产构建未验证。
- Word UI 当前仅提供单个段落、单个占位符的简化配置；多占位符可通过 API Manifest 配置，尚未提供完整可视化编辑器。
- Word 表格规则可通过 API 提交，但前端尚无表格列级授权编辑器。
- Word 引擎对页眉页脚、图片集合等有检测逻辑，但复杂文本框、脚注、尾注、批注、修订、SmartArt、OLE 对象和渲染级分页布局尚未完整覆盖。
- “委托人”类具体关键标签必须由人工配置固定原文；不能依赖系统自行推断招标法律语义。
- 当前检测报告是规则范围内的技术检查，不等于法律审查或投标合规保证。
