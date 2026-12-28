from pathlib import Path
from zipfile import ZipFile
from lxml import etree
from difflib import SequenceMatcher
import json, re, hashlib, argparse

WNS='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
NS={'w':WNS}; W='{%s}'%WNS

def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()

def _attrs_signature(element):
    if element is None: return {}
    props={}
    for child in element:
        name=etree.QName(child).localname
        attrs={etree.QName(k).localname:v for k,v in sorted(child.attrib.items())}
        props[name]=attrs or True
    return props

def _merge_props(base, overlay):
    out=dict(base)
    for key,value in overlay.items():
        # Word toggle properties can explicitly turn a property off with w:val="0".
        out[key]=value
    return out

def _load_style_context(doc_root, zip_file):
    styles={}
    defaults={}
    if 'word/styles.xml' in zip_file.namelist():
        st=etree.fromstring(zip_file.read('word/styles.xml'),
                            parser=etree.XMLParser(resolve_entities=False,no_network=True))
        dr=st.find('.//w:docDefaults/w:rPrDefault/w:rPr',NS)
        defaults=_attrs_signature(dr)
        pdr=st.find('.//w:docDefaults/w:pPrDefault/w:pPr',NS)
        styles['__doc_defaults_pPr__']=etree.tostring(pdr,method='c14n').decode('utf-8') if pdr is not None else ''
        default_para=None; default_char=None
        for style in st.xpath('./w:style',namespaces=NS):
            sid=style.get(W+'styleId')
            if not sid: continue
            based=style.find('./w:basedOn',NS)
            ppr=style.find('./w:pPr',NS)
            rpr=style.find('./w:rPr',NS)
            if style.get(W+'default') in ('1','true'):
                if style.get(W+'type')=='paragraph': default_para=sid
                if style.get(W+'type')=='character': default_char=sid
            styles[sid]={
                'type':style.get(W+'type'),
                'basedOn':based.get(W+'val') if based is not None else None,
                'rPr':_attrs_signature(rpr),
                'pPr':etree.tostring(ppr,method='c14n').decode('utf-8') if ppr is not None else ''
            }
    styles['__default_paragraph_style__']=default_para
    styles['__default_character_style__']=default_char
    return styles,defaults

def _style_chain_props(style_id,styles,seen=None):
    if not style_id or style_id not in styles: return {}
    seen=set() if seen is None else seen
    if style_id in seen: return {}
    seen.add(style_id)
    item=styles[style_id]
    base=_style_chain_props(item.get('basedOn'),styles,seen)
    return _merge_props(base,item.get('rPr',{}))

def _paragraph_style_id(paragraph,styles):
    node=paragraph.find('./w:pPr/w:pStyle',NS)
    return node.get(W+'val') if node is not None else styles.get('__default_paragraph_style__')

def _run_style_id(run,styles):
    node=run.find('./w:rPr/w:rStyle',NS)
    return node.get(W+'val') if node is not None else styles.get('__default_character_style__')

def _style_chain_ppr(style_id,styles,seen=None):
    if not style_id or style_id not in styles: return []
    seen=set() if seen is None else seen
    if style_id in seen: return []
    seen.add(style_id)
    item=styles[style_id]
    return _style_chain_ppr(item.get('basedOn'),styles,seen)+([item.get('pPr','')] if item.get('pPr') else [])

def _paragraph_layout_signature(paragraph,styles):
    pieces=[styles.get('__doc_defaults_pPr__','')]
    pieces.extend(_style_chain_ppr(_paragraph_style_id(paragraph,styles),styles))
    direct=paragraph.find('./w:pPr',NS)
    if direct is not None: pieces.append(etree.tostring(direct,method='c14n').decode('utf-8'))
    raw=''.join(pieces)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16] if raw else None

def _run_format_signature(run,paragraph,styles,defaults):
    effective=dict(defaults)
    effective=_merge_props(effective,_style_chain_props(_paragraph_style_id(paragraph,styles),styles))
    effective=_merge_props(effective,_style_chain_props(_run_style_id(run,styles),styles))
    effective=_merge_props(effective,_attrs_signature(run.find('./w:rPr',NS)))
    raw=json.dumps(effective,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]

