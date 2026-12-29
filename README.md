# Tender Integrity Workbench（投标文件完整性检测工作台）

本地运行的招投标文档核对工具：上传招标模板与我方已填写的投标文件（DOCX / XLSX），自动比对固定文字、填写值、公式、合并单元格、样式、图片/签章及渲染页面差异，按严重风险、人工复核、提示分级输出结论，并提供章节对照、工作表对照、页面对照与 HTML 报告。

> **定位与边界**：内部测试 / 试运行工具。检测结果只覆盖已实现的文档对象和规则，不能替代人工审查，不能保证投标合规，也不能自动判断是否废标。所有处理均在本机完成，文件默认不上传云端。

## 功能概览

- **Word（DOCX）一键智能检测**：自动定位“投标/响应文件格式”章节并拆分，支持同一标包多分册；章节内按顺序对齐段落、表格与纯图片，再逐段/逐表/逐逻辑单元格比对固定文字、填写值、表格与图片。
- **Excel（XLSX）一键智能检测**：逐工作表比对单元格内容、公式、合并区域、页面设置、行列尺寸、样式、图片/签章与外部链接；区分空白格填写、占位符填写与受保护内容改动。
- **对照与风险清单**：整页展开的章节/工作表同步对照，逐行标注状态；风险清单汇总自动分析结果，支持定位到对应章节/工作表，并可打开完整 HTML 报告。
- **LibreOffice 页面对照（试运行）**：可选调用本机 LibreOffice 将 DOCX/XLSX 渲染为 PDF，Word 按结构风险查看两侧原页，Excel 按打印页配对并标注差异；默认关闭，不影响普通结构检测。
- **本地优先**：默认仅监听本机地址，适合在公司授权环境中试运行。

## 环境要求

- Windows 10/11、macOS 或 Linux
- Python 3.10 或更高版本（建议 3.11 / 3.12）
- Node.js 18 或更高版本（建议 20 LTS）与 npm
- 首次安装 Python / npm 依赖需要网络
- **LibreOffice（可选）**：仅「LibreOffice 页面对照」需要；未加入 PATH 时可设置环境变量 `LIBREOFFICE_PATH` 指向 `soffice.exe` 或安装目录。普通结构检测无需安装。

## 项目结构

```text
tender-integrity-workbench/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI 路由、上传校验、任务与报告接口
│   │   ├── page_compare.py    # LibreOffice 页面对照（试运行）
│   │   └── libreoffice.py     # LibreOffice 调用与状态检测
│   ├── storage/               # 本地运行数据（自动写入，不纳入版本控制）
│   ├── requirements.txt
│   └── run.py                 # 后端启动入口，支持 HOST / PORT / RELOAD 环境变量
├── frontend/
│   ├── src/                   # Vue 3 + TypeScript + Element Plus 页面
│   ├── package.json
│   └── vite.config.ts         # 开发代理，/api 转发到本地后端
├── deploy/                    # Linux 部署：一键脚本、nginx 配置、systemd 服务
├── docs/
│   ├── 操作手册.md            # 日常操作、报告留档、部署运维与常见问题
│   ├── word-section-alignment.md  # Word 章节内段落对齐与风险判定设计
│   └── history/               # 历史版本测试报告与试点记录（只读归档）
├── tests/                     # 智能检测与页面对照测试脚本
├── 材料/                      # 本地招标/投标参考材料（不纳入版本控制）
├── smart_word_compare.py      # Word 一键智能比对引擎
├── smart_excel_compare.py     # Excel 一键智能比对引擎
├── start_backend.*            # 后端启动脚本（bat / ps1 / sh）
├── start_frontend.*           # 前端启动脚本（bat / ps1 / sh）
├── AGENTS.md                  # 仓库协作与验证规范
└── README.md
```

## 快速开始

### Windows（推荐，使用启动脚本）

1. 将项目放在固定目录，安装 Python 3.11+ 与 Node.js 20 LTS。
2. 双击 `start_backend.bat`，等待依赖安装完成，后端启动在 `http://127.0.0.1:8000`。
3. 双击 `start_frontend.bat`，等待依赖安装完成。
4. 浏览器打开 `http://localhost:5173`。

### 手动启动

