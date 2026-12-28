# v16：Excel 多工作表与语义化混合字段编译器

## 本轮新增
- 一个 XLSX 可以配置多个工作表；每个工作表生成独立原生 Manifest。
- 每个工作表必须显式出现在配置中，遗漏或额外工作表均拒绝编译。
- 每个工作表可授权普通文本/数值单元格，也可配置一个混合文本单元格。
- 混合文本字段支持固定 prefix、固定 suffix、字段名、必填、最大长度、日期正则。
- 自动收集每张表的公式并写入 protected_formulas；公式或合并从属单元格禁止授权。
- 每份 Manifest 保留同一个原始文件 SHA-256 和目标 sheet 名。
- 生成 index.json，列出工作表到 Manifest 的映射。

## 配置示例
```json
{
  "confirmed": true,
  "source_sha256": "原始文件SHA256",
  "sheets": [
    {
      "name": "商务信息",
      "cells": {
        "B3": {"type": "text", "max_length": 100, "required": true},
        "C3": {"type": "number", "min": 0, "max": 1}
      },
      "mixed_text": {
        "cell": "A5",
        "fields": [
          {"prefix": "委托人：", "suffix": "（盖章）", "field": "principal", "max_length": 100},
          {"prefix": "日期：", "suffix": "", "field": "sign_date", "type": "date",
           "date_pattern": "^\\s*\\d{4}年\\d{1,2}月\\d{1,2}日\\s*$"}
        ]
      }
    }
  ]
}
```

## 编译
```bash
python compiler_v16.py --source original.xlsx --config config.json --output-dir compiled_manifests
```
输出 `compiled_manifests/index.json` 和每个工作表对应的 `*.manifest.json`。

## 接入既有批量引擎
对同一原始工作簿和候选工作簿，每个 sheet manifest 配置为一个 document 项，`document_id` 必须唯一，`engine` 为 `xlsx`，source/candidate 指向同一对文件，manifest 指向对应 sheet 的原生 Manifest。批量引擎逐个调用既有 Excel 引擎；每次只检查该 Manifest 指定的工作表，最终由 batch_runner 汇总。

## 回归
```bash
python test_v16.py
```
已覆盖多工作表生成、任意坐标混合文本、公式授权拒绝、工作表配置遗漏拒绝。

## 限制与安全边界
- 每个工作表当前只支持一个混合文本单元格；一个工作表需要多个混合文本单元格时，需拆成多规则对象并扩展底层 Excel 引擎。
- 当前混合文本采用固定前缀/后缀和字段约束；复杂跨行、富文本分段、多个字段共享一个单元格的格式仍需额外适配。
- 生成的规则仍需人工确认，系统不从空白单元格自动推断授权。
- 该编译器目前是独立命令行模块，尚未接入 v14/v15 Web 授权配置 UI。
- 多 sheet 执行是“同一工作簿拆成多个检测项”，不是单次 Excel 引擎内部并行遍历所有工作表。
- 现有引擎的工作簿级结构/图片/外部链接检查会在每个 sheet 检测项重复执行；后续应抽离为一次性的 workbook-level 检查，避免重复告警。