def _run_format_map(container,styles=None,defaults=None):
    styles=styles or {}; defaults=defaults or {}
    chars=[]; signatures=[]
    paragraphs=container.xpath('.//w:p',namespaces=NS)
    if getattr(container,'tag',None)==W+'p':
        paragraphs=[container]+paragraphs
    for paragraph in paragraphs:
        for run in paragraph.xpath('.//w:r',namespaces=NS):
            sig=_run_format_signature(run,paragraph,styles,defaults)
            txt=''.join(run.xpath('.//w:t/text()',namespaces=NS))
            if txt:
                chars.extend(list(txt)); signatures.extend([sig]*len(txt))
    return ''.join(chars), signatures

def _format_change_ranges(source_text,source_map,candidate_text,candidate_map):
    # Compare formatting only for characters that remain textually identical.
    if len(source_text)!=len(source_map) or len(candidate_text)!=len(candidate_map):
        return []
    sm=SequenceMatcher(None,source_text,candidate_text,autojunk=False)
    changed=[]
    for tag,i1,i2,j1,j2 in sm.get_opcodes():
        if tag!='equal': continue
        for offset in range(i2-i1):
            if source_map[i1+offset]!=candidate_map[j1+offset]:
                changed.append((i1+offset,j1+offset,source_text[i1+offset]))
    if not changed: return []
    ranges=[]
    for si,ci,ch in changed:
        if ranges and ranges[-1]['source_end']==si and ranges[-1]['candidate_end']==ci:
            ranges[-1]['source_end']=si+1; ranges[-1]['candidate_end']=ci+1
            ranges[-1]['text']+=ch
        else:
            ranges.append({'source_start':si,'source_end':si+1,
                           'candidate_start':ci,'candidate_end':ci+1,'text':ch})
    return ranges

def _cell_direct_text(tc):
    # Read direct cell paragraphs only; nested table text is captured separately.
    parts=[]
    for child in tc:
        if child.tag==W+'p':
            parts.append(''.join(child.xpath('.//w:t/text()',namespaces=NS)))
    return ''.join(parts)

def _nested_table_summaries(tc):
    summaries=[]
    for nt in tc.xpath('./w:tbl | ./w:sdt/w:sdtContent/w:tbl',namespaces=NS):
        texts=[]
        for cell in nt.xpath('.//w:tr/w:tc',namespaces=NS):
            texts.append(''.join(cell.xpath('./w:p//w:t/text()',namespaces=NS)))
        summaries.append({'text':' | '.join(texts),
                          'signature':hashlib.sha256(etree.tostring(nt,method='c14n')).hexdigest()[:16]})
    return summaries

def _cell_signatures(tc):
    tcpr=tc.find('./w:tcPr',NS)
    structural=[]
    style=[]
    if tcpr is not None:
        for child in tcpr:
            if child.tag in (W+'gridSpan',W+'vMerge'):
                structural.append(etree.tostring(child,encoding='unicode'))
            else:
                style.append(etree.tostring(child,encoding='unicode'))
    ppr=''.join(etree.tostring(x,encoding='unicode') for x in tc.xpath('./w:p/w:pPr',namespaces=NS))
    rpr=''.join(etree.tostring(x,encoding='unicode') for x in tc.xpath('./w:p//w:rPr',namespaces=NS))
    style_sig=hashlib.sha256((''.join(style)+ppr+rpr).encode('utf-8')).hexdigest()[:16]
    structure_sig=hashlib.sha256(''.join(structural).encode('utf-8')).hexdigest()[:16]
    return style_sig,structure_sig