**后端**（Windows / macOS / Linux 通用，首次需先创建虚拟环境并安装依赖）：

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt
python backend/run.py
```

Windows 若 PowerShell 阻止激活脚本，可直接执行：

```powershell
.\.venv\Scripts\python.exe backend\run.py
```

**前端**（另开一个终端）：

```bash
cd frontend
npm install
npm run dev
```

浏览器打开 `http://localhost:5173`。后端默认监听 `127.0.0.1:8000`，可通过环境变量 `HOST`、`PORT`、`RELOAD=1` 调整。

## 使用说明

> 完整日常操作步骤、报告留档、服务器运维与故障排查见 [操作手册](docs/操作手册.md)。以下为快速参考。

### 1. 一键智能检测（推荐）

1. 在首页「智能检测」上传一份模板：
   - **Word**：可一次选择或拖入同一项目、同一标包的多份 DOCX，也可用「添加分册」追加文件；
   - **Excel**：一份 XLSX 报价模板和一份填写后的 XLSX。
   - 每份文件上限 300 MB，仅支持 `.docx` / `.xlsx`（排除 Office 临时文件）。
2. 点击「开始检测」，无需配置锚点、正则或 Manifest：
   - **Word**：自动定位“投标/响应文件格式”章节、拆分章节、匹配我方章节，逐段/逐表比对固定文字、填写值、表格与图片；表格按行对齐、按逻辑单元格（含合并单元格）逐格检查，仅对固定内容被改动/清空及缺失固定行的单元格标红，空白模板格填写、占位符填写和长文本填写标为填写。
   - **Excel**：逐工作表比对单元格内容、公式、合并单元格、页面设置、行列尺寸、样式和图片/签章；模板空白格或占位符中的填写识别为填写，固定内容、公式或受保护格式改动标为严重风险，填写引起的格式/行高变化及新增图片/签章标为人工复核。
3. 检测完成后自动进入对照页；通过顶部导航在「智能检测 / 章节对照（Excel 为工作表对照）/ 风险清单 / 页面对照」之间切换。
4. **对照页**整页展开：Word 逐行对齐展示模板与我方对应内容，长文本自动等高对齐，表格以单元格网格展示两侧内容（左侧空白格保留虚线占位，右侧填写内容自动撑高同行高度）；Excel 以表格行对齐展示两侧工作表，每个单元格标注状态（绿色为填写、红色为固定内容/格式异常、黄色为需人工复核）。段落/单元格中的图片按原顺序并排展示。
5. **风险清单**查看检测结论汇总、自动分析结果、风险条目与两侧对照明细；可点击风险项定位到对应章节/工作表，或打开完整 HTML 报告。模板外章节/工作表仅在「风险清单」中汇报。
6. 首页「最近检测」列出本地最近 3 次完成的结果，可直接打开；任务 ID 写入地址栏 `?job=`，刷新或打开本机链接可恢复结果。
7. 严重风险与人工复核项均需人工确认后再提交投标文件。

### 2. LibreOffice 页面对照（试运行）

1. 在后端安装 LibreOffice，并按 `backend/requirements.txt` 安装依赖（含 PyMuPDF）；升级后重启后端并刷新前端。
2. 在「智能检测」勾选「LibreOffice 页面对照（试运行）」后开始检测（默认关闭），或从顶部「页面对照」进入上传。旧版另存副本的任务需要重新检测。
3. **Word** 在章节对照或风险清单点击「查看原页」，分别查看模板和匹配分册的渲染页。可独立翻页、切换分册、缩放，点击「重新定位」恢复自动定位。「返回」回到之前的查看位置。
4. Word 使用章节标题、段落或表格行在各自 PDF 的文字层中查找。只找到章节时显示「章节附近」，缺章或无法可靠定位时留空，可手动浏览。不会按同页码补配，也不生成页面差异框。重复文字、跨页、字体替换和图片可能影响定位。结构检测失败时仅支持手动浏览。
5. **Excel** 继续按打印页配对、标注文字与画面差异，支持缩放、同步滚动、筛选和隐藏标注。公式及隐藏内容请查看结构检测。两种模式均使用独立配置渲染，每份超时 180 秒，无 OCR 或签章真伪鉴别。

### 3. 检测规则要点

