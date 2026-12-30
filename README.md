# Bid Document Checker（投标文件完整性检测工作台）

上传招标模板和投标文件，按章节或工作表核对差异。Word（DOCX）支持同一标包的多个分册，Excel（XLSX）支持一份模板与一份报价表。

检测结果用于辅助人工复核，不能保证投标合规。使用前需用账号密码注册或登录，每个账号只能查看本账号的检测历史和报告；上传文件和报告按账号隔离保存在项目根目录的 `temp/jobs/<账号ID>/<任务ID>/`（已加入 `.gitignore`）。

## Windows 快速开始

1. 安装 Python 3.11 或 3.12 和 Node.js 20。首次安装依赖需要联网。
2. 依次双击 `start_backend.bat` 和 `start_frontend.bat`，保持两个窗口运行。
3. 打开 [工作台](http://localhost:5173)，首次使用先注册账号并登录，然后上传同一标包的文件，点击「开始检测」。

普通检测无需 LibreOffice。需要从 Word 风险查看原页或核对 Excel 打印页时，在检测前勾选「LibreOffice 页面对照」。

## 文档导航

| 想了解什么 | 文档 |
| --- | --- |
| 手动安装、macOS 和 Linux 启动、日常操作、部署与排障 | [操作手册](docs/操作手册.md) |
| 哪些改动会触发风险，哪些内容需要人工确认 | [检测规则与限制](docs/检测规则.md) |
| Word 章节内如何匹配段落 | [段落对齐设计](docs/word-section-alignment.md) |
| 为什么正常填写会被标为固定文字改动 | [Word 填写误报分析与改进建议](docs/word-fill-analysis.md) |
| 代码入口、测试与前端构建 | [开发与测试](docs/开发与测试.md) |
| 上传文件、查询进度、获取报告 | [API 参考](docs/API.md) |
| 以往测试与试点记录 | [历史归档](docs/history/) |