def read_blocks(path):
    with ZipFile(path) as z:
        root=etree.fromstring(z.read('word/document.xml'),parser=etree.XMLParser(resolve_entities=False,no_network=True))
        styles,defaults=_load_style_context(root,z)
    body=root.find('.//w:body',NS); out=[]
    for idx,node in enumerate(body):
        if node.tag==W+'sectPr': continue
        if node.tag==W+'p':
            text=''.join(node.xpath('.//w:t/text()',namespaces=NS))
            style_nodes=node.xpath('.//w:rPr | ./w:pPr',namespaces=NS)
            style_raw=''.join(etree.tostring(x,encoding='unicode') for x in style_nodes)
            style_sig=hashlib.sha256(style_raw.encode('utf-8')).hexdigest()[:16] if style_raw else None
            run_text,run_map=_run_format_map(node,styles,defaults)
            out.append({'kind':'paragraph','index':idx,'text':text,'normalized':re.sub(r'\\s+',' ',text).strip(),
                        'style_signature':style_sig,'layout_signature':_paragraph_layout_signature(node,styles),
                        'run_format_map':run_map if run_text==text else []})
        elif node.tag==W+'tbl':
            rows=[]
            for tr in node.xpath('./w:tr',namespaces=NS):
                row=[]
                trpr=tr.find('./w:trPr',NS)
                row_props={}
                if trpr is not None:
                    for prop in ('gridBefore','gridAfter'):
                        found=trpr.find('./w:'+prop,NS)
                        if found is not None: row_props[prop]=found.get(W+'val','1')
                for tc in tr.xpath('./w:tc',namespaces=NS):
                    text=_cell_direct_text(tc)
                    style_sig,structure_sig=_cell_signatures(tc)
                    nested=_nested_table_summaries(tc)
                    run_text,run_map=_run_format_map(tc,styles,defaults)
                    row.append({'text':text,'style_signature':style_sig,
                                'structure_signature':structure_sig,'nested_tables':nested,
                                'run_format_map':run_map if run_text==text else []})
                rows.append({'cells':row,'row_properties':row_props})
            flat=' | '.join(' / '.join(c['text'] for c in r['cells']) for r in rows)
            out.append({'kind':'table','index':idx,'rows':rows,'text':flat,'normalized':re.sub(r'\\s+',' ',flat).strip()})
    return out

def find_boundary(blocks,start_re,end_re):
    starts=[i for i,b in enumerate(blocks) if b['kind']=='paragraph' and re.search(start_re,b['text'])]
    if len(starts)!=1:
        raise ValueError(f'起始锚点必须唯一，实际命中 {len(starts)} 个')
    s=starts[0]
    ends=[i for i in range(s+1,len(blocks)) if blocks[i]['kind']=='paragraph' and re.search(end_re,blocks[i]['text'])]
    if len(ends)!=1:
        raise ValueError(f'结束锚点必须唯一，实际命中 {len(ends)} 个')
    return s,ends[0]+1

def align(a,b):
    av=[x['kind']+'|'+x['normalized'] for x in a]
    bv=[x['kind']+'|'+x['normalized'] for x in b]
    sm=SequenceMatcher(None,av,bv,autojunk=False); out=[]
    for tag,i1,i2,j1,j2 in sm.get_opcodes():
        if tag=='equal':
            out.extend((i,j,'equal') for i,j in zip(range(i1,i2),range(j1,j2)))
        elif tag=='replace':
            oi=list(range(i1,i2)); nj=list(range(j1,j2))
            if len(oi)==len(nj) and all(a[i]['kind']==b[j]['kind'] for i,j in zip(oi,nj)):
                out.extend((i,j,'replace') for i,j in zip(oi,nj))
            elif len(oi)==len(nj)==1 and a[oi[0]]['kind']==b[nj[0]]['kind']:
                out.append((oi[0],nj[0],'replace'))
            else:
                out.extend((i,None,'delete') for i in oi);out.extend((None,j,'insert') for j in nj)
        elif tag=='delete':out.extend((i,None,'delete') for i in range(i1,i2))
        elif tag=='insert':out.extend((None,j,'insert') for j in range(j1,j2))
    return out

def slot_pattern(text,slots):
    # Slots are exact original substrings, all occurrences must be unambiguous.
    spans=[]; cursor=0
    for slot in slots:
        token=slot['text']
        pos=text.find(token,cursor)
        if pos<0 or text.find(token,pos+len(token))>=0:
            raise ValueError(f'填写占位符无法唯一定位：{token}')
        spans.append((pos,pos+len(token),slot.get('candidate_regex',r'.{1,120}?')));cursor=pos+len(token)
    parts=[];cursor=0
    for a,b,slot_regex in spans:
        parts.append(re.escape(text[cursor:a]))
        parts.append(slot_regex)
        cursor=b
    parts.append(re.escape(text[cursor:]))
    return re.compile('^' + ''.join(parts) + '$',re.S)

