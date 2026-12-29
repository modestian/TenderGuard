# Tender Integrity Workbench（投标文件完整性检测工作台 · 本地运行包）

本项目用于对招标文件模板与投标候选文件进行完整性差异检测。当前包含 Word（DOCX）和 Excel（XLSX）一键智能检测、章节/工作表对照、风险清单与报告接口。

> 当前定位：内部测试 / 试运行工具。检测结果只覆盖已实现的文档对象和规则；不能替代人工审查，也不能保证投标合规或自动判断是否废标。

## 1. 环境要求

- Windows 10/11、macOS 或 Linux
- Python 3.10 或更高版本（建议 Python 3.11/3.12）
- Node.js 18 或更高版本（建议 Node.js 20 LTS）
- npm
- 对比试运行（可选，普通检测无需安装）：安装 LibreOffice；若未加入 PATH，可设置环境变量 `LIBREOFFICE_PATH` 指向 `soffice.exe` 或安装目录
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
├── 材料/                    # 本地招标/投标参考材料（不纳入版本控制）
├── tests/                   # 智能检测测试脚本
├── docs/history/            # 历史版本测试报告与试点记录
├── start_backend.*          # 后端启动脚本
├── start_frontend.*         # 前端启动脚本
├── smart_word_compare.py    # Word 招标文件 ↔ 我方投标文件一键智能比对引擎
├── smart_excel_compare.py   # Excel 招标模板 ↔ 我方工作簿一键智能比对引擎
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

### LibreOffice 页面对照（试运行）

1. 在后端安装 LibreOffice 并按 `backend/requirements.txt` 更新依赖（含 PyMuPDF）。升级后重启后端并刷新前端。普通结构检测无需 LibreOffice。
2. 在「智能检测」上传 DOCX 模板和同标包各册，或两份 XLSX，勾选「LibreOffice 页面对照（试运行）」并开始检测。默认关闭。也可以从「页面对照」进入上传。旧版另存副本的任务需要重新检测。
3. 检测完成后默认进入「章节对照」或「工作表对照」。点击顶部「页面对照」可打开渲染结果。竖向页面默认左右排列，横向页面默认上下排列，可手动切换。两侧同步缩放和滚动。用下拉框选择对照组，核对两侧标题栏中的原始文件名及页码。「上一条 / 下一条」可跨页查找差异。点击右侧条目可定位到标注，点击标注可回到条目。橙色代表复核，蓝色代表提示，选中后变红。可缩放、隐藏标注、按级别筛选或打开完整页面报告。
4. 后端用独立配置调用 LibreOffice 生成 PDF（每份转换超时 180 秒），按全文件页面文字片段和稀疏页缩略图在所有分册间一对一匹配。先配相似页，等长时剩余同位置页会提示低匹配度。未配对页全部保留。匹配度不表示合规程度。章节对照、工作表对照及风险清单仍来自原件规则。结构识别失败时以界面提示为准，不能依据页面对照推断已完成结构检查。
5. 文字变化按渲染页的文字层和位置定位，另比较缩放后的彩色画面以提示图片、线条、样式和可能的遮挡。无 OCR 或签章真伪鉴别。封面、说明、页眉页脚、正常填写、字体替换、换行和跨页都会影响结果。分页拆分、相似表格、重复页可能错配，细小差异也可能漏检。Excel 仅对照打印范围内的渲染页，公式、隐藏内容请另查结构检测。页面复核及提示单独统计。

### 分册与检测规则

- Word 章节内先按顺序对齐段落、表格和纯图片，再检查固定内容及填写值。同行展示的文字仍可能被判为严重风险。详见 [章节内的段落对齐与风险判定](docs/word-section-alignment.md)。

- Word 也支持以编号投标、应答或响应文件封面起始的独立模板。没有格式总章时按同样式的连续起始标题识别，保留封面，并将 9.7 一类子标题留在所属章节中。自动编号请核对原页。
- Excel 八列及以上的宽表默认按行上下对照，可在工作表对照中切换。打印页有可对应的长边框时，按边框归并单元格内的多行文字。公式计算结果的显示变化请结合结构报告核对，打印页面无法单独判断公式是否改写。细线偏移和重复底纹会做容差处理，微小变化仍需人工复核。

- Word 接口 `POST /api/smart/word-detect` 使用一个 `tender_file` 和一个或多个同名的 `bid_file` 表单字段。每份分册须有可识别的标题和不同的文件名。系统分别拆分，再对全部章节做一对一匹配，最后判断缺失。未匹配的投标章节列入模板外章节。分册识别失败会提示具体文件名。
- 多分册报告可在章节标题下查看来源。提交前请确认分册属于同一标包，并核对重名章节是否匹配正确。系统不自动验证标包归属。
- Word 表格对首格标为“示例”的行不强制保留。固定文字不能任意增删，明确的占位符、下划线或末尾冒号允许填写。姓名等短标签后增加冒号和值会提示人工复核。可见单元格数量相同时按顺序比对，合并范围及表格结构变化单独提示。
- Excel 对固定数值按读取到的十进制值比较，区分布尔值和数值。固定公式检查公式类型与原文，不计算公式结果。等价的公式改写也会被提示。隐藏行列、移除显式尺寸或格式会触发检查。默认行高变化按实际有内容的模板行汇总复核。

## 6. API / 服务地址

- 前端：`http://localhost:5173`
- 后端 API：`http://127.0.0.1:8000`
- OpenAPI 文档：`http://127.0.0.1:8000/docs`
- 两个智能检测接口均接受表单字段 `trial=true`。响应 `result` 为结构检测，`result.trial` 给出渲染摘要或失败原因。成功时 `trial_result.kind=visual`，含页面统计 `summary`、配对页 `sections` 和带百分比标注框的 `findings`。Word 无法识别章节但成功渲染时，结构状态为 `unavailable`。
- 页面报告为 `/api/smart/report/{job_id}?trial=true` 和 `/api/smart/report/{job_id}/html?trial=true`，报告内图片通过 `/api/smart/page/{job_id}/{document}/{number}.png` 按需加载，需能访问后端。文件序号 0 为模板，1 起为投标分册，页码从 1 开始。
- LibreOffice 状态：`GET /api/tools/libreoffice/status`

## 7. 测试

在项目根目录执行：
```bash
python tests/test_smart_excel_compare.py
python tests/test_smart_word_tables.py
python tests/test_smart_regressions.py
python tests/test_libreoffice.py
```

真实招标文件验收请使用脱敏副本，并保留原件只读备份。

## 8. 数据与隐私

- 上传文件和检测任务保存在后端机器的 `backend/storage/jobs/<任务ID>/`，试运行渲染的 PDF 和页面报告保存在任务的 `trial/` 子目录，失败时也可能保留部分渲染文件。
- 该目录仅用于本机运行，不建议同步到公共网盘或提交到代码仓库。
- 项目不应直接覆盖原始招标文件或原始候选文件；正式使用前请先用副本验证。
- 如果处理商业秘密，请在公司授权的电脑和存储位置运行，并按公司数据安全要求管理备份与访问权限。

## 9. 已知限制

- 前端生产构建可在本地执行 `cd frontend && npm run build` 验证。
- Word 文本框、脚注、尾注、修订、SmartArt、OLE 等复杂 OOXML 对象仍需专项验收。
- Excel 宏、ActiveX、复杂数据透视表、外部链接和部分嵌入对象仍需专项验收。
- 不应仅凭系统“无严重风险”结果自动提交投标文件；正式提交前必须人工复核。
