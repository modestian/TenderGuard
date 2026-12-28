# 真实报价表试点验收记录

## 文件关系
- 原始模板：用户提供的《招标文件附件：报价表-格式.xlsx》
- 候选文件：用户提供的《招标文件附件：报价表-最终.xlsx》
- 授权基准：`excel/real_quote_manifest.json`
- 原始模板 SHA-256：`e01622123b10467e4981898a386140a0bf541ea0818c569d8fb28bc33c62c171`

## 授权范围
- 可填写：F3 产品品牌型号、G3 投标折扣（0–100%）、J3 增值税税率（0–100%）。
- A5 允许投标人名称、签字及日期按固定前后缀填写；签章真实性仍须人工核验。
- 保护：其余单元格内容、全部单元格样式、公式、合并区域、打印设置、行列尺寸和非授权图片/对象。
- 新增图片仅在第5行允许进入人工复核，不自动放行。

## 本次候选文件检测发现
1. F3 自动换行从关闭/未设置变为开启：严重风险 `CELL_STYLE_CHANGED`。
2. A5 投标人名称和日期填入，固定标签/结构匹配：人工复核 `A5_SIGNING_BLOCK_FILLED`。
3. 第5行高度从49变为68：普通复核 `ROW_HEIGHT_CHANGED`。
4. 新增手写签名图片锚定在 C5：人工复核 `SIGNATURE_IMAGE_ADDED`；必须由经办人核验签名授权及印章要求。
5. 外部链接路径由 Windows 盘符路径改写为 POSIX 风格路径：普通复核 `EXTERNAL_LINK_PATH_REWRITTEN`；不可擅自刷新或删除链接。
6. 外部链接存在 refreshError 标记：信息提示；应确认引用文件是否仍有用途。
7. H3/I3/K3 三个公式文本保持不变。
8. 原始图片保留，候选新增图片与原始图片哈希不同。

## v23 引擎问题及修复
v23 将 `xl/drawings/` 部件计入通用 OOXML 对象数量。由于图片新增会创建 drawing XML 及其关系文件，造成 `OOXML_FEATURE_INVENTORY_CHANGED` 严重告警，与图片专项规则重复。v24 将 drawings 从通用对象计数中排除，图片仍由图片哈希及锚点规则独立检测；同时对重复 refreshError 部件提示去重。

## 本次结论
候选文件状态仍为 `critical`，原因是 F3 样式确实变化。签章图片、签章文字需要人工核验；行高及外部链接变化需要复核。不能将候选文件判为无风险。

## 运行
```bash
python test_real_quote_pilot.py --original "/path/报价表-格式.xlsx" --candidate "/path/报价表-最终.xlsx" --output real_quote_pilot_report.json
```
