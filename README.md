# Tender Integrity Workbench（投标文件完整性检测工作台 · 本地运行包）

本项目用于对招标文件模板与投标候选文件进行完整性差异检测。当前包含 Word（DOCX）和 Excel（XLSX）检测能力、授权规则编译、候选文件检测、任务状态与报告接口。

> 当前定位：内部测试 / 试运行工具。检测结果只覆盖已配置规则和已实现的文档对象；不能替代人工审查，也不能保证投标合规或自动判断是否废标。

## 1. 环境要求

- Windows 10/11、macOS 或 Linux
- Python 3.10 或更高版本（建议 Python 3.11/3.12）
- Node.js 18 或更高版本（建议 Node.js 20 LTS）
- npm
- Word 页面视觉对比：建议安装 LibreOffice，并确保 `soffice` 或 `libreoffice` 命令可用
- 首次安装 Python / npm 依赖需要网络

## 2. 项目目录

```text
tender-integrity-workbench/
├── backend/                 # FastAPI 服务
│   ├── app/                 # API、任务和分析逻辑
│   ├── storage/              # 本地运行数据（自动写入）
│   ├── requirements.txt
│   └── run.py
├── frontend/                # Vue 3 + Vite 页面
│   ├── src/
│   └── package.json
├── 材料/
│   ├── excel/               # Excel 检测引擎、Manifest 和测试样例
│   ├── word/                # Word 检测引擎、渲染比较和测试样例
│   └── 格式投标文件参考/     # 真实招标/投标参考材料
├── tests/                   # 测试脚本（fixtures/ 为 Manifest 校验夹具）
├── docs/history/            # 历史版本测试报告与试点记录
├── start_backend.*          # 后端启动脚本
├── start_frontend.*         # 前端启动脚本
├── batch_runner.py          # 投标包批量检测与报告聚合
├── unified_engine.py        # Word / Excel 统一检测入口
├── smart_word_compare.py    # Word 招标文件 ↔ 我方投标文件一键智能比对引擎
├── smart_excel_compare.py   # Excel 招标模板 ↔ 我方工作簿一键智能比对引擎
├── compiler_v16.py          # Excel 多工作表规则编译器
└── README.md
```

## 3. Windows 本地启动（推荐）

### 第一次启动

1. 解压整个 ZIP 文件到一个固定目录，例如 `D:\tender-integrity-workbench`。
2. 安装 Python 3.11+、Node.js 20 LTS。
3. 双击 `start_backend.bat`，等待 Python 依赖安装完成，后端启动在 `http://127.0.0.1:8000`。
4. 再双击 `start_frontend.bat`，等待 npm 依赖安装完成。
5. 浏览器打开 `http://localhost:5173`。

### 后续启动

后端窗口：
```powershell
.\.venv\Scripts\Activate.ps1
python backend\run.py
```

前端窗口：
```powershell
cd frontend
npm run dev
```

如果 PowerShell 阻止激活脚本，可直接使用：
```powershell
.\.venv\Scripts\python.exe backend\run.py
```

## 4. macOS / Linux 启动

在项目根目录分别打开两个终端。

后端：
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt
python backend/run.py
```

前端：
```bash
cd frontend
npm install
npm run dev
```

浏览器打开 `http://localhost:5173`。

## 5. 页面使用顺序

### 一键智能检测（推荐）
1. 在首页「智能检测」上传一份模板。Word 可一次选择或拖入同一项目、同一标包的多份 DOCX，也可用「添加分册」追加文件。Excel 选择一份 XLSX 报价模板和一份填写后的 XLSX。每份文件上限 300 MB。
2. 点击「开始检测」即可自动比对，无需配置锚点、正则或 Manifest。
   - **Word（DOCX）**：自动定位“投标/响应文件格式”章节、拆分章节、匹配我方章节，并逐段/逐表比对固定文字、填写值、表格与图片；表格按行对齐、按逻辑单元格（含合并单元格）逐格检查，仅对固定内容被改动/清空及缺失固定行的单元格标红，空白模板格填写、占位符填写和长文本填写标为填写。
   - **Excel（XLSX）**：自动逐个工作表比对单元格内容、公式、合并单元格、页面设置、行列尺寸、样式和图片/签章；模板空白格或占位符中的填写自动识别为填写，固定内容、公式或受保护格式改动标为严重风险；填写引起的格式/行高变化及新增图片/签章标为人工复核。
