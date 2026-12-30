# 投标文件完整性检测工作台

本文件适用于整个仓库。默认使用简体中文沟通，代码和文档采用 UTF-8。开始工作前先读相关实现和 `README.md`，检查 `git status --short`，保留用户已有的修改。用户要求阅读、评估或审查时，仅做检查，不顺带修改代码或安装软件。

## 产品边界

- 当前处理 DOCX 和 XLSX。默认直接解析原始文档，检测流程无需 LibreOffice 或 PDF 转换。不要把尚在讨论的渲染方案当成现有依赖。
- 检测结果用于辅助人工复核。区分严重风险、人工复核和提示，避免把“未发现规则异常”描述为合规保证。
- 区分检测规则、展示逻辑和部署配置。修改一处时，检查相关调用方，避免无关重构。清理疑似旧代码前检查入口、动态导入、测试及部署脚本。

## 代码入口

| 位置 | 职责 |
| --- | --- |
| `smart_word_compare.py` | `analyze_volumes` 负责 Word 分册比对，`analyze_pair` 保留单文件入口 |
| `smart_excel_compare.py` | `analyze_excel_pair` 负责工作簿和单元格比对 |
| `backend/app/main.py` | FastAPI 上传校验、检测调用、报告与图片接口，按登录账号隔离任务 |
| `backend/app/auth.py` | 账号注册登录、PBKDF2 密码哈希和 Cookie 会话 |
| `frontend/src/App.vue`、`style.css` | Vue 3、TypeScript、Element Plus 上传、对照、风险清单 |
| `frontend/vite.config.ts`、`deploy/` | 开发代理、Nginx 反向代理和服务部署 |

## 修改检测逻辑时

- **Word** 使用一份模板和一份或多份同标包投标文件。请求中重复提交 `bid_file` 字段。先分别提取各册章节，再全局一对一匹配，最后判断缺失。保留章节来源与分册图片的独立标识。不要把未解析的文件静默当成已检测。
- **Word 表格** 区分固定文字、可填写位置和示例行。固定文字仅作为子串出现不能证明内容未改动。调整合并单元格或行对齐时，同时检查差异位置、列坐标和高亮。
- **Excel** 使用一份模板和一份候选工作簿。保留公式类型和原文，区分数字、文本及布尔值。固定金额比较避免相对误差吞掉分币差异。日期等值须能写入 JSON。检查合并范围、行列可见性及格式变化。
- **报告** 修改规则或返回结构时，同步核对 `summary`、`sections`、`findings`、前端筛选与跳转、JSON 和 HTML 报告。新增规则提供中文名称，HTML 中转义来自文档和文件名的内容。
- **前端** 请求使用相对路径 `/api`，兼容本地开发和反向代理部署。保持紧凑、易读的办公界面，优先保障长文本、宽表格和多分册的可核对性。

## 数据处理

- `材料/` 中的真实文件只读。优先用合成样例，真实案例验收使用脱敏副本，确认项目与标包对应。受控改动放在临时目录中，分别记录原样结果和改动后的预期差异。
- 不提交真实标书、报价、签章、个人信息、上传文件、生成报告或浏览器缓存。日志和测试断言避免暴露原文。未经授权不向外部服务发送文档。
- 项目根目录 `temp/` 保存运行数据（默认按账号隔离保存任务目录 `temp/jobs/<账号ID>/<任务ID>/`，账号数据库 `temp/auth.sqlite3`，均已忽略提交；可用 `TENDER_STORAGE_DIR` 覆盖）。每个账号只保留最近 10 条已完成历史任务（运行中的任务除外），超出后自动清理最早记录。`temp/jobs/` 根目录下旧版本遗留任务目录不要自动删除。
- `/api/smart/*` 接口均需要登录会话（Cookie `tender_session`），所有任务读写、取消、删除、重检、报告与图片访问必须基于当前登录账号的 `user.id` 隔离，不得仅凭 `job_id` 全局访问。测试尽量使用独立临时目录并自行注册测试账号，不清理用户任务。部署到服务器时，准确说明文件在后端处理、按账号保存的位置以及登录账号机制。

## 开发与验证

以下命令从仓库根目录运行，使用 PowerShell 和现有 Python 虚拟环境。首次安装依赖及其他平台的启动方式见 `README.md`。

后端与前端分别在两个终端启动。

```powershell
.\.venv\Scripts\python.exe backend\run.py
```

```powershell
npm.cmd --prefix frontend run dev
```

按改动范围选择验证命令。

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_smart*.py"
npm.cmd --prefix frontend run build
git diff --check
```

- Excel 测试依赖本地 `材料/excel/original_template.xlsx` 和 `filled_candidate.xlsx`，两者未纳入版本控制。缺少样例时仍可单独运行 `tests/test_smart_word_tables.py` 和 `tests/test_smart_regressions.py`，说明未覆盖的测试。
- 修复误报或漏报时补充最小回归用例，同时验证正常填写和固定内容被修改两种情形。不要仅凭风险数量下降判断准确率提高。
- 界面改动除构建外，检查上传、切换文件、对照、风险定位及窄屏布局。说明使用真实接口还是模拟数据。
- 完成后简述改动、验证结果、未验证项和仍需人工判断的边界。仅在用户要求时提交、推送或部署。
