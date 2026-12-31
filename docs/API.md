# API 参考

本地后端默认地址为 `http://127.0.0.1:8000`，可打开 [OpenAPI 文档](http://127.0.0.1:8000/docs) 查看参数。前端使用相对路径 `/api`，开发时由 Vite 转发，部署时由 Nginx 转发。

除 `/api/health`、`/api/tools/libreoffice/status` 和 `/api/auth/*` 外，其余接口均需先登录。登录成功后服务端通过 HttpOnly Cookie（`tender_session`，SameSite=Lax）维持会话；浏览器和 HTTP 客户端后续请求自动携带即可。未登录或会话失效返回 401。每个账号拥有独立的任务目录、历史记录、报告、图片和取消状态，不能访问其他账号的任务。

## 提交检测

1. 需要轮询进度时，先调用 `POST /api/smart/jobs` 获取 `job_id`。也可以直接提交检测，由后端生成任务 ID。
2. 使用 `multipart/form-data` 上传一份 `tender_file` 和对应的 `bid_file`。Word 多分册重复提交 `bid_file` 字段，Excel 只提交一份候选工作簿。每份文件上限 300 MB。
3. 检测请求返回前，可用已有的 `job_id` 查询进度。完成后读取响应中的 `result`，或按任务 ID 获取 JSON 和 HTML 报告。

## 接口列表

| 接口 | 说明 |
| --- | --- |
| `GET /api/health` | 服务健康检查（无需登录） |
| `GET /api/auth/me` | 查询当前登录状态与账号信息 |
| `POST /api/auth/register` | 注册并登录，JSON 字段 `username`、`password`；账号不能重复（不区分大小写），重复返回 409，格式错误返回 400 |
| `POST /api/auth/login` | 登录，JSON 字段 `username`、`password`；账号或密码错误返回 401 |
| `POST /api/auth/logout` | 退出登录并清除会话 Cookie |
| `POST /api/smart/jobs` | 创建任务 ID，用于后续轮询进度 |
| `GET /api/smart/jobs/{job_id}` | 查询任务状态、阶段、进度、耗时与错误 |
| `GET /api/smart/recent-jobs` | 查询当前账号最近检测任务摘要，默认最多 10 条已完成或已停止任务；检测中的任务优先显示且不占用 10 条名额。存在运行中任务时暂不清理最早记录，结束后查询会清理至最近 10 条。结果为 `running`、`completed` 或 `cancelled` 状态，按最近一次完成、停止或复用时间排序，返回 `last_used_at`、`trial` 与自定义名称 `name` |
| `POST /api/smart/jobs/{job_id}/cancel` | 请求停止检测任务。运行中任务标记取消并返回 `{"ok": true}`；等待上传前创建的任务返回 `{"ok": true, "pending": true}`；已完成或失败任务返回 `{"ok": false, "status": "..."}` |
| `POST /api/smart/jobs/{job_id}/continue` | 仅对状态为 `cancelled` 的任务生效，沿用该任务保存的原文件与同一 `job_id` 继续检测，返回 `{"job_id": 任务ID, "status": "running", "trial": 是否启用页面对照}`。省略 `trial` 时沿用原任务配置，也可显式指定；运行中、非已停止任务返回 409，原文件缺失或无权限返回 404/400 |
| `POST /api/smart/jobs/{job_id}/rename` | 重命名当前账号下的检测任务，JSON 字段 `name`，最长 80 个字符，连续空白会合并；留空字符串恢复默认显示原招标文件名。返回 `{"ok": true, "job_id": "...", "name": "..."}`，不存在返回 404，格式或长度错误返回 400 |
| `POST /api/smart/jobs/{job_id}/redetect` | 复用已完成或已停止任务保存的原文件创建新任务重新检测，可带 `?trial=true`；原任务保持不变 |
| `DELETE /api/smart/jobs/{job_id}` | 删除指定任务的本地文件与报告；运行中的任务返回 409 |
| `POST /api/smart/word-detect` | Word 智能检测。表单字段 `tender_file`、一个或多个 `bid_file`，可选 `trial=true`、`job_id`。若同账号已有文件名、内容哈希与页面对照配置完全一致的已完成任务，直接复用并返回 `reused: true` 与原任务 ID |
| `POST /api/smart/excel-detect` | Excel 智能检测。表单字段 `tender_file`、`bid_file`，可选 `trial=true`、`job_id`。重复上传判定同 Word，命中时返回 `reused: true` 与原任务 ID |
| `GET /api/smart/report/{job_id}` / `GET /api/smart/report/{job_id}/html` | 结构检测 JSON / HTML 报告。加 `?trial=true` 获取页面对照报告 |
| `GET /api/smart/asset/{job_id}/{which}/{filename}` | 结构检测中的对齐图片资源 |
| `GET /api/smart/trial/asset/{job_id}/{which}/{filename}` | 页面对照中的页面图片资源 |
| `GET /api/smart/page/{job_id}/{document}/{number}.png` | 页面对照页面图。`document` 0 为模板、1 起为投标分册，页码从 1 开始 |
| `GET /api/tools/libreoffice/status` | 检测本机 LibreOffice 是否可用及路径 |

## 重复上传复用

检测接口完成上传并计算每个文件的 SHA-256 后，会在当前账号的已完成历史中查找同类型（DOCX/XLSX）、同一组文件名、内容哈希完全一致且 `trial` 页面对照配置相同的任务；请求启用页面对照时还要求原任务已成功生成页面对照报告。命中后不再重新解析或渲染，删除本次新建的空任务目录，返回 `{"job_id": 原任务ID, "status": ..., "result": 原报告, "reused": true}`（启用页面对照时附带原 `trial_result`），同时刷新原任务的 `last_used_at` 与 `reuse_count`，使其排到检测历史最新位置并在历史清理时优先保留。未命中时按原流程执行。旧版任务缺少 `files_meta` 时按保存的原文件补算哈希并写回状态。

## 停止与继续检测

`POST /api/smart/jobs/{job_id}/cancel` 可停止当前账号下检测中的任务，也可在等待上传阶段停止已创建的任务。停止时正在转换的 LibreOffice 进程会被终止；已经保存原文件的任务会保留任务目录与原文件，清理未完成的报告和中间输出，并将状态写为 `cancelled`；已停止记录与已完成记录共同计入最近 10 条历史任务。尚未保存原文件的停止任务会随上传完成保留已上传文件，无法保留时删除目录。

`POST /api/smart/jobs/{job_id}/continue` 仅用于状态为 `cancelled` 且原文件仍存在的任务。它沿用原任务 ID 与原文件重新执行检测，不新增历史记录，返回 `{"job_id": 任务ID, "status": "running", "trial": 是否启用页面对照}`。查询参数 `trial` 省略时沿用任务停止前的页面对照配置，显式传入 `true`/`false` 可覆盖；启用页面对照前会检查 LibreOffice 是否可用。完成后按原任务流程查询进度与报告；原已停止记录中的历史状态会被更新为运行中，再变为已完成或失败。

## 重命名任务

`POST /api/smart/jobs/{job_id}/rename` 修改当前账号下任一检测任务在历史列表中的显示名称，请求体为 `{"name": "项目A 报价"}`。名称会去除首尾空白并合并连续空白，最长 80 个字符；传入空字符串或全空白可恢复默认显示原招标文件名。自定义名称保存于任务状态 `state.json` 的 `name` 字段，后续写入任务状态时会保留已有名称；任务不存在或不属于当前账号返回 404，名称过长返回 400。检测历史接口通过 `name` 返回该字段。

## 重新检测已有任务

`POST /api/smart/jobs/{job_id}/redetect` 接受当前账号下状态为 `completed` 或 `cancelled` 且原始上传文件仍存在的任务。后端将原文件复制到新的任务目录，返回 `{"job_id": 新任务ID, "status": "running"}`，之后按新任务 ID 查询进度和获取报告。可用查询参数 `trial=true` 指定本次是否启用 LibreOffice 页面对照；启用前会检查本机 LibreOffice 是否可用。运行中的任务、其它状态任务、缺失原文件或格式无效的任务会返回 409/404/400。原任务目录不会被修改；新任务运行期间暂缓清理最早历史，任务结束后按最近 10 条自动清理。

## Word 对照行与风险定位

`sections[].rows[]` 中的 `table_row` 用 `t_row` 和 `b_row` 分别表示模板和投标表格的原始行号，从 1 开始。无对应行的一侧为 `null`。兼容字段 `row` 优先取模板行号，仅新增行取投标行号。两侧单元格的 `coord` 使用各自原表的行列坐标。

风险的 `row_index` 是所属章节 `rows` 数组的下标，从 0 开始。表格固定单元格的 `location` 使用模板坐标。多处新增的汇总风险定位到首处新增，未提供下标的风险定位到章节。

Word 已配对段落的 `t_parts` 和 `b_parts` 按原文顺序给出高亮片段。`kind` 为 `fixed`、`fill`、`bad` 或 `extra`，分别表示保留文字、填写、固定改动和待复核文字。片段只用于展示，风险分级以 `findings` 为准。一个段落可以同时包含填写值和固定改动。

- `FIELD_VALUE_REVIEW` 表示填写值或边界需复核，按 `manual_review` 汇总。
- `FORMAT_OR_LAYOUT_CHANGED` 保留首处 `row_index`，并在 `detail.changes[]` 返回各处的 `row_index`、原文摘要 `text`、属性键 `fields` 和中文名 `labels`。同一章节只计一项排版复核。历史报告可能缺少明细。

## 可选的页面报告

提交 `trial=true` 后，`result.trial` 包含渲染摘要或失败原因。渲染成功时，响应包含 `trial_result`，其 `kind` 为 `visual`。

- Word 的 `mode` 为 `word_preview`。`documents` 列出文件与页数，`sections` 按 `section_id` 和 `finding_index` 记录两侧页码及定位依据。无对应章节时相应侧为 `null`，无法可靠定位时 `page` 为 `null`。
- Excel 的 `sections` 记录打印页配对，`findings` 记录页面差异和标注位置。

Word 无法识别章节但成功渲染时，`result.status` 为 `unavailable`，仅支持手动浏览原页。

## 账号与租户隔离

- 账号格式：2-32 位字母、数字、中文、下划线、点或短横线；密码长度 6-128 位，后端使用 PBKDF2-SHA256 加盐哈希存储。
- 每个账号的 `user.id`（12 位十六进制）即租户 ID，任务文件保存在 `temp/jobs/<租户ID>/<任务ID>/`（可通过 `TENDER_STORAGE_DIR` 修改根目录），账号与会话保存在 `temp/auth.sqlite3`。
- 不同账号使用相同 `job_id` 也不会互相覆盖；查询、报告、资源、页面图、删除、取消、重新检测和补全任务均按当前登录账号校验归属。
- 运行中任务、取消标记、最近历史清理与 10 条上限均按账号分别计算。

[返回首页](../README.md) · [开发与测试](开发与测试.md)