def table_anchor_matches(table, anchor_regex):
    if not table.get('rows'):
        return False
    header=' | '.join(c['text'] for c in table['rows'][0]['cells'])
    return bool(re.search(anchor_regex,header))

def check_manifest_table(source_table,candidate_table,rule,table_number):
    findings=[]
    rows_a=source_table['rows']; rows_b=candidate_table['rows']
    key_col=rule['business_key_column']
    protected=set(rule.get('protected_columns',[]))
    editable=set(rule.get('editable_columns',[]))
    if not rows_a or not rows_b:
        return [{'rule_id':'TABLE_STRUCTURE_EMPTY','severity':'critical','location':{'table':table_number}}]
    header_a=[c['text'] for c in rows_a[0]['cells']]
    header_b=[c['text'] for c in rows_b[0]['cells']]
    if header_a!=header_b:
        findings.append({'rule_id':'TABLE_HEADER_CHANGED','severity':'critical',
                         'location':{'table':table_number,'row':1},
                         'before':header_a,'after':header_b})
    if len(rows_a[0]['cells'])==len(rows_b[0]['cells']):
        for col,(ca,cb) in enumerate(zip(rows_a[0]['cells'],rows_b[0]['cells']),start=1):
            if ca['structure_signature']!=cb['structure_signature']:
                findings.append({'rule_id':'TABLE_HEADER_MERGE_STRUCTURE_CHANGED','severity':'critical',
                    'location':{'table':table_number,'row':1,'column':col},
                    'before_structure':ca['structure_signature'],'after_structure':cb['structure_signature']})
            if ca['style_signature']!=cb['style_signature']:
                findings.append({'rule_id':'TABLE_HEADER_STYLE_CHANGED','severity':'critical',
                    'location':{'table':table_number,'row':1,'column':col},
                    'before_style':ca['style_signature'],'after_style':cb['style_signature']})
    if len(rows_a[0]['cells'])!=len(rows_b[0]['cells']):
        findings.append({'rule_id':'TABLE_COLUMN_COUNT_CHANGED','severity':'critical',
                         'location':{'table':table_number},
                         'before':len(rows_a[0]['cells']),'after':len(rows_b[0]['cells'])})
        return findings

    def index_rows(rows, side):
        index={}; duplicates=[]
        for row_no,rowobj in enumerate(rows[1:],start=2):
            row=rowobj['cells']
            if key_col>=len(row):
                duplicates.append((row_no,'<missing-key-column>'));continue
            key=row[key_col]['text'].strip()
            if not key:
                if any(c['text'].strip() for c in row):
                    duplicates.append((row_no,'<blank-key>'))
                continue
            if key in index: duplicates.append((row_no,key))
            else:index[key]=(row_no,rowobj)
        for row_no,key in duplicates:
            findings.append({'rule_id':'TABLE_DUPLICATE_OR_BLANK_KEY','severity':'critical',
                'location':{'table':table_number,'side':side,'row':row_no},'business_key':key})
        return index
    ia=index_rows(rows_a,'source'); ib=index_rows(rows_b,'candidate')
    if any(x['rule_id']=='TABLE_DUPLICATE_OR_BLANK_KEY' for x in findings): return findings
    common_source_order=[k for k in ia if k in ib]
    common_candidate_order=[k for k in ib if k in ia]
    if common_source_order!=common_candidate_order:
        findings.append({'rule_id':'TABLE_ROW_ORDER_CHANGED','severity':'review',
            'location':{'table':table_number},
            'before_order':common_source_order,'after_order':common_candidate_order})

    cell_rules=rule.get('cell_text_rules',[])
    for key,(row_no,rowobj) in ia.items():
        if key not in ib:
            findings.append({'rule_id':'TABLE_SOURCE_ROW_DELETED','severity':'critical',
                'location':{'table':table_number,'source_row':row_no},'business_key':key})
            continue
        new_no,newobj=ib[key]
        row=rowobj['cells']; newrow=newobj['cells']
        source_has_merge=any(c['structure_signature']!='e3b0c44298fc1c14' for c in row)
        candidate_has_merge=any(c['structure_signature']!='e3b0c44298fc1c14' for c in newrow)
        if source_has_merge or candidate_has_merge:
            findings.append({'rule_id':'TABLE_COMPLEX_MERGE_REQUIRES_REVIEW','severity':'review',
                'location':{'table':table_number,'business_key':key,'source_row':row_no,'candidate_row':new_no},
                'source_physical_cells':len(row),'candidate_physical_cells':len(newrow),
                'note':'该行存在跨行/跨列合并或物理单元格数与表头网格不同，当前版本不自动放行。'})
        if len(row)!=len(newrow):
            findings.append({'rule_id':'TABLE_ROW_COLUMN_COUNT_CHANGED','severity':'critical',
                'location':{'table':table_number,'source_row':row_no,'candidate_row':new_no},
                'business_key':key,'before':len(row),'after':len(newrow)})
        if rowobj['row_properties']!=newobj['row_properties']:
            findings.append({'rule_id':'TABLE_ROW_GRID_STRUCTURE_CHANGED','severity':'critical',
                'location':{'table':table_number,'business_key':key,'source_row':row_no,'candidate_row':new_no},
                'before':rowobj['row_properties'],'after':newobj['row_properties']})
        for col in range(min(len(row),len(newrow))):
            ca,cb=row[col],newrow[col]
            loc={'table':table_number,'business_key':key,'source_row':row_no,
                 'candidate_row':new_no,'column':col+1}
            fmt_ranges=_format_change_ranges(ca['text'],ca.get('run_format_map',[]),
                                             cb['text'],cb.get('run_format_map',[]))
            if fmt_ranges:
                findings.append({'rule_id':'TABLE_CELL_RUN_FORMAT_CHANGED','severity':'critical',
                    'location':loc,'changed_ranges':fmt_ranges})
            # Grid span / vertical merge are structural, not ordinary styling.
            if ca['structure_signature']!=cb['structure_signature']:
                findings.append({'rule_id':'TABLE_CELL_MERGE_STRUCTURE_CHANGED','severity':'critical',
                    'location':loc,'before_structure':ca['structure_signature'],
                    'after_structure':cb['structure_signature']})
            # Nested tables must remain structurally/textually identical unless separately modeled.
            if ca['nested_tables']!=cb['nested_tables']:
                findings.append({'rule_id':'TABLE_NESTED_TABLE_CHANGED','severity':'critical',
                    'location':loc,'before_nested':ca['nested_tables'],'after_nested':cb['nested_tables']})
            if col in protected:
                if ca['text']!=cb['text']:
                    findings.append({'rule_id':'TABLE_PROTECTED_CELL_CHANGED','severity':'critical',
                        'location':loc,'before':ca['text'],'after':cb['text']})
                if ca['style_signature']!=cb['style_signature']:
                    findings.append({'rule_id':'TABLE_PROTECTED_CELL_STYLE_CHANGED','severity':'critical',
                        'location':loc,'before_style':ca['style_signature'],'after_style':cb['style_signature']})
            if col in editable and ca['style_signature']!=cb['style_signature']:
                findings.append({'rule_id':'TABLE_EDITABLE_CELL_STYLE_CHANGED','severity':'critical',
                    'location':loc,'before_style':ca['style_signature'],'after_style':cb['style_signature']})
            # Mixed fixed-label / editable-value policy, e.g. source "委托人：" -> candidate "委托人：张三".
            for crule in cell_rules:
                if crule.get('business_key')!=key or int(crule.get('column',-1))!=col:
                    continue
                prefix=crule.get('protected_prefix')
                if prefix is not None:
                    rx=re.compile(r'^'+re.escape(prefix)+crule.get('editable_suffix_regex',r'.{0,120}')+r'$',
                                  re.S)
                    if not rx.fullmatch(cb['text']):
                        findings.append({'rule_id':'TABLE_CELL_FIXED_LABEL_CHANGED','severity':'critical',
                            'location':loc,'protected_prefix':prefix,'before':ca['text'],'after':cb['text']})
                slots=crule.get('slots')
                if slots:
                    try: allowed=bool(slot_pattern(ca['text'],slots).fullmatch(cb['text']))
                    except ValueError: allowed=False
                    if not allowed:
                        findings.append({'rule_id':'TABLE_CELL_TEXT_SLOT_CHANGED','severity':'critical',
                            'location':loc,'before':ca['text'],'after':cb['text']})
    for key,(row_no,rowobj) in ib.items():
        if key not in ia:
            findings.append({'rule_id':'TABLE_NEW_ROW_REVIEW','severity':'review',
                'location':{'table':table_number,'candidate_row':row_no},
                'business_key':key,'after':[c['text'] for c in rowobj['cells']]})
    return findings