- **Word 段落对齐**：章节内先按顺序对齐段落、表格和纯图片，再检查固定内容及填写值；同行展示的文字仍可能被判为严重风险。详见 [章节内的段落对齐与风险判定](docs/word-section-alignment.md)。
- **独立格式模板**：Word 也支持以编号投标/应答/响应文件封面起始的独立模板。没有格式总章时，按同样式的连续起始标题识别，保留封面，并将 `9.7` 一类子标题留在所属章节中；自动编号请核对原页。
- **分册**：Word 使用一份模板和一份或多份同标包投标文件。请求中重复提交 `bid_file` 字段；每份分册须有可识别的标题和不同的文件名。系统分别拆分，再对全部章节做一对一匹配，最后判断缺失；未匹配的投标章节列入模板外章节。分册识别失败会提示具体文件名。提交前请确认分册属于同一标包，并核对重名章节是否匹配正确；系统不自动验证标包归属。
- **Word 括号与占位符**：固定文字不能任意增删；明确的占位符、下划线或末尾冒号允许填写，括号内文字按字段白名单判定，投标有效期、服务期、税率、日期等固定条款改动判为严重风险。括号内仅允许填写明确空位（`【】`、下划线、`XX`、省略号），保留说明文字与单位。姓名等短标签后增加冒号和值会提示人工复核。
- **Word 表格**：对首格标为“示例”的行不强制保留；可见单元格数量相同时按顺序比对，合并范围及表格结构变化单独提示。
- **Excel 数值与公式**：固定数值按读取到的十进制值比较，区分布尔值和数值；固定公式检查公式类型与原文，不计算公式结果，等价的公式改写也会被提示。隐藏行列、移除显式尺寸或格式会触发检查，默认行高变化按实际有内容的模板行汇总复核。
- **Excel 宽表对照**：八列及以上的宽表默认按行上下对照，可在工作表对照中切换；打印页有可对应的长边框时，按边框归并单元格内的多行文字。公式计算结果的显示变化请结合结构报告核对，打印页面无法单独判断公式是否改写；细线偏移和重复底纹会做容差处理，微小变化仍需人工复核。

## 操作手册与文档维护

`docs/` 用于沉淀面向使用者和运维的稳定文档，与代码同仓维护：

| 文档 | 内容 | 更新时机 |
| --- | --- | --- |
| `docs/操作手册.md` | 安装启动、检测流程、结果核对、报告留档、Linux 部署运维、常见问题、数据安全 | 界面、操作流程、接口、部署方式或使用限制变化时 |
| `docs/word-section-alignment.md` | Word 章节内段落对齐与风险判定设计 | 对齐算法、评分或风险规则调整时 |
| `docs/history/` | 历史版本测试报告与试点记录 | 只读归档，不修改已有文件 |

维护约定：

1. **单一入口**：日常操作只维护 `docs/操作手册.md`，不在 README 重复粘贴完整步骤；README 保留快速开始与概要，并链接到手册。
2. **同步更新**：改动检测规则、前端操作、API 或部署脚本时，在同一提交中更新手册对应章节；设计原理变化同步更新专题文档。
3. **新增专题**：新增专题文档放在 `docs/` 下，并在 `README.md` 与 `docs/操作手册.md` 中补充链接，避免孤立文档。
4. **脱敏与准确**：文档使用 UTF-8 简体中文，不写入真实企业名称、金额、内部地址或凭据；命令、路径、按钮名称与接口需与当前代码一致。
5. **提交前检查**：执行 `git diff --check`，核对文档内相对链接可访问；阶段性报告放入 `docs/history/` 后不再改写。

## API 概览

- 前端：`http://localhost:5173`
- 后端 API：`http://127.0.0.1:8000`
- OpenAPI 文档：`http://127.0.0.1:8000/docs`

