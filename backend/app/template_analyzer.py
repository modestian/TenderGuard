from pathlib import Path
import hashlib, re
from docx import Document
from openpyxl import load_workbook

def sha256(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def analyze_docx(path):
    doc=Document(path)
    paragraphs=[]
    for i,p in enumerate(doc.paragraphs):
        text=p.text.strip()
        if text:
            paragraphs.append({"index":i,"text":text,"style":p.style.name if p.style else None,
                "runs":[{"text":r.text,"bold":r.bold,"italic":r.italic,"underline":r.underline} for r in p.runs if r.text]})
    tables=[]
    for ti,t in enumerate(doc.tables):
        rows=[]
        for ri,row in enumerate(t.rows):
            rows.append({"index":ri,"cells":[c.text for c in row.cells]})
        tables.append({"index":ti,"rows":rows,"row_count":len(rows),"column_count":len(t.columns)})
    return {"format":"docx","sha256":sha256(path),"paragraphs":paragraphs,"tables":tables,
      "headers_footers":[{"section":i,"header":[p.text for p in s.header.paragraphs if p.text.strip()],
                          "footer":[p.text for p in s.footer.paragraphs if p.text.strip()]} for i,s in enumerate(doc.sections)],
      "images_count":sum(1 for rel in doc.part.rels.values() if "image" in rel.reltype)}

def analyze_xlsx(path):
    wb=load_workbook(path,data_only=False)
    sheets=[]
    for ws in wb.worksheets:
        cells=[]
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None:
                    val=str(c.value)
                    cells.append({"coordinate":c.coordinate,"value":val[:1000],"data_type":c.data_type,
                      "is_formula":c.data_type=="f","number_format":c.number_format,
                      "style_id":c.style_id,"locked":c.protection.locked if c.has_style else True})
        sheets.append({"name":ws.title,"state":ws.sheet_state,"max_row":ws.max_row,
          "max_column":ws.max_column,"merged_ranges":[str(x) for x in ws.merged_cells.ranges],
          "cells":cells,"images_count":len(ws._images),
          "freeze_panes":str(ws.freeze_panes) if ws.freeze_panes else None})
    return {"format":"xlsx","sha256":sha256(path),"sheets":sheets}

def analyze_template(path):
    ext=Path(path).suffix.lower()
    if ext==".docx": return analyze_docx(path)
    if ext==".xlsx": return analyze_xlsx(path)
    raise ValueError("仅支持 DOCX / XLSX 原始模板")
