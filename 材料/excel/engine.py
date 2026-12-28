from pathlib import Path
from zipfile import ZipFile
from collections import Counter
import argparse, hashlib, json, math, re, posixpath
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell

def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()

def color_sig(c):
    if c is None: return None
    return (c.type, c.rgb if c.type=='rgb' else None,
            c.indexed if c.type=='indexed' else None,
            c.theme if c.type=='theme' else None, round(c.tint or 0,4), bool(c.auto) if c.type=='auto' else None)

def font_sig(f):
    # family/scheme metadata is commonly rewritten by Excel/WPS and is not itself a visible style change.
    return {
      'name':f.name,'size':f.sz,'bold':f.bold,'italic':f.italic,'underline':f.u,
      'strike':f.strike,'vertAlign':f.vertAlign,'color':color_sig(f.color),
      'charset':f.charset,'outline':f.outline,'shadow':f.shadow,
      'condense':f.condense,'extend':f.extend
    }

def fill_sig(f):
    return {'type':f.fill_type,'fg':color_sig(f.fgColor),'bg':color_sig(f.bgColor),
            'pattern':f.patternType}

def side_sig(s):
    if s is None: return None
    return {'style':s.style,'color':color_sig(s.color)}

def border_sig(b):
    return {k:side_sig(getattr(b,k)) for k in
            ('left','right','top','bottom','diagonal','vertical','horizontal')}

def alignment_sig(a):
    return {k:getattr(a,k,None) for k in
            ('horizontal','vertical','textRotation','wrapText','shrinkToFit','indent',
             'relativeIndent','justifyLastLine','readingOrder')}

def style_sig(c):
    return {'font':font_sig(c.font),'fill':fill_sig(c.fill),'border':border_sig(c.border),
            'alignment':alignment_sig(c.alignment),'number_format':c.number_format,
            'protection':{'locked':c.protection.locked,'hidden':c.protection.hidden}}

def rel_targets(z, rels_name):
    if rels_name not in z.namelist(): return []
    import xml.etree.ElementTree as ET
    root=ET.fromstring(z.read(rels_name))
    out=[]
    for rel in root:
        if rel.attrib.get('TargetMode')=='External':
            out.append(rel.attrib.get('Target',''))
    return out

def external_basenames(path):
    with ZipFile(path) as z:
        names=[]
        for n in z.namelist():
            if n.startswith('xl/externalLinks/_rels/') and n.endswith('.rels'):
                names.extend(rel_targets(z,n))
        return sorted(posixpath.basename(x.replace('\\\\','/')) for x in names)

def media_hashes(path):
    with ZipFile(path) as z:
        return Counter(hashlib.sha256(z.read(n)).hexdigest()
                       for n in z.namelist()
                       if n.startswith('xl/media/') and not n.endswith('/'))

def drawing_anchors(path):
    import xml.etree.ElementTree as ET
    out=[]
    with ZipFile(path) as z:
        for n in z.namelist():
            if not (n.startswith('xl/drawings/drawing') and n.endswith('.xml')): continue
            root=ET.fromstring(z.read(n))
            ns={'xdr':'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing'}
            for anchor in list(root):
                frm=anchor.find('xdr:from',ns)
                if frm is None: continue
                col=int(frm.findtext('xdr:col',default='0',namespaces=ns))
                row=int(frm.findtext('xdr:row',default='0',namespaces=ns))
                out.append({'drawing':n,'cell':f'{col+1}:{row+1}','row':row+1,'col':col+1})
    return out

def package_feature_inventory(path):
    """Inventory non-cell OOXML features whose loss can be invisible to cell diffs."""
    prefixes={
      'comments':'xl/comments', 'threaded_comments':'xl/threadedComments',
      'vml':'xl/drawings/vmlDrawing', 'charts':'xl/charts/', 'pivot_tables':'xl/pivotTables/',
      'pivot_cache':'xl/pivotCache/', 'embeddings':'xl/embeddings/',
      'controls':'xl/activeX/', 'slicers':'xl/slicers/'
    }
    with ZipFile(path) as z:
        names=z.namelist()
        counts={k:sum(1 for n in names if n.startswith(prefix) and not n.endswith('/'))
                for k,prefix in prefixes.items()}
        # Drawing/image parts are deliberately excluded: image bytes and anchors are checked separately below.
        # Counting drawing XML + drawing rels here would double-count an authorized signature image.
        # VML contains legacy comments and controls; record only inventory here, not XML hashes.
        feature_parts=sorted(n for n in names if any(
            n.startswith(prefix) for key,prefix in prefixes.items() if key!='drawings'))
        return {'counts':counts,'parts':feature_parts}

