"""v16 multi-sheet Excel + semantic mixed-field manifest compiler.
Only explicitly confirmed authorization is compiled. Unselected cells and formulas stay protected.
"""
from pathlib import Path
import argparse, hashlib, json, math, re
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell


def sha256(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()

def req(ok,msg):
    if not ok: raise ValueError(msg)

def compile_xlsx_multi(source, config, out_dir):
    source=Path(source); out_dir=Path(out_dir); out_dir.mkdir(parents=True,exist_ok=True)
    digest=sha256(source)
    req(config.get('confirmed') is True,'必须明确确认授权')
    req(config.get('source_sha256')==digest,'原始模板 SHA-256 不匹配')
    wb=load_workbook(source, data_only=False)
    declared=config.get('sheets')
    req(isinstance(declared,list) and declared,'sheets 必须是非空数组')
    names=[x.get('name') for x in declared]
    req(len(names)==len(set(names)),'工作表配置名称重复')
    req(set(names)==set(wb.sheetnames),'必须为每个工作表提供配置，不能遗漏或添加')
    outputs=[]
    for sc in declared:
        name=sc['name']; ws=wb[name]
        m={'manifest_version':'1.1','source_file':source.name,'source_sha256':digest,
           'sheet':name,'editable_cells':{},'mixed_text_cell':None,'a5_lines':[],
           'protected_formulas':{},'formula_checks':{},
           'protected_parts':{'sheet_names':True,'merged_ranges':True,'print_area':True,
             'page_setup':True,'sheet_state':True,'cell_styles':True,'row_heights':True,
             'column_widths':True,'images':True,'external_links':True},
           'image_policy':{'allowed_anchor_rows':[],'new_image_action':'manual_review','deleted_image_severity':'critical'},
           'tolerances':{'row_height':0,'column_width':0}}
        for row in ws.iter_rows():
            for c in row:
                if c.data_type=='f': m['protected_formulas'][c.coordinate]=c.value
        for loc,rule in sc.get('cells',{}).items():
            req(bool(re.fullmatch(r'[A-Z]{1,3}[1-9][0-9]*',loc)),f'{name}!{loc}: 坐标无效')
            c=ws[loc]
            req(not isinstance(c,MergedCell) and c.data_type!='f',f'{name}!{loc}: 公式或合并从属格不可授权')
            typ=rule.get('type'); req(typ in ('text','number'),'仅支持 text / number')
            r={'type':typ,'required':bool(rule.get('required',True))}
            if typ=='text':
                n=rule.get('max_length',120); req(type(n) is int and 1<=n<=10000,'文本长度限制无效'); r['max_length']=n
            else:
                lo,hi=rule.get('min'),rule.get('max')
                req(all(type(x) in (int,float) and math.isfinite(x) for x in (lo,hi)) and lo<=hi,'数值范围无效')
                r.update(min=lo,max=hi)
            m['editable_cells'][loc]=r
        mixed=sc.get('mixed_text')
        if mixed:
            cell=mixed.get('cell'); req(isinstance(cell,str) and cell,'混合文本单元格缺失')
            c=ws[cell]; req(not isinstance(c,MergedCell) and c.data_type!='f','混合文本不能授权公式或合并从属格')
            fields=mixed.get('fields',[]); req(fields,'混合文本 fields 不能为空')
            lines=[]
            for f in fields:
                prefix=f.get('prefix'); suffix=f.get('suffix',''); field=f.get('field')
                req(isinstance(prefix,str) and prefix and isinstance(suffix,str) and field,'混合字段 prefix/suffix/field 无效')
                req(not any(x in prefix for x in '\r\n') and not any(x in suffix for x in '\r\n'),'单行字段不能跨行')
                line={'prefix':prefix,'suffix':suffix,'editable':field,'required':bool(f.get('required',True))}
                if f.get('type','text')=='date':
                    pattern=f.get('date_pattern',r'^\s*\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日\s*$')
                    re.compile(pattern); line['date_pattern']=pattern
                else:
                    n=f.get('max_length',100); req(type(n) is int and 1<=n<=1000,'混合文本最大长度无效'); line['max_length']=n
                lines.append(line)
            req(cell not in m['editable_cells'],'同一单元格不能同时配置普通单元格和混合文本授权')
            m['mixed_text_cell']=cell; m['a5_lines']=lines
        outputs.append(m)
        dest=out_dir/(re.sub(r'[^A-Za-z0-9_.-]+','_',name)+'.manifest.json')
        dest.write_text(json.dumps(m,ensure_ascii=False,indent=2),encoding='utf-8')
    wb.close()
    index={'schema_version':'1.0','source_file':source.name,'source_sha256':digest,
           'sheet_manifests':[{'sheet':m['sheet'],'manifest':re.sub(r'[^A-Za-z0-9_.-]+','_',m['sheet'])+'.manifest.json'} for m in outputs],
           'status':'COMPILED_REQUIRES_REVIEW','note':'每个工作表生成独立原生 Manifest；进入正式检测前必须复核授权范围。'}
    (out_dir/'index.json').write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding='utf-8')
    return index

def main():
    p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--config',required=True);p.add_argument('--output-dir',required=True);a=p.parse_args()
    config=json.loads(Path(a.config).read_text(encoding='utf-8'))
    print(json.dumps(compile_xlsx_multi(a.source,config,a.output_dir),ensure_ascii=False,indent=2))
if __name__=='__main__': main()
