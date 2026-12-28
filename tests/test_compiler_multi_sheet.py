from pathlib import Path
import sys, tempfile, hashlib, json
from openpyxl import load_workbook
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from compiler_v16 import compile_xlsx_multi

def digest(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
  with tempfile.TemporaryDirectory() as td:
    td=Path(td); src=td/'multi.xlsx'
    wb=load_workbook(ROOT/'材料/excel/original_template.xlsx')
    ws=wb.active; ws.title='报价表'
    ws2=wb.create_sheet('商务信息'); ws2['A1']='投标人：';ws2['B1']='';ws2['C1']='（盖章）';ws2['D1']='固定条款'
    ws2['E1']='=1+1'
    wb.save(src);wb.close()
    cfg={'confirmed':True,'source_sha256':digest(src),'sheets':[
      {'name':'报价表','cells':{'F3':{'type':'text','max_length':80},'G3':{'type':'number','min':0,'max':1}},
       'mixed_text':{'cell':'A5','fields':[{'prefix':'投标人：','suffix':'（盖单位公章）','field':'company_name','max_length':100},
         {'prefix':'日期：','suffix':'','field':'date','type':'date','date_pattern':r'^\s*\d{4}年\d{1,2}月\d{1,2}日\s*$'}]}},
      {'name':'商务信息','cells':{'B1':{'type':'text','max_length':100}},
       'mixed_text':{'cell':'A1','fields':[{'prefix':'投标人：','suffix':'（盖章）','field':'company_name','max_length':100}]}}
    ]}
    out=td/'manifests'; idx=compile_xlsx_multi(src,cfg,out)
    assert len(idx['sheet_manifests'])==2
    manifest_name=idx['sheet_manifests'][1]['manifest']
    m2=json.loads((out/manifest_name).read_text(encoding='utf8'))
    assert m2['sheet']=='商务信息' and m2['mixed_text_cell']=='A1'
    assert m2['protected_formulas']['E1']=='=1+1'
    bad=json.loads(json.dumps(cfg));bad['sheets'][1]['cells']['E1']={'type':'number','min':0,'max':9}
    try: compile_xlsx_multi(src,bad,td/'bad')
    except ValueError: pass
    else: raise AssertionError('formula cell authorization must be rejected')
    bad2=json.loads(json.dumps(cfg));bad2['sheets'].pop()
    try: compile_xlsx_multi(src,bad2,td/'bad2')
    except ValueError: pass
    else: raise AssertionError('omitted sheet must be rejected')
  print('PASS: multi-sheet manifest generation')
  print('PASS: mixed text fields compiled for arbitrary cell coordinates')
  print('PASS: formulas remain protected and cannot be authorized')
  print('PASS: incomplete sheet configuration rejected')
  print('ALL COMPILER TESTS PASSED')
if __name__=='__main__': main()