3. 通过顶部导航在「智能检测 / 章节对照（Excel 为工作表对照）/ 风险清单」之间切换；检测完成后自动进入对照页。
4. 对照页整页展开：Word 逐行对齐展示模板与我方对应内容，长文本自动等高对齐，表格按行对齐并以单元格网格展示两侧内容（左侧空白格保留虚线占位，右侧填写内容自动撑高同行高度）；Excel 以表格行对齐展示两侧工作表，每个单元格标注状态（绿色为填写、红色为固定内容/格式异常、黄色为需人工复核），段落/单元格中的图片按原顺序并排展示。
5. 在「风险清单」查看检测结论汇总、自动分析结果、风险条目与两侧对照明细；可点击风险项定位到对应章节/工作表，或打开完整 HTML 报告。模板外章节/工作表仅在「风险清单」中汇报。
6. 严重风险与人工复核项均需人工确认后再提交投标文件。

### 分册与检测规则

- Word 接口 `POST /api/smart/word-detect` 使用一个 `tender_file` 和一个或多个同名的 `bid_file` 表单字段。每份分册须有可识别的标题和不同的文件名。系统分别拆分，再对全部章节做一对一匹配，最后判断缺失。未匹配的投标章节列入模板外章节。分册识别失败会提示具体文件名。
- 多分册报告可在章节标题下查看来源。提交前请确认分册属于同一标包，并核对重名章节是否匹配正确。系统不自动验证标包归属。
- Word 表格对首格标为“示例”的行不强制保留。固定文字不能任意增删，明确的占位符、下划线或末尾冒号允许填写。姓名等短标签后增加冒号和值会提示人工复核。可见单元格数量相同时按顺序比对，合并范围及表格结构变化单独提示。
- Excel 对固定数值按读取到的十进制值比较，区分布尔值和数值。固定公式检查公式类型与原文，不计算公式结果。等价的公式改写也会被提示。隐藏行列、移除显式尺寸或格式会触发检查。默认行高变化按实际有内容的模板行汇总复核。

> 旧版 `/api/templates/...` 手动规则编译接口仍保留，可通过 `http://127.0.0.1:8000/docs` 调用；前端已统一为一键智能检测。

## 6. API / 服务地址

- 前端：`http://localhost:5173`
- 后端 API：`http://127.0.0.1:8000`
- OpenAPI 文档：`http://127.0.0.1:8000/docs`

## 7. 测试

在项目根目录执行：
```bash
python tests/test_visual_and_objects.py
python tests/test_api_word_multi_authorization.py
python tests/test_api_word_tables.py
python tests/test_api_word_flow.py
python tests/test_excel_engine_accuracy.py
python tests/test_smart_excel_compare.py
python tests/test_smart_word_tables.py
python tests/test_smart_regressions.py
python tests/test_compiler_multi_sheet.py
python tests/test_api_excel_compile.py
python tests/test_api_excel_e2e.py
python tests/test_workbench.py
python tests/test_batch_runner.py
```

真实报价表试点脚本（需要自行提供原始 / 候选文件）：
```bash
python tests/real_quote_pilot.py --original "/path/报价表-格式.xlsx" --candidate "/path/报价表-最终.xlsx" --output real_quote_pilot_report.json
```

真实招标文件验收请使用脱敏副本，并保留原件只读备份。

## 8. 数据与隐私

- 上传文件和检测任务会写入 `backend/storage/`。
- 该目录仅用于本机运行，不建议同步到公共网盘或提交到代码仓库。
- 项目不应直接覆盖原始招标文件或原始候选文件；正式使用前请先用副本验证。
- 如果处理商业秘密，请在公司授权的电脑和存储位置运行，并按公司数据安全要求管理备份与访问权限。

## 9. 已知限制

- 前端生产构建尚未在本交付环境完成验证；本地安装依赖后可执行 `cd frontend && npm run build`。
- Word 页面渲染依赖 LibreOffice，与 Microsoft Word / WPS 的分页、字体、域更新可能不同。
- Word 文本框、脚注、尾注、修订、SmartArt、OLE 等复杂 OOXML 对象仍需专项验收。
- Excel 宏、ActiveX、复杂数据透视表、外部链接和部分嵌入对象仍需专项验收。
- 不应仅凭系统“无严重风险”结果自动提交投标文件；正式提交前必须人工复核。