| 接口 | 说明 |
| --- | --- |
| `GET /api/health` | 服务健康检查 |
| `POST /api/smart/jobs` | 创建任务 ID，用于后续轮询进度 |
| `GET /api/smart/jobs/{job_id}` | 查询任务状态、阶段、进度、耗时与错误 |
| `GET /api/smart/recent-jobs` | 查询最近完成的检测任务摘要，默认 3 条，最多 20 条 |
| `POST /api/smart/word-detect` | Word 智能检测；表单字段 `tender_file`、一个或多个 `bid_file`，可选 `trial=true`、`job_id` |
| `POST /api/smart/excel-detect` | Excel 智能检测；表单字段 `tender_file`、`bid_file`，可选 `trial=true`、`job_id` |
| `GET /api/smart/report/{job_id}` / `/html` | 结构检测 JSON / HTML 报告；加 `?trial=true` 获取页面对照报告 |
| `GET /api/smart/asset/{job_id}/{which}/{filename}` | 结构检测中的对齐图片资源 |
| `GET /api/smart/trial/asset/{job_id}/{which}/{filename}` | 页面对照中的页面图片资源 |
| `GET /api/smart/page/{job_id}/{document}/{number}.png` | 页面对照页面图；`document` 0 为模板、1 起为投标分册，页码从 1 开始 |
| `GET /api/tools/libreoffice/status` | 检测本机 LibreOffice 是否可用及路径 |

检测接口响应 `result` 为结构检测结果；启用 `trial=true` 时 `result.trial` 给出渲染摘要或失败原因，成功时 `trial_result.kind=visual`，Word 的 `mode=word_preview`，`documents` 列出文件与页数，`sections` 按章节和风险序号记录两侧页码与定位依据。Excel 保留配对页与差异标注。Word 无法识别章节但成功渲染时，结构状态为 `unavailable`。检测时前端先用 `POST /api/smart/jobs` 取得任务 ID 并在请求中附带 `job_id`；不传时后端自动生成。

## 服务器部署（Linux 示例）

项目附带一键部署脚本与配置，默认目录 `/opt/tender-integrity-workbench`，nginx 提供前端静态页面并将 `/api/` 反向代理到 `127.0.0.1:8000`：

```bash
cd /opt/tender-integrity-workbench
bash deploy/deploy.sh
```

- `deploy/deploy.sh`：创建虚拟环境、安装后端依赖、缺少 `frontend/dist` 时构建前端，并安装 systemd 服务与 nginx 站点配置（`deploy/tender-workbench.service`、`deploy/nginx.conf`）。
- 前端请求统一使用相对路径 `/api`，开发环境由 Vite 代理、生产环境由 nginx 代理。
- 可通过 `APP_DIR=/your/path bash deploy/deploy.sh` 指定其他部署目录。

## 测试

在项目根目录执行（建议使用项目虚拟环境）：

```bash
python tests/test_smart_excel_compare.py
python tests/test_smart_word_tables.py
python tests/test_smart_regressions.py
python tests/test_libreoffice.py
```

- `test_smart_excel_compare.py` 依赖本地 `材料/excel/original_template.xlsx` 与 `filled_candidate.xlsx`（未纳入版本控制）；缺少样例时可单独运行 `test_smart_word_tables.py`、`test_smart_regressions.py` 与 `test_libreoffice.py` 并说明未覆盖项。
- 真实招标文件验收请使用脱敏副本，并保留原件只读备份。

## 数据与隐私

- 上传文件和检测任务保存在后端机器的 `backend/storage/jobs/<任务ID>/`；试运行渲染的 PDF 与页面报告保存在任务的 `trial/` 子目录，失败时也可能保留部分渲染文件。
- 该目录仅用于本机运行，不要同步到公共网盘或提交到代码仓库。
- 不要把真实标书、报价、签章、个人信息、上传文件、生成报告或浏览器缓存提交到版本库；`材料/` 中真实文件只读，测试优先使用合成或脱敏样例。
- 项目不应直接覆盖原始招标文件或原始候选文件；正式使用前请先用副本验证。处理商业秘密时，请在公司授权的电脑和存储位置运行，并按公司数据安全要求管理备份与访问权限。

## 已知限制

- 前端生产构建可在本地执行 `cd frontend && npm run build` 验证。
- LibreOffice 页面对照为试运行能力，无 OCR 与签章真伪鉴别，分页差异和相似表格可能错配或漏检。
- Word 文本框、脚注、尾注、修订、SmartArt、OLE 等复杂 OOXML 对象仍需专项验收。
- Excel 宏、ActiveX、复杂数据透视表、外部链接和部分嵌入对象仍需专项验收。
- 不应仅凭系统“无严重风险”结果自动提交投标文件；正式提交前必须人工复核。