def _part_text_and_run_map(xml_bytes,styles,defaults):
    root=etree.fromstring(xml_bytes,parser=etree.XMLParser(resolve_entities=False,no_network=True))
    text=''.join(root.xpath('.//w:t/text()',namespaces=NS))
    fields=root.xpath('.//w:instrText/text() | .//w:fldSimple/@w:instr',namespaces=NS)
    run_text,run_map=_run_format_map(root,styles,defaults)
    return text,run_map if run_text==text else [],fields

def _rels_map(z, rels_path):
    if rels_path not in z.namelist(): return {}
    root=etree.fromstring(z.read(rels_path))
    out={}
    for rel in root:
        rid=rel.get('Id'); target=rel.get('Target'); typ=rel.get('Type','')
        if rid and target:
            if target.startswith('/'): full=target.lstrip('/')
            else:
                base=rels_path.rsplit('/_rels/',1)[0]
                full=str(Path(base)/target).replace('\\\\','/')
            out[rid]=(full,typ)
    return out

def _part_media_hashes(z,part_name):
    rels_path=str(Path(part_name).parent/'_rels'/(Path(part_name).name+'.rels'))
    rels=_rels_map(z,rels_path)
    root=etree.fromstring(z.read(part_name),parser=etree.XMLParser(resolve_entities=False,no_network=True))
    hashes=[]
    for blip in root.xpath('.//a:blip',namespaces={'a':'http://schemas.openxmlformats.org/drawingml/2006/main'}):
        rid=blip.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
        if rid in rels:
            target=rels[rid][0]
            if target in z.namelist():
                hashes.append(hashlib.sha256(z.read(target)).hexdigest())
    return sorted(hashes)