def parse_a5(text, rules):
    if not isinstance(text,str): return False,[],['A5不是文本']
    lines=text.rstrip('\n').split('\n')
    if len(lines)!=len(rules): return False,[],[f'A5应为{len(rules)}行，实际{len(lines)}行']
    values=[]; errors=[]
    for i,(line,rule) in enumerate(zip(lines,rules),start=1):
        prefix=rule['prefix']
        if not line.startswith(prefix):
            errors.append(f'A5第{i}行固定前缀被修改：应以“{prefix}”开头')
            continue
        if 'suffix' in rule:
            suffix=rule['suffix']
            if not line.endswith(suffix):
                errors.append(f'A5第{i}行固定后缀被修改：应以“{suffix}”结尾')
                continue
            value=line[len(prefix):len(line)-len(suffix)]
            if len(value)>rule.get('max_length',9999):
                errors.append(f'A5第{i}行填写内容过长')
            if rule.get('required') and not value.strip():
                errors.append(f'A5第{i}行填写内容不能为空')
            values.append({'line':i,'field':rule['editable'],'value':value.strip()})
        else:
            m=re.fullmatch(rule['date_pattern'],line[len(prefix):])
            if not m:
                errors.append(f'A5第{i}行日期格式不符合要求')
            else:
                y,mo,d=map(int,m.groups())
                import datetime
                try: datetime.date(y,mo,d)
                except ValueError: errors.append(f'A5第{i}行日期不是有效日期')
                values.append({'line':i,'field':rule['editable'],'value':line[len(prefix):]})
    return not errors,values,errors

