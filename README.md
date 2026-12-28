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
├── smart_word_compare.py    # 招标文件 ↔ 我方投标文件一键智能比对引擎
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
1. 在首页「一键智能检测」分别上传招标文件（DOCX，含“响应/投标文件格式”章节）和我方已填写的投标文件（DOCX）。
2. 点击「开始一键智能检测」，系统会自动定位格式章节、拆分章节、匹配我方章节并逐段/逐表比对，无需配置锚点或正则。
3. 通过顶部导航在「智能检测 / 章节对照 / 风险清单 / 高级规则」之间切换；检测完成后自动进入「章节对照」。
4. 在「章节对照」中查看检测结论与「格式章节同步对照」：逐行对齐展示招标格式章节与我方对应内容，长文本换行时另一侧自动留出等高空白，保证对应文字始终处于同一高度；段落中的图片/签章会按原顺序并排展示（较多时可横向滚动）。模板外章节等其余差异在「风险清单」菜单中汇报。
5. 在「风险清单」查看风险条目与左右对照的章节差异；可点击风险项跳转到对应章节，或打开完整 HTML 报告。
6. 严重风险与人工复核项均需人工确认后再提交投标文件。

### 高级：手动规则配置（Excel / Word 原生 Manifest）
兜底的手动方式保留在顶部导航「高级规则」菜单中。

### Excel
1. 上传原始 XLSX 模板并分析。
2. 检查工作表、单元格和公式分析结果。
3. 明确勾选允许填写的单元格；未授权区域按保护策略处理。
4. 编译规则，并核对生成的 Manifest。
5. 上传我方已填写的候选 XLSX。
6. 等待后台任务完成，查看 JSON / HTML 风险报告。

### Word
1. 上传原始 DOCX 并分析。
2. 设置需要检测的章节起止锚点。
3. 配置段落中允许替换的占位符及正则。
4. 对每张相关表格分别配置业务主键列、保护列、允许填写列。
5. 编译规则，人工核对授权范围。
6. 上传候选 DOCX 并检测。
7. 查看任务报告；视觉差异、图片和复杂对象变化需要人工复核。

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