def _image_placements(z):
    """Return stable image placement signatures (part, relationship target hash, geometry)."""
    out=[]
    wpns={'wp':'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing',
          'a':'http://schemas.openxmlformats.org/drawingml/2006/main',
          'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
    for part in sorted(n for n in z.namelist() if n.startswith('word/') and n.endswith('.xml') and '/_rels/' not in n):
        try: root=etree.fromstring(z.read(part),parser=etree.XMLParser(resolve_entities=False,no_network=True))
        except Exception: continue
        rels_path=str(Path(part).parent/'_rels'/(Path(part).name+'.rels'))
        rels=_rels_map(z,rels_path)
        for node in root.xpath('.//wp:anchor | .//wp:inline',namespaces=wpns):
            blips=node.xpath('.//a:blip',namespaces=wpns)
            hashes=[]
            for blip in blips:
                rid=blip.get('{%s}embed'%wpns['r'])
                if rid in rels and rels[rid][0] in z.namelist():
                    hashes.append(hashlib.sha256(z.read(rels[rid][0])).hexdigest())
            pos={}
            for tag in ('simplePos','positionH','positionV','extent','wrapSquare','wrapTight'):
                els=node.xpath('./wp:'+tag,namespaces=wpns)
                if els: pos[tag]=etree.tostring(els[0],method='c14n').decode('utf-8')
            out.append({'part':part,'images':sorted(hashes),'geometry':pos,
                        'kind':etree.QName(node).localname})
    return sorted(out,key=lambda x:json.dumps(x,sort_keys=True))

def compare_document_parts(source,candidate,manifest):
    findings=[]
    with ZipFile(source) as zs, ZipFile(candidate) as zc:
        src_styles,src_defaults=_load_style_context(None,zs)
        can_styles,can_defaults=_load_style_context(None,zc)
        part_patterns=manifest.get('protected_parts',{})
        for part_type in ('header','footer'):
            if not part_patterns.get(part_type,True): continue
            src_parts=sorted(x for x in zs.namelist() if re.fullmatch('word/'+part_type+r'\d+\.xml',x))
            can_parts=sorted(x for x in zc.namelist() if re.fullmatch('word/'+part_type+r'\d+\.xml',x))
            src_data=[]; can_data=[]
            for name in src_parts:
                text,fmt,fields=_part_text_and_run_map(zs.read(name),src_styles,src_defaults)
                src_data.append({'text':text,'format':fmt,'fields':fields,'images':_part_media_hashes(zs,name)})
            for name in can_parts:
                text,fmt,fields=_part_text_and_run_map(zc.read(name),can_styles,can_defaults)
                can_data.append({'text':text,'format':fmt,'fields':fields,'images':_part_media_hashes(zc,name)})
            if src_data!=can_data:
                findings.append({'rule_id':f'{part_type.upper()}_CONTENT_OR_FORMAT_CHANGED',
                    'severity':'critical','before_count':len(src_data),'after_count':len(can_data),
                    'note':f'{part_type}文字、直接/继承格式或关联图片发生变化。'})
        if part_patterns.get('images',True):
            source_placements=_image_placements(zs)
            candidate_placements=_image_placements(zc)
            if source_placements!=candidate_placements:
                findings.append({'rule_id':'DOCUMENT_IMAGE_PLACEMENT_CHANGED','severity':'critical',
                    'before_placements':source_placements,'after_placements':candidate_placements,
                    'note':'Word 图片锚点类型、所在部件或定位/尺寸信息发生变化。'})
            def all_image_hashes(z):
                return sorted(hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()
                               if n.startswith('word/media/') and not n.endswith('/'))
            sh=all_image_hashes(zs); ch=all_image_hashes(zc)
            if sh!=ch:
                findings.append({'rule_id':'DOCUMENT_IMAGE_SET_CHANGED','severity':'critical',
                    'before_image_hashes':sh,'after_image_hashes':ch,
                    'note':'Word 文档内图片二进制集合发生变化；替换、删除或新增均会触发。'})
    return findings

def evaluate(source,candidate,manifest_path):
    m=json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    if digest(source)!=m['source_sha256']:
        raise ValueError('原始文件 SHA-256 与 Manifest 不一致，拒绝使用错误基准')
    src=read_blocks(source); cand=read_blocks(candidate)
    s,e=find_boundary(src,m['boundary']['start_regex'],m['boundary']['end_regex'])
    # Candidate boundary anchors must also be unique; no fixed block-count assumption.
    cs,ce=find_boundary(cand,m['boundary']['start_regex'],m['boundary']['end_regex'])
    a=src[s:e]; b=cand[cs:ce]
    pairs=align(a,b); findings=[]
    rules={int(x['source_relative_index']):x for x in m.get('editable_paragraphs',[])}
    table_rules=m.get('tables',[])
    source_table_indices={}
    candidate_table_indices={}
    for trule in table_rules:
        ai=[k for k,x in enumerate(a) if x['kind']=='table' and table_anchor_matches(x,trule['anchor_regex'])]
        bi=[k for k,x in enumerate(b) if x['kind']=='table' and table_anchor_matches(x,trule['anchor_regex'])]
        if len(ai)!=1 or len(bi)!=1:
            findings.append({'rule_id':'TABLE_ANCHOR_AMBIGUOUS_OR_MISSING','severity':'critical',
                'location':{'table_anchor':trule['anchor_regex']},
                'source_matches':len(ai),'candidate_matches':len(bi)})
        else:
            source_table_indices[ai[0]]=trule
            candidate_table_indices[bi[0]]=trule
    handled_tables=set()
    for i,j,tag in pairs:
        if i is None:
            if j in candidate_table_indices:
                continue
            findings.append({'rule_id':'BLOCK_INSERTED','severity':'review','location':{'candidate_block':j+1},
                             'after':b[j]['text'][:300]})
        elif j is None:
            if i in source_table_indices:
                continue
            findings.append({'rule_id':'PROTECTED_BLOCK_DELETED','severity':'critical','location':{'source_block':i+1},
                             'before':a[i]['text'][:300]})
        else:
            x,y=a[i],b[j]
            if x['kind']==y['kind']=='table' and i in source_table_indices:
                trule=source_table_indices[i]
                if j not in candidate_table_indices:
                    findings.append({'rule_id':'TABLE_OBJECT_MISMATCH','severity':'critical',
                        'location':{'source_block':i+1,'candidate_block':j+1}})
                else:
                    findings.extend(check_manifest_table(x,y,trule,i+1))
                handled_tables.add(i)
                continue
            if x['kind']==y['kind']=='table' and i not in source_table_indices and j in candidate_table_indices:
                findings.append({'rule_id':'TABLE_OBJECT_REORDERED_OR_MISMATCH','severity':'review',
                    'location':{'source_block':i+1,'candidate_block':j+1}})
                continue
            if tag=='replace':
                allowed=False; rule=rules.get(i)
                if x['kind']==y['kind']=='paragraph' and rule:
                    pat=slot_pattern(x['text'],rule['slots'])
                    allowed=bool(pat.fullmatch(y['text']))
                if not allowed:
                    findings.append({'rule_id':'PROTECTED_CONTENT_CHANGED','severity':'critical',
                      'location':{'source_block':i+1,'candidate_block':j+1},
                      'before':x['text'][:500],'after':y['text'][:500]})
            if x['kind']==y['kind']=='paragraph':
                fmt_ranges=_format_change_ranges(x['text'],x.get('run_format_map',[]),
                                                 y['text'],y.get('run_format_map',[]))
                if fmt_ranges:
                    findings.append({'rule_id':'PROTECTED_RUN_FORMAT_CHANGED','severity':'critical',
                      'location':{'source_block':i+1,'candidate_block':j+1},
                      'changed_ranges':fmt_ranges})
                elif x['normalized']==y['normalized'] and (
                    x.get('style_signature')!=y.get('style_signature') or
                    x.get('layout_signature')!=y.get('layout_signature')):
                    findings.append({'rule_id':'PROTECTED_PARAGRAPH_STYLE_CHANGED','severity':'critical',
                      'location':{'source_block':i+1,'candidate_block':j+1},
                      'before_style':x.get('style_signature'),'after_style':y.get('style_signature'),
                      'before_layout':x.get('layout_signature'),'after_layout':y.get('layout_signature')})
        # exact blocks require no action; moved/ambiguous blocks are represented as delete+insert.
    # Compare configured tables by their unique semantic anchors, independent of block position.
    for si,trule in source_table_indices.items():
        ci=[k for k,x in enumerate(b) if x['kind']=='table' and table_anchor_matches(x,trule['anchor_regex'])]
        if len(ci)==1 and si not in handled_tables:
            findings.extend(check_manifest_table(a[si],b[ci[0]],trule,si+1))
    findings.extend(compare_document_parts(source,candidate,m))
    visual_result=None
    if m.get('visual_comparison',{}).get('enabled',False):
        try:
            from render_compare import compare_docx_render
            visual_result=compare_docx_render(source,candidate,
                dpi=int(m.get('visual_comparison',{}).get('dpi',96)))
            findings.extend(visual_result['findings'])
        except Exception as exc:
            visual_result={'status':'skipped','reason':str(exc)}
            findings.append({'rule_id':'WORD_RENDER_COMPARISON_UNAVAILABLE','severity':'info',
                'message':str(exc)})
    status='critical' if any(x['severity']=='critical' for x in findings) else ('review_required' if findings else 'no_configured_rule_violation')
    return {'object_id':m['object_id'],'format':'docx','source_file':Path(source).name,
      'candidate_file':Path(candidate).name,'source_boundary':[s,e],'candidate_boundary':[cs,ce],
      'status':status,'findings':findings,'visual_comparison':visual_result,
      'counts':{'critical':sum(x['severity']=='critical' for x in findings),
                'review':sum(x['severity']=='review' for x in findings)},
      'limitations':['本版本支持配置段落与表格单元格规则；复杂 Word 渲染和所有 OOXML 部件仍未覆盖。',
       '候选文件必须保留唯一的起止锚点；锚点重复或缺失时拒绝自动比较。',
       '填写区只接受明确配置的占位符或单元格标签规则；未配置的变化一律告警。',
       '尚未覆盖页眉页脚、文本框、图片、脚注、修订记录及渲染级版式。',
       '零告警只代表本 Manifest 覆盖范围内未发现配置规则违规，不代表投标合规。']}

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for x in ('source','candidate','manifest','output'):p.add_argument('--'+x,required=True)
    a=p.parse_args();r=evaluate(a.source,a.candidate,a.manifest)
    Path(a.output).write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'status':r['status'],'counts':r['counts'],'output':a.output},ensure_ascii=False))