def evaluate(original,candidate,manifest_path):
    m=json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    findings=[]
    def add(rule,severity,location=None,before=None,after=None,message=None):
        findings.append({'rule_id':rule,'severity':severity,'location':location,
                         'before':before,'after':after,'message':message})
    if sha(original)!=m['source_sha256']:
        raise ValueError('原始模板 SHA-256 不匹配，拒绝使用错误基准。')
    candidate_hash=sha(candidate)
    if candidate_hash==m['source_sha256']:
        return {'status':'no_configured_rule_violation','source_sha256':m['source_sha256'],
                'candidate_sha256':candidate_hash,'findings':[],
                'summary':{'critical':0,'manual_review':0,'review':0},
                'note':'候选文件与原始模板字节级完全一致，未发生文件变化。'}
    a=load_workbook(original,data_only=False,keep_links=True)
    b=load_workbook(candidate,data_only=False,keep_links=True)
    av=load_workbook(original,data_only=True,keep_links=True)
    bv=load_workbook(candidate,data_only=True,keep_links=True)
    if a.sheetnames!=b.sheetnames:
        add('SHEET_NAMES_CHANGED','critical',before=a.sheetnames,after=b.sheetnames)
    sheet=m['sheet']
    if sheet not in a or sheet not in b:
        add('TARGET_SHEET_MISSING','critical',after=b.sheetnames)
        return {'status':'critical','findings':findings}
    s,t=a[sheet],b[sheet]
    rules=m['editable_cells']
    editable=set(rules)
    a5=m['mixed_text_cell']
    # Structural sheet properties
    checks=[
      ('SHEET_STATE_CHANGED',s.sheet_state,t.sheet_state),
      ('MERGED_RANGES_CHANGED',sorted(map(str,s.merged_cells.ranges)),sorted(map(str,t.merged_cells.ranges))),
      ('PRINT_AREA_CHANGED',str(s.print_area),str(t.print_area)),
      ('PAGE_SETUP_CHANGED',(s.page_setup.orientation,s.page_setup.paperSize,s.page_setup.scale,
                             s.page_setup.fitToWidth,s.page_setup.fitToHeight),
                            (t.page_setup.orientation,t.page_setup.paperSize,t.page_setup.scale,
                             t.page_setup.fitToWidth,t.page_setup.fitToHeight)),
    ]
    for rule,x,y in checks:
        if x!=y: add(rule,'critical',before=x,after=y)
    # Values and styles in original used range.
    for row in range(1,s.max_row+1):
        for col in range(1,s.max_column+1):
            old=s.cell(row,col); new=t.cell(row,col); loc=old.coordinate
            if isinstance(old,MergedCell): continue
            if loc==a5:
                # An unchanged signing block is part of the source template, not a newly
                # supplied signature. Only create a human-review finding when its content
                # actually changes and the fixed labels/format validate.
                if old.value != new.value:
                    ok,values,errs=parse_a5(new.value,m['a5_lines'])
                    if not ok:
                        for err in errs: add('A5_FIXED_TEXT_OR_VALUE_INVALID','critical',loc,old.value,new.value,err)
                    else:
                        add('A5_SIGNING_BLOCK_FILLED','manual_review',loc,old.value,values,
                            '签章区文字结构符合规则；签字真实性、公章真实性及授权关系需要人工核验。')
            elif loc in editable:
                rule=rules[loc]; val=new.value
                if rule.get('required') and (val is None or str(val).strip()=='') and val != old.value:
                    add('EDITABLE_CELL_REQUIRED','critical',loc,old.value,val)
                if rule['type']=='text':
                    if new.data_type=='f' or not isinstance(val,str) or len(val)>rule.get('max_length',9999):
                        add('EDITABLE_TEXT_INVALID','critical',loc,old.value,val)
                elif rule['type']=='number':
                    if isinstance(val,bool) or not isinstance(val,(int,float)) or not rule['min']<=val<=rule['max']:
                        add('EDITABLE_NUMBER_OUT_OF_RANGE','critical',loc,old.value,val)
            else:
                if (old.data_type,old.value)!=(new.data_type,new.value):
                    sev='critical'
                    kind='FORMULA_CHANGED' if old.data_type=='f' or new.data_type=='f' else 'PROTECTED_CELL_VALUE_CHANGED'
                    add(kind,sev,loc,old.value,new.value)
            # Content permissions never imply style permission.
            if style_sig(old)!=style_sig(new):
                add('CELL_STYLE_CHANGED','critical',loc,style_sig(old),style_sig(new),
                    '单元格格式变化；允许填写内容不代表允许修改格式。')
    # Formula definitions and cached results.
    for loc,formula in m['protected_formulas'].items():
        if t[loc].value!=formula:
            add('PROTECTED_FORMULA_MISMATCH','critical',loc,formula,t[loc].value)
    for loc,check in m.get('formula_checks',{}).items():
        vals=[bv[sheet][x].value for x in check['cells']]
        try:
            if check['operation']=='round_multiply':
                expected=round(float(vals[0])*float(vals[1]),check.get('digits',2))
            elif check['operation']=='multiply_tax':
                expected=float(vals[0])*(1+float(vals[1]))
            else: continue
            cached=bv[sheet][loc].value
            if cached is None or not math.isclose(float(cached),expected,rel_tol=1e-10,abs_tol=0.005):
                add('FORMULA_CACHED_RESULT_MISMATCH','critical',loc,expected,cached)
        except Exception as e:
            add('FORMULA_RESULT_UNVERIFIABLE','info',loc,check,str(e), '公式缓存结果不可由当前解析器验证；需由 Excel/WPS 重新计算后复核。')
    # Row heights: report meaningful changes; minor column width serialization noise is tolerated.
    tol=m['tolerances']
    for idx in range(1,s.max_row+1):
        x=s.row_dimensions[idx].height; y=t.row_dimensions[idx].height
        if x is not None and y is not None and abs(x-y)>tol['row_height']:
            sev='review' if idx==5 else 'critical'
            add('ROW_HEIGHT_CHANGED',sev,str(idx),x,y)
    for col in 'ABCDEFGHIJK':
        x=s.column_dimensions[col].width; y=t.column_dimensions[col].width
        if x is not None and y is not None and abs(x-y)>tol['column_width']:
            add('COLUMN_WIDTH_CHANGED','critical',col,x,y)
    # Workbook-wide external links: same linked workbook basename but changed path -> review.
    exa,exb=external_basenames(original),external_basenames(candidate)
    if exa!=exb:
        add('EXTERNAL_LINK_TARGET_CHANGED','critical',None,exa,exb)
    # Existing external-link refresh errors are reported even when inherited from the source template.
    with ZipFile(candidate) as zc:
        refresh_errors=[]
        for n in zc.namelist():
            if n.startswith('xl/externalLinks/') and n.endswith('.xml') and '/_rels/' not in n:
                import xml.etree.ElementTree as ET
                root=ET.fromstring(zc.read(n))
                for node in root.iter():
                    if node.attrib.get('refreshError') in ('1','true'):
                        refresh_errors.append(n)
        if refresh_errors:
            add('EXTERNAL_LINK_REFRESH_ERROR_PRESENT','info',None,None,sorted(set(refresh_errors)),
                '原始/候选工作簿包含外部链接刷新错误标记；不应擅自删除链接，需确认该外部引用是否仍有业务用途。')
    if exa==exb and exa:
        # Check exact target strings to report path rewrite separately.
        if exa==exb:
            with ZipFile(original) as zo, ZipFile(candidate) as zc:
                def raw_targets(z):
                    out=[]
                    for n in z.namelist():
                        if n.startswith('xl/externalLinks/_rels/') and n.endswith('.rels'):
                            out+=rel_targets(z,n)
                    return sorted(out)
                ra,rb=raw_targets(zo),raw_targets(zc)
            if ra!=rb:
                add('EXTERNAL_LINK_PATH_REWRITTEN','review',None,ra,rb,
                    '链接文件名相同但绝对路径被重写；请确认不需要刷新外部数据。')
    # Images: preserve existing watermark; allow new picture only in the signature row but require human verification.
    ha,hb=media_hashes(original),media_hashes(candidate)
    removed=ha-hb; added=hb-ha
    if removed:
        add('ORIGINAL_IMAGE_REMOVED','critical',None,list(removed.elements()),None)
    if added:
        anchors=drawing_anchors(candidate)
        new_rows=[x['row'] for x in anchors]
        if new_rows and all(r in m['image_policy']['allowed_anchor_rows'] for r in new_rows):
            add('SIGNATURE_IMAGE_ADDED','manual_review',None,None,
                {'hashes':list(added.elements()),'anchors':anchors},
                '新增图片位于签章行；需要人工核验签字/印章真实性和位置。')
        else:
            add('IMAGE_ADDED_OUTSIDE_AUTHORIZED_AREA','critical',None,None,
                {'hashes':list(added.elements()),'anchors':anchors})
    inv_a=package_feature_inventory(original); inv_b=package_feature_inventory(candidate)
    if inv_a['counts']!=inv_b['counts']:
        add('OOXML_FEATURE_INVENTORY_CHANGED','critical',None,inv_a['counts'],inv_b['counts'],
            '工作簿批注、图表、数据透视、嵌入对象或控件等非单元格部件数量发生变化。')
    # Exact part-name differences are diagnostic only; Office may renumber package parts.
    if inv_a['parts']!=inv_b['parts']:
        add('OOXML_FEATURE_PARTS_REVIEW','review',None,inv_a['parts'],inv_b['parts'],
            '非单元格 OOXML 部件清单发生变化；可能是重编号，也可能是对象增删，请人工核验。')
    status='critical' if any(x['severity']=='critical' for x in findings) else (
        'review_required' if findings else 'no_configured_rule_violation')
    return {'status':status,'source_sha256':m['source_sha256'],
            'candidate_sha256':sha(candidate),'findings':findings,
            'summary':{sev:sum(1 for f in findings if f['severity']==sev)
                       for sev in ('critical','manual_review','review')}}

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--original',required=True);p.add_argument('--candidate',required=True)
    p.add_argument('--manifest',required=True);p.add_argument('--output',required=True)
    args=p.parse_args()
    result=evaluate(args.original,args.candidate,args.manifest)
    Path(args.output).write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
