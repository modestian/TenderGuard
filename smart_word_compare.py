from bisect import bisect_left
from collections import Counter
from pathlib import Path
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.oxml.ns import qn
import re, difflib, html, time, base64
from io import BytesIO

from word_fields import changed_marks, display_parts, identify_fields, match_fields, uncertain_fields

CN_DIGITS = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
TITLE_RE = re.compile(r'^([一二三四五六七八九十]+)、\s*(.+)$')
NUM_TITLE_RE = re.compile(r'^(\d+)[.．、]\s*(.+)$')
PART_DIVIDER_RE = re.compile(r'^第[一二三四五六七八九十]+(?:部分|分册|篇)')
CHAPTER_RE = re.compile(r'^第([一二三四五六七八九十百]+)章')
FORMAT_CHAPTER_RE = re.compile(r'^第[一二三四五六七八九十百]+章.*(投标|响应|应答)?文件格式')
BRACKET_RE = re.compile(r'【[^】]{0,160}】')
TITLE_PAREN_SUFFIX_RE = re.compile(r'[（(][^（）()]{0,60}[）)]$')


def cn_to_int(text):
    if not text:
        return 0
    if '十' in text:
        left, _, right = text.partition('十')
        tens = CN_DIGITS.get(left, 1) if left else 1
        ones = CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    if len(text) == 1:
        return CN_DIGITS.get(text, 0)
    return 0


def _plain_text(text):
    # python-docx 返回纯文本。尖括号可能是比较符或字段原文，转义留给报告层。
    return str(text or '').replace('\xa0', ' ')


def clean_text(text):
    s = _plain_text(text).replace('\u200b', '').replace('\ufeff', '')
    return re.sub(r'[ \t\r]+', ' ', s).strip()


def normalize(text):
    s = _plain_text(text)
    s = s.replace('\u3000', '').replace('\xa0', '').replace('\ufeff', '').replace('\u200b', '')
    s = re.sub(r'\s+', '', s)
    return s


PAREN_FIELDS = {'项目名称', '项目编号', '采购人', '采购人名称', '招标人名称', '招标编号',
                '姓名', '名称', '编号', '地址', '电话', '邮箱', '日期', '金额', '受益人', '印章名称',
                '开立人', '法定代表人', '负责人', '委托代理人', '代理人', '授权', '职务', '性别', '年龄',
                '标段', '包号', '折扣', '税率', '品牌', '型号', '产地', '数量', '单价', '合计', '总价',
                '报价', '工期', '交货期', '有效期', '服务期', '区域', '单位', '公司', '比例', '份额',
                '户名', '开户行', '账号', '联系人', '联系方式', '承诺', '偏离', '页码',
                '全称', '联系电话', '电子邮箱', '通讯地址', '注册地址', '单位名称', '公司名称',
                '标段名称', '标段编号', '标包名称', '标包编号', '所投标段', '所投包号',
                '投标有效期', '响应有效期', '应答有效期', '投标报价', '投标总价', '投标日期',
                '授权代表', '授权委托代理人', '身份证号', '身份证号码', '银行账号'}


def is_fillable_paren(content):
    """只有独立的字段提示或占位符才允许整体替换括号。"""
    c = re.sub(r'\s+', '', content or '')
    if not c or c in ('填写', '请填写', '待填写', '示例', '¥', '￥', '年月日', '年月', '月日'):
        return True
    if re.fullmatch(r'[¥￥]?(?:[XxＸ×]{2,}|[_＿]+|…{2,}|\.{3,})(?:元|天|日|%)?', c):
        return True
    label = re.sub(r'^(?:请填写|填写|请填入|填入|待填写)', '', c)
    if label in PAREN_FIELDS or re.fullmatch(r'(?:询比|招标|询价)?采购项目名称', label):
        return True
    field = re.sub(r'^(?:投标人|供应商|应答人|响应人|法定代表人|委托代理人|授权代表|联系人)的?', '', label)
    return field in PAREN_FIELDS


def fixed_segments(text):
    source, _, _, fields = _template_fields(text)
    return _literals(source, fields)


def segments_match(segs, bid_norm):
    if not bid_norm:
        return False
    if not segs:
        return True
    cursor = 0
    for seg in segs:
        pos = bid_norm.find(seg, cursor)
        if pos < 0:
            return False
        cursor = pos + len(seg)
    return True


PLACEHOLDER_TOKEN_RE = re.compile(r'【[^】]{0,160}】|[（(][^（）()]{0,60}[）)]')
INNER_SLOT_RE = re.compile(r'【[^】]*】|[_＿]+|…{2,}|\.{3,}|(?<![a-zA-Z])[XxＸ×]{2,}(?![a-zA-Z])')


def _placeholder_spans(text):
    for match in PLACEHOLDER_TOKEN_RE.finditer(text):
        token = match.group()
        if token.startswith('【') or is_fillable_paren(token[1:-1]):
            yield match.span()
        else:
            # “（投标有效期为____天）”仅允许替换空位，保留说明和单位。
            for slot in INNER_SLOT_RE.finditer(text, match.start() + 1, match.end() - 1):
                yield slot.span()


def _template_fields(text, hints=()):
    source, ends, raw = normalize_with_positions(text)
    fields = identify_fields(raw, source, ends, _placeholder_spans(raw), hints)
    return source, ends, raw, fields


def _literals(source, fields):
    literals = []
    cursor = 0
    for f in fields:
        if cursor < f.start:
            literals.append(source[cursor:f.start])
        cursor = f.end
    if cursor < len(source):
        literals.append(source[cursor:])
    return literals


def normalize_with_positions(text):
    raw = _plain_text(text).replace('\u200b', '')
    chars = []
    ends = []
    for i, ch in enumerate(raw):
        if ch.isspace() or ch in '\ufeff':
            continue
        chars.append(ch)
        ends.append(i + 1)
    return ''.join(chars), ends, raw


CHECKBOX_CHARS = '□☐'
CHECKED_CHARS = '☑☒■√✓✔'


def _raw_span(ends, raw, start, end):
    a = ends[start-1] if start > 0 else 0
    b = ends[end-1] if end > 0 else len(raw)
    return a, b


def _checkbox_paragraph(t_text, b_text):
    """模板用 □ 列选项时，勾选符号属于填写；单选项允许直接删除方框。"""
    source, t_ends, t_raw = normalize_with_positions(t_text)
    boxes = [i for i, ch in enumerate(source) if ch in CHECKBOX_CHARS]
    if not boxes:
        return None
    value, b_ends, b_raw = normalize_with_positions(b_text)
    if not value:
        return None
    glyph = '[' + CHECKBOX_CHARS + CHECKED_CHARS + ']' if len(boxes) > 1 else '[' + CHECKBOX_CHARS + CHECKED_CHARS + ']?'
    pattern, pos = [], 0
    for k, idx in enumerate(boxes):
        pattern.append(re.escape(source[pos:idx]))
        pattern.append(f'(?P<b{k}>{glyph})')
        pos = idx + 1
    pattern.append(re.escape(source[pos:]))
    match = re.fullmatch(''.join(pattern), value)
    if not match:
        return None
    changed = [(k, idx) for k, idx in enumerate(boxes) if match.group(f'b{k}') != source[idx]]
    if not changed:
        return {'status': 'same', 't_parts': [{'kind': 'fixed', 'text': t_raw}],
                'b_parts': [{'kind': 'fixed', 'text': b_raw}], 'has_extra': False, 'field_review': False}
    t_marks = [(idx, idx + 1, 'fill', _raw_span(t_ends, t_raw, idx, idx + 1)) for _, idx in changed]
    b_marks = []
    for k, _ in changed:
        start, end = match.span(f'b{k}')
        if end > start:
            b_marks.append((start, end, 'fill', _raw_span(b_ends, b_raw, start, end)))
    return {
        'status': 'filled',
        't_parts': display_parts(t_raw, t_ends, t_marks),
        'b_parts': display_parts(b_raw, b_ends, b_marks),
        'has_extra': False, 'field_review': False,
    }


def analyze_paragraph_match(t_text, b_text, hints=()):
    checkbox = _checkbox_paragraph(t_text, b_text)
    if checkbox is not None:
        return checkbox
    source, t_ends, t_raw, fields = _template_fields(t_text, hints)
    value, b_ends, b_raw = normalize_with_positions(b_text)
    if not value:
        return None
    t_marks = [(f.start, f.end, 'fill', f.raw) for f in fields]
    review = False
    extra = False
    if source == value:
        b_marks = [(f.start, f.end, 'fill', None) for f in fields]
    elif fields:
        spans = match_fields(source, fields, value)
        if not spans:
            spans = uncertain_fields(source, fields, value)
            if not spans:
                return None
            review = True
        b_marks = [(a, b, 'extra' if review else 'fill', None) for a, b in spans]
    elif source and source in value:
        start = value.index(source)
        b_marks = [(0, start, 'extra', None), (start+len(source), len(value), 'extra', None)]
        extra = True
    else:
        return None
    return {
        'status': 'same' if source == value else 'review' if review or extra else 'filled',
        't_parts': display_parts(t_raw, t_ends, t_marks),
        'b_parts': display_parts(b_raw, b_ends, b_marks),
        'has_extra': extra, 'field_review': review,
    }


def build_changed_parts(t_text, b_text, hints=()):
    source, t_ends, t_raw, fields = _template_fields(t_text, hints)
    value, b_ends, b_raw = normalize_with_positions(b_text)
    left, right = changed_marks(source, fields, value)
    return display_parts(t_raw, t_ends, left), display_parts(b_raw, b_ends, right)


def is_guidance(text):
    n = normalize(text)
    return n.startswith('编制要求') or n.startswith('注：') or n.startswith('注:') or '此部分内容建议' in n


def _is_usable_heading(text):
    s = clean_text(text)
    if not s or '\t' in s or len(s) > 48:
        return False
    if any(ch in s for ch in '。；'):
        return False
    if s.endswith(('：', ':')):
        return False
    if PART_DIVIDER_RE.match(s):
        return False
    if re.match(r'^格式\s*[：:]', s):
        return False
    if re.match(r'^[（(]\d+[）)]', s):
        return False
    return True


def _heading_ord(text):
    s = clean_text(text)
    m = TITLE_RE.match(s)
    if m and cn_to_int(m.group(1)) > 0:
        return cn_to_int(m.group(1))
    m = NUM_TITLE_RE.match(s)
    if m:
        return int(m.group(1))
    return 0


def is_title_candidate(text):
    s = clean_text(text)
    if '\t' in s or len(s) > 40:
        return False
    m = TITLE_RE.match(s)
    if not m:
        return False
    if any(ch in s for ch in '。；'):
        return False
    if s.endswith(('：', ':')):
        return False
    return cn_to_int(m.group(1)) > 0


def main_title(title):
    s = clean_text(title)
    s = TITLE_RE.sub(r'\2', s)
    s = re.sub(r'^\d+[.．、]\s*', '', s)
    s = re.sub(r'[（(][^（）()]*[）)]\s*$', '', s)
    return normalize(s)


SECTION_TITLE_ALIASES = {
    '技术条款偏离表': {'技术条款应答', '技术应答', '技术偏离表'},
    '技术建议书': {'技术方案', '技术方案书', '技术建议'},
    '技术评审索引表': {'技术评审索引', '技术评分索引表'},
    '商务条款偏离表': {'商务条款应答', '商务应答', '商务偏离表'},
    '商务评审索引表': {'商务评审索引', '商务评分索引表'},
}


def titles_compatible(a, b):
    if a == b:
        return True
    for key, aliases in SECTION_TITLE_ALIASES.items():
        if (a == key and b in aliases) or (b == key and a in aliases):
            return True
    return False


def _resolve(value, fallback):
    return value if value is not None else fallback


def _paragraph_style(p, normal_style):
    style = p.style
    font = style.font if style else None
    return {
        'name': style.name if style else '',
        'size': (font.size if font else None) or (normal_style.font.size if normal_style else None),
        'font': font.name if font else None,
        'bold': font.bold if font else None,
        'italic': font.italic if font else None,
        'underline': font.underline if font else None,
    }


def paragraph_signature(p, normal_style, defaults=None):
    pf = p.paragraph_format
    if defaults is None:
        defaults = _paragraph_style(p, normal_style)
    run = next((r for r in p.runs if (r.text or '').strip()), None)
    # LibreOffice 可写出 python-docx 枚举未覆盖的 start/end，保留原始对齐值。
    alignment = p._p.find(qn('w:pPr') + '/' + qn('w:jc'))
    sig = {
        'align': alignment.get(qn('w:val'), '') if alignment is not None else '',
        'first_indent': round(pf.first_line_indent.pt, 1) if pf.first_line_indent else None,
        'line_spacing': str(pf.line_spacing) if pf.line_spacing is not None else '',
    }
    if run is not None:
        size = run.font.size or defaults['size']
        name = run.font.name or defaults['font']
        sig.update({
            'bold': bool(_resolve(run.bold, defaults['bold'])),
            'italic': bool(_resolve(run.italic, defaults['italic'])),
            'underline': bool(_resolve(run.underline, defaults['underline'])),
            'font': name or '',
            'size': round(size.pt, 1) if size else None,
        })
    return sig


def _element_image_rids(element):
    rids = []
    mc_fallback = '{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback'

    def in_compat_fallback(node):
        parent = node.getparent()
        while parent is not None:
            if parent.tag == mc_fallback:
                return True
            parent = parent.getparent()
        return False

    try:
        for blip in element.findall('.//' + qn('a:blip')):
            if in_compat_fallback(blip):
                continue
            rid = blip.get(qn('r:embed'))
            if rid and rid not in rids:
                rids.append(rid)
    except Exception:
        pass
    try:
        for im in element.findall('.//' + qn('v:imagedata')):
            if in_compat_fallback(im):
                continue
            rid = im.get(qn('r:id'))
            if rid and rid not in rids:
                rids.append(rid)
    except Exception:
        pass
    return rids

def _image_url_for_rid(doc, rid, ctx):
    if not ctx:
        return None
    cache = ctx['cache']
    if rid in cache:
        return cache[rid]
    part = doc.part.related_parts.get(rid)
    if part is None:
        return None
    blob = part.blob
    data = blob
    ext = (Path(str(getattr(part, 'partname', ''))).suffix.lstrip('.') or 'png').lower()
    mime = getattr(part, 'content_type', '') or f'image/{ext}'
    try:
        from PIL import Image
        im = Image.open(BytesIO(blob))
        im.load()
        if im.mode in ('RGBA', 'LA', 'P'):
            rgba = im.convert('RGBA')
            bg = Image.new('RGB', rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[-1])
            im = bg
        else:
            im = im.convert('RGB')
        im.thumbnail((720, 720))
        out = BytesIO()
        im.save(out, format='JPEG', quality=78)
        data = out.getvalue()
        ext = 'jpg'
        mime = 'image/jpeg'
    except Exception:
        pass
    if ctx.get('dir') is not None:
        target_dir = Path(ctx['dir'])
        target_dir.mkdir(parents=True, exist_ok=True)
        name = f'{ctx.get("file_prefix", "")}img_{len(cache) + 1:03d}.{ext}'
        (target_dir / name).write_bytes(data)
        url = f'{ctx["prefix"]}/{name}'
    else:
        url = f'data:{mime};base64,' + base64.b64encode(data).decode('ascii')
    cache[rid] = url
    return url


def _grid_offset(row, name):
    prop = row._tr.find(f'{qn("w:trPr")}/{qn("w:" + name)}')
    return int(prop.get(qn('w:val'), '0')) if prop is not None else 0


def _read_paragraph(p):
    # 直接按 XML 顺序读取可见 Run。文本框、修订和域指令不作为正文重复拼入。
    pieces, hints = [], []
    length = 0

    def read(node):
        nonlocal length
        for child in node.iterchildren():
            if child.tag == qn('w:r'):
                text = (child.text or '').replace('\u200b', '').replace('\ufeff', '')
                if not text:
                    continue
                start = length
                pieces.append(text)
                length += len(text)
                underline = child.find(qn('w:rPr') + '/' + qn('w:u'))
                if (not text.strip() and underline is not None
                        and underline.get(qn('w:val')) not in ('none', '0', 'false')):
                    hints.append((start, length, 'underline'))
            elif child.tag in (qn('w:hyperlink'), qn('w:fldSimple')):
                read(child)
            elif child.tag == qn('w:sdt'):
                content = child.find(qn('w:sdtContent'))
                if content is None:
                    continue
                start = length
                read(content)
                placeholder = child.find(qn('w:sdtPr') + '/' + qn('w:showingPlcHdr'))
                if placeholder is not None and placeholder.get(qn('w:val')) not in ('0', 'false', 'off'):
                    hints.append((start, length, 'placeholder'))

    read(p._p)
    raw = ''.join(pieces)
    offset = len(raw) - len(raw.lstrip())
    text = raw.strip()
    return text, [(a-offset, b-offset, kind) for a, b, kind in hints
                  if offset <= a < b <= offset + len(text)]


def _read_cell(cell):
    lines, hints = [], []
    offset = 0
    for paragraph in cell.paragraphs:
        text, local = _read_paragraph(paragraph)
        lines.append(text)
        hints.extend((a+offset, b+offset, kind) for a, b, kind in local)
        offset += len(text) + 1
    return '\n'.join(lines), hints


def extract_blocks(doc, image_ctx=None):
    normal_style = doc.styles['Normal'] if 'Normal' in [s.name for s in doc.styles] else None
    styles = {}
    blocks = []
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn('w:p'):
            p = Paragraph(child, doc)
            style_id = child.style
            if style_id not in styles:
                styles[style_id] = _paragraph_style(p, normal_style)
            defaults = styles[style_id]
            text, hints = _read_paragraph(p)
            rids = _element_image_rids(child)
            image_urls = []
            if image_ctx is not None:
                for rid in rids:
                    url = _image_url_for_rid(doc, rid, image_ctx)
                    if url:
                        image_urls.append(url)
            blocks.append({
                'kind': 'paragraph',
                'style': defaults['name'], 'field_hints': hints,
                'text': text,
                'norm': normalize(text),
                'images': len(rids),
                'image_urls': image_urls,
                'fmt': paragraph_signature(p, normal_style, defaults),
            })
        elif child.tag == qn('w:tbl'):
            t = Table(child, doc)
            rows = []
            spans = []
            vertical = []
            grid_width = len(t.columns)
            cell_hints = {}
            for r in t.rows:
                vertical.append(tuple(tc.vMerge for tc in r._tr.tc_lst))
                cells = list(r.cells)
                # 兼容未公开 grid_cols_before/after 属性的 python-docx 版本。
                before, after = (_grid_offset(r, name) for name in ('gridBefore', 'gridAfter'))
                if min(before, after) < 0 or before + after > grid_width:
                    raise ValueError('Word 表格省略列数超出网格范围，无法可靠定位单元格。')
                values = [''] * before
                for cell in cells:
                    text, hints = _read_cell(cell)
                    if hints:
                        cell_hints.setdefault(len(rows), {})[len(values)] = hints
                    values.append(text)
                rows.append(values + [''] * after)
                tcs = [c._tc for c in cells]
                row_spans = [0] * len(tcs)
                ci = 0
                while ci < len(tcs):
                    cj = ci + 1
                    while cj < len(tcs) and tcs[cj] is tcs[ci]:
                        cj += 1
                    row_spans[ci] = cj - ci
                    ci = cj
                # -1 是 Word 省略的网格位置，区别于真实空格和合并延续格。
                spans.append([-1] * before + row_spans + [-1] * after)
            rids = _element_image_rids(child)
            image_count = len(rids)
            image_urls = []
            if image_ctx is not None:
                for rid in rids:
                    url = _image_url_for_rid(doc, rid, image_ctx)
                    if url:
                        image_urls.append(url)
            ncols = max((len(r) for r in rows), default=0)
            col_widths = []
            try:
                for col in t.columns:
                    w = float(col.width) if col.width else 0.0
                    col_widths.append(w)
            except Exception:
                col_widths = []
            col_weights = []
            if ncols and len(col_widths) == ncols and any(w > 0 for w in col_widths):
                avg = sum(col_widths) / len(col_widths)
                col_weights = [round(max(6.0, min(48.0, (w / avg) * 10.0)), 2) if w > 0 else 10.0
                               for w in col_widths]
            blocks.append({
                'kind': 'table',
                'rows': rows,
                'nr': len(rows),
                'nc': ncols,
                'spans': spans, 'vertical': vertical, 'cell_hints': cell_hints,
                'col_weights': col_weights,
                'images': image_count,
                'image_urls': image_urls,
                'text': '',
                'norm': '',
                'fmt': {},
            })
    return blocks


def _standalone_template(blocks):
    # 独立格式文件以编号封面起始。限定同一标题样式，避免正文里的子条款重启编号。
    first = next((i for i, b in enumerate(blocks)
                  if b['kind'] == 'table' or b.get('norm')), None)
    if first is None:
        return None
    cover = blocks[first]
    style = cover.get('style', '').lower()
    if style not in ('title', '标题', 'heading 1', '标题 1'):
        return None
    if _heading_ord(cover['text']) != 1 or not re.search(r'(投标|应答|响应).*封面', cover['norm']):
        return None
    headings = []
    for i in range(first, len(blocks)):
        block = blocks[i]
        if block.get('style', '').lower() != style or not _is_usable_heading(block['text']):
            continue
        number = _heading_ord(block['text'])
        if number and not re.match(r'^\d+[.．]\d+', block['text']):
            headings.append(dict(idx=i, ord=number, num=str(number), title=block['text'], _ordered=True))
    if len(headings) < 2 or headings[1]['ord'] != 2 or not _has_content_between(blocks, first, headings[1]['idx']):
        return None
    return dict(heading='独立格式模板（按编号标题识别）', start=first, end=len(blocks),
                paragraph_start=first, standalone=headings)


def find_format_chapter(blocks):
    candidates = []
    for i, b in enumerate(blocks):
        if b['kind'] != 'paragraph':
            continue
        style = (b.get('style') or '').lower()
        if style.startswith('toc'):
            continue
        compact = b['norm']
        if not compact or len(compact) > 50:
            continue
        if FORMAT_CHAPTER_RE.match(compact) or (compact.startswith('第') and '章' in compact and '文件格式' in compact):
            candidates.append(i)
    if not candidates:
        for i, b in enumerate(blocks):
            if b['kind'] == 'paragraph' and '文件格式' in b['norm'] and len(b['norm']) <= 40 and not b['style'].lower().startswith('toc'):
                candidates.append(i)
    if not candidates:
        return _standalone_template(blocks)
    best = None
    for start in candidates:
        end = len(blocks)
        for j in range(start + 1, len(blocks)):
            b = blocks[j]
            if b['kind'] == 'paragraph' and not b['style'].lower().startswith('toc'):
                m = CHAPTER_RE.match(b['norm'])
                if m and '文件格式' not in b['norm'] and len(b['norm']) <= 40:
                    end = j
                    break
        content_len = sum(len(b.get('text', '')) for b in blocks[start + 1:end] if b['kind'] == 'paragraph')
        table_rows = sum(b.get('nr', 0) for b in blocks[start + 1:end] if b['kind'] == 'table')
        if content_len > 50 or table_rows > 2:
            score = content_len + table_rows * 20
            if best is None or score > best[0]:
                best = (score, start, end)
    if best is None:
        return None
    _, start, end = best
    return {
        'heading': blocks[start]['text'],
        'start': start,
        'end': end,
        'paragraph_start': sum(1 for b in blocks[:start] if b['kind'] == 'paragraph'),
    }


def _candidate_sections(blocks, start, end):
    styled = []
    for i in range(start + 1, end):
        b = blocks[i]
        if b['kind'] != 'paragraph':
            continue
        style = (b.get('style') or '').lower()
        if style.startswith('toc'):
            continue
        text = clean_text(b.get('text', ''))
        if not _is_usable_heading(text):
            continue
        if style == 'title' or style == 'heading 1' or style.startswith('heading 1'):
            styled.append((i, text))
    if len(styled) >= 2:
        seq = 0
        entries = []
        for i, text in styled:
            num = _heading_ord(text)
            if num:
                seq = num
            else:
                seq += 1
            entries.append({'idx': i, 'ord': seq, 'title': text,
                            'num': str(seq), '_explicit': bool(num)})
        # Fill single missing numbered headings that lost their heading style (e.g. "27.部署方案" in Normal style).
        filled = []
        for k, item in enumerate(entries):
            filled.append(item)
            if k + 1 >= len(entries):
                continue
            nxt = entries[k + 1]
            if not (item['_explicit'] and nxt['_explicit']) or nxt['ord'] <= item['ord'] + 1:
                continue
            missing = list(range(item['ord'] + 1, nxt['ord']))
            for j in range(item['idx'] + 1, nxt['idx']):
                b = blocks[j]
                if b['kind'] != 'paragraph':
                    continue
                if (b.get('style') or '').lower().startswith('toc'):
                    continue
                text2 = clean_text(b.get('text', ''))
                if not _is_usable_heading(text2) or not NUM_TITLE_RE.match(text2):
                    continue
                num2 = _heading_ord(text2)
                if missing and num2 == missing[0]:
                    filled.append({'idx': j, 'ord': num2, 'title': text2,
                                   'num': str(num2), '_explicit': True})
                    missing.pop(0)
                    if not missing:
                        break
        for e in filled:
            e.pop('_explicit', None)
            e['_ordered'] = True
        return filled
    toc_cands = []
    toc_last = -1
    for i in range(start + 1, end):
        b = blocks[i]
        if b['kind'] != 'paragraph':
            continue
        if not (b.get('style') or '').lower().startswith('toc'):
            continue
        if is_title_candidate(b['text']):
            ctext = clean_text(b['text'])
            m = TITLE_RE.match(ctext)
            toc_cands.append({'idx': i, 'ord': cn_to_int(m.group(1)), 'title': ctext, 'num': m.group(1)})
            toc_last = i
    if len(toc_cands) >= 3:
        mapped = []
        cursor = toc_last + 1
        for item in toc_cands:
            target = normalize(TITLE_RE.sub(r'\2', clean_text(item['title'])))
            found = None
            for j in range(cursor, end):
                b = blocks[j]
                if b['kind'] != 'paragraph':
                    continue
                if (b.get('style') or '').lower().startswith('toc'):
                    continue
                if normalize(b.get('text', '')) == target:
                    found = j
                    break
            if found is None:
                continue
            mapped.append({'idx': found, 'ord': item['ord'], 'num': item['num'],
                           'title': clean_text(blocks[found]['text']), '_ordered': True})
            cursor = found + 1
        if len(mapped) >= max(2, int(len(toc_cands) * 0.8)):
            return mapped
    cands = []
    for i in range(start + 1, end):
        b = blocks[i]
        if b['kind'] != 'paragraph':
            continue
        if (b.get('style') or '').lower().startswith('toc'):
            continue
        if is_title_candidate(b['text']):
            m = TITLE_RE.match(clean_text(b['text']))
            cands.append({'idx': i, 'ord': cn_to_int(m.group(1)), 'title': clean_text(b['text']), 'num': m.group(1)})
    return cands


def _has_content_between(blocks, a, b):
    for i in range(a + 1, b):
        blk = blocks[i]
        if blk['kind'] == 'table':
            return True
        if blk['kind'] == 'paragraph' and (blk['text'].strip() or blk.get('images')):
            return True
    return False


def extract_template_sections(blocks, chap):
    start, end = chap['start'], chap['end']
    cands = chap.get("standalone") or _candidate_sections(blocks, start, end)
    if not cands:
        return []
    if all(c.get('_ordered') for c in cands):
        sections = []
        for k, item in enumerate(cands):
            sections.append({
                'ord': item['ord'],
                'num': item['num'],
                'title': item['title'],
                'start': item['idx'],
                'end': cands[k + 1]['idx'] if k + 1 < len(cands) else end,
            })
        return sections
    section_entries = []
    # 1) If the chapter starts with a TOC list (consecutive numbered titles with no body between),
    #    use those titles to locate the real body headings later in the chapter.
    if cands and cands[0]['ord'] == 1:
        toc = [cands[0]]
        for c in cands[1:]:
            if c['ord'] == toc[-1]['ord'] + 1 and not _has_content_between(blocks, toc[-1]['idx'], c['idx']):
                toc.append(c)
            else:
                break
        if len(toc) >= 3:
            cursor = toc[-1]['idx'] + 1
            body = []
            for item in toc:
                target = normalize(item['title'])
                found = None
                for j in range(cursor, end):
                    b = blocks[j]
                    if b['kind'] == 'paragraph' and b.get('norm') == target:
                        found = j
                        break
                if found is None:
                    break
                body.append({'idx': found, 'ord': item['ord'], 'num': item['num'],
                             'title': blocks[found]['text']})
                cursor = found + 1
            if len(body) >= max(2, int(len(toc) * 0.8)):
                section_entries = body
    # 2) Fallback: scan numbered candidates in ordinal order, ignoring inner sub-clauses.
    if not section_entries:
        expected = 1
        for c in cands:
            if c['ord'] == expected:
                section_entries.append(c)
                expected += 1
        # If we accidentally picked a TOC run with no content between headings, drop it.
        if len(section_entries) >= 2:
            any_content = any(_has_content_between(blocks, section_entries[k]['idx'], section_entries[k + 1]['idx'])
                              for k in range(len(section_entries) - 1))
            if not any_content:
                section_entries = []
        if not section_entries:
            for k, item in enumerate(cands):
                nxt = cands[k + 1]['idx'] if k + 1 < len(cands) else end
                if _has_content_between(blocks, item['idx'], nxt):
                    section_entries.append(item)
    sections = []
    for k, item in enumerate(section_entries):
        s_start = item['idx']
        s_end = section_entries[k + 1]['idx'] if k + 1 < len(section_entries) else end
        sections.append({
            'ord': item['ord'],
            'num': item['num'],
            'title': item['title'],
            'start': s_start,
            'end': s_end,
        })
    return sections


def extract_bid_sections(blocks, template_sections):
    own_template = _standalone_template(blocks)
    if own_template:
        return extract_template_sections(blocks, own_template)
    entries = []
    heading = []
    for i, b in enumerate(blocks):
        if b['kind'] != 'paragraph':
            continue
        style = (b.get('style') or '').lower().replace('标题', 'heading ').strip()
        if style.startswith('toc'):
            continue
        if style in ('heading 1', 'heading1'):
            text = clean_text(b.get('text', ''))
            if not _is_usable_heading(text):
                continue
            num = _heading_ord(text)
            heading.append({'idx': i, 'ord': num, 'title': text,
                            'num': str(num) if num else '', '_explicit': bool(num)})
    if len(heading) >= 2:
        seq = 0
        for item in heading:
            if item.pop('_explicit'):
                seq = item['ord']
            else:
                seq += 1
                item['ord'] = seq
                item['num'] = str(seq)
        entries = heading
    if not entries:
        cands = []
        for i, b in enumerate(blocks):
            if b['kind'] != 'paragraph':
                continue
            if (b.get('style') or '').lower().startswith('toc'):
                continue
            if not is_title_candidate(b['text']):
                continue
            ctext = clean_text(b['text'])
            m = TITLE_RE.match(ctext)
            cands.append({'idx': i, 'ord': cn_to_int(m.group(1)), 'title': ctext, 'num': m.group(1)})
        groups = []
        cur = []
        for c in cands:
            if not cur:
                cur = [c]
            elif c['ord'] == cur[-1]['ord'] + 1:
                cur.append(c)
            else:
                groups.append(cur)
                cur = [c]
        if cur:
            groups.append(cur)
        groups = [g for g in groups if len(g) >= 2]
        if groups:
            entries = max(groups, key=lambda g: len(g))
    if entries:
        first_idx = min(e['idx'] for e in entries)
        existing = {normalize(e['title']) for e in entries}
        t_lookup = {}
        for ts in template_sections:
            t_lookup.setdefault(normalize(ts['title']), ts)
            t_lookup.setdefault(main_title(ts['title']), ts)
        leading = []
        for i in range(first_idx):
            b = blocks[i]
            if b['kind'] != 'paragraph':
                continue
            if (b.get('style') or '').lower().startswith('toc'):
                continue
            text = clean_text(b.get('text', ''))
            if not text:
                continue
            hit = t_lookup.get(normalize(text)) or t_lookup.get(main_title(text))
            if not hit or normalize(hit['title']) in existing:
                continue
            num = _heading_ord(text) or hit.get('ord') or 0
            leading.append({'idx': i, 'ord': num, 'title': text,
                            'num': str(num) if num else ''})
            existing.add(normalize(hit['title']))
        if leading:
            entries = sorted(leading + entries, key=lambda e: e['idx'])
    sections = []
    for k, item in enumerate(entries):
        s_start = item['idx']
        s_end = entries[k + 1]['idx'] if k + 1 < len(entries) else len(blocks)
        sections.append({
            'ord': item['ord'],
            'num': item['num'],
            'title': item['title'],
            'start': s_start,
            'end': s_end,
        })
    return sections


def collect_content(blocks, sec, skip_guidance=True):
    items = []
    images = 0
    for i in range(sec['start'] + 1, sec['end']):
        b = blocks[i]
        images += int(b.get('images') or 0)
        if b['kind'] == 'table':
            if b.get('nr', 0) > 0:
                items.append(b)
            continue
        text = b.get('text', '')
        if not text.strip() and (b.get('images') or 0) > 0:
            items.append(b)
            continue
        if skip_guidance and is_guidance(text):
            # 说明只作用于当前段，不能吞掉后续条款、签署栏或日期。
            continue
        if text.strip():
            items.append(b)
    return items, images


_BIDDER = re.compile(r'应答人|申报人|响应人|供应商|报价人|竞标人')


def _table_label_norm(text):
    return _BIDDER.sub('投标人', normalize(text))


def _table_label_sim(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.85 + 0.15 * (min(len(a), len(b)) / max(len(a), len(b)))
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    return ratio if ratio >= 0.62 else ratio * 0.7


def _logical_rows(block):
    rows = block.get('rows', [])
    spans = block.get('spans', [])
    out = []
    for i, row in enumerate(rows):
        out.append(_logical_table_cells(row, spans[i] if i < len(spans) else None))
    return out


def table_score(tb, bb):
    if not tb.get('rows') or not bb.get('rows'):
        return 0.0
    t_rows, b_rows = _logical_rows(tb), _logical_rows(bb)
    t_cells, labels_by_column = [], {}
    for row in t_rows:
        for c in row:
            text = clean_text(c['text'])
            if not text:
                continue
            if not fixed_segments(text):
                continue
            t_cells.append((c['start'], _table_label_norm(text)))
    for row in b_rows:
        for c in row:
            text = clean_text(c['text'])
            if text:
                labels_by_column.setdefault(c['start'], set()).add(_table_label_norm(text))
    # Coverage of the template's fixed label cells by candidate cells at the same column.
    t_unique = []
    seen = set()
    for col, norm in t_cells:
        if not norm or (col, norm) in seen or re.fullmatch(r'[\d.%/]+', norm):
            continue
        seen.add((col, norm))
        t_unique.append((col, norm))
    if not t_unique:
        th = normalize('|'.join(tb['rows'][0]))
        bh = normalize('|'.join(bb['rows'][0]))
        if not th or not bh:
            return 0.0
        return 1.0 if th == bh else difflib.SequenceMatcher(None, th, bh).ratio()
    coverage_parts = []
    for col, norm in t_unique:
        labels = labels_by_column.get(col, ())
        best = 1.0 if norm in labels else max(
            (_table_label_sim(norm, label) for label in labels), default=0.0)
        coverage_parts.append(best)
    coverage = sum(coverage_parts) / len(coverage_parts)
    # Precision: candidate first-column labels should correspond to template labels.
    b_col0 = []
    seen_b = set()
    for row in b_rows:
        if not row:
            continue
        c = row[0]
        text = clean_text(c['text'])
        if not text:
            continue
        norm = _table_label_norm(text)
        if norm in seen_b or re.fullmatch(r'[\d.%/]+', norm):
            continue
        if not re.search(r'[\u4e00-\u9fff]{2,}', text):
            continue
        seen_b.add(norm)
        b_col0.append(norm)
    t_all = {norm for _, norm in t_unique}
    if b_col0:
        matched = 0
        for norm in b_col0:
            if norm in t_all or any(_table_label_sim(norm, tn) >= 0.75 for tn in t_all):
                matched += 1
        precision = matched / len(b_col0)
    else:
        precision = 1.0
    t_head = t_unique[0][1] if t_unique else ''
    b_head = b_col0[0] if b_col0 else ''
    header = _table_label_sim(t_head, b_head) if t_head and b_head else 1.0
    score = 0.62 * coverage + 0.28 * precision + 0.10 * header
    # 大量固定行被删改后，整表覆盖率可能过低。多列相同表头仍可支持逐行核查。
    labels = [_table_label_norm(c['text']) for c in t_rows[0]]
    if (len({x for x in labels if x and not x.isdecimal()}) >= 2
            and labels == [_table_label_norm(c['text']) for c in b_rows[0]]):
        score = max(score, .60)
    return score


def _logical_table_cells(row, spans):
    """Collapse horizontally merged cells into logical cells with start column and span."""
    if not row:
        return []
    if not spans or len(spans) != len(row):
        return [{'start': i, 'span': 1, 'text': cell} for i, cell in enumerate(row)]
    out = []
    i = 0
    while i < len(row):
        if spans[i] == -1:
            i += 1
            continue
        span = max(1, int(spans[i] or 1))
        out.append({'start': i, 'span': span, 'text': row[i]})
        i += span
    return out


_CELL_PRIORITY = {'empty': 0, 'fixed': 1, 'fill': 2, 'review': 3, 'bad': 4}


def _overlapping_cells(cells, start, span):
    return [c for c in cells if c['start'] < start + span and c['start'] + c['span'] > start]


def _table_overlap_text(cells, start, span):
    return '\n'.join(c['text'] for c in _overlapping_cells(cells, start, span) if clean_text(c['text']))


def _has_serial_column(rows):
    """只有序号列可省略未填写的预留行，表首的金额、数量等数字仍是固定值。"""
    header = False
    for row in rows:
        if not row:
            continue
        key = normalize(row[0])
        if key in ('序号', '序', '项次', '行号', '序列号'):
            return True
        if key.isdecimal():
            return key == '1' and not header
        if key:
            header = True
    return False


def _table_fields(template, hints=()):
    # 将同义称呼统一到表格比较口径，保留空白证据。
    text = _BIDDER.sub('投标人', template)
    if hints and len(text) != len(template):
        # 同义称呼长度变化时，重新映射原文位置。
        def column(pos):
            return len(_BIDDER.sub('投标人', template[:pos]))
        hints = [(column(a), column(b), kind) for a, b, kind in hints]
    source, _, _, fields = _template_fields(text, hints)
    return source, fields


def _classify_table_cell(t_text, b_text, row_no, col_no, hints=()):
    t_clean, b_clean = clean_text(t_text), clean_text(b_text)
    t_syn, b_syn = _table_label_norm(t_clean), _table_label_norm(b_clean)
    if not t_syn:
        if b_syn:
            return 'fill', 'fill', True, None
        return 'empty', 'empty', False, None
    if t_syn == b_syn:
        return 'fixed', 'fixed', False, None
    checkbox = _checkbox_paragraph(t_text, b_text)
    if checkbox is not None and checkbox['status'] == 'filled':
        return 'fill', 'fill', True, None
    if t_syn in ('姓名', '身份证号', '身份证号码', '联系电话', '手机号码', '邮政编码') and re.fullmatch(
            re.escape(t_syn) + r'[:：].+', b_syn):
        return 'review', 'review', True, {
            'severity': 'manual_review', 'rule_id': 'TABLE_LABEL_FILLED',
            'location': f'table_row:{row_no},col:{col_no}',
            'message': f'表格第 {row_no} 行第 {col_no} 列在“{t_clean}”后补填了内容，请确认填写位置。',
        }
    source, fields = _table_fields(t_text, hints)
    if fields and (match_fields(source, fields, b_syn) or (not b_syn and not _literals(source, fields))):
        if b_syn:
            return 'fill', 'fill', True, None
        return 'fixed', 'empty', False, None
    loc = f'table_row:{row_no},col:{col_no}'
    if uncertain_fields(source, fields, b_syn):
        return 'review', 'review', False, {
            'severity': 'manual_review', 'rule_id': 'FIELD_VALUE_REVIEW', 'location': loc,
            'message': f'表格第 {row_no} 行第 {col_no} 列固定文字保留，填写值与字段类型不符，请核对。',
        }
    if not b_syn:
        return 'bad', 'bad', False, {
            'severity': 'critical', 'rule_id': 'TABLE_FIXED_CELL_CLEARED', 'location': loc,
            'message': f'表格第 {row_no} 行第 {col_no} 列固定内容被清空：“{t_clean[:70]}”',
        }
    return 'bad', 'bad', False, {
        'severity': 'critical', 'rule_id': 'TABLE_FIXED_CELL_CHANGED', 'location': loc,
        'message': f'表格第 {row_no} 行第 {col_no} 列固定内容被修改：“{t_clean[:60]}” → “{b_clean[:60]}”',
    }


def _template_row_features(row, spans, numbered, hints=None):
    cells = _logical_table_cells(row, spans)
    serial = ''
    fixed = []
    for index, c in enumerate(cells):
        text = clean_text(c['text'])
        n = _table_label_norm(text)
        if numbered and len(cells) > 1 and c['start'] == 0 and n.isdecimal():
            serial = n
            continue
        source, fields = _table_fields(c['text'], (hints or {}).get(c['start'], ()))
        if n and _literals(source, fields):
            fixed.append((c, index, n, fields))
    return len(cells), serial, fixed, bool(spans and -1 in spans)


def _bid_row_features(row, spans):
    cells = _logical_table_cells(row, spans)
    return cells, [_table_label_norm(c['text']) for c in cells], bool(spans and -1 in spans)


def _table_row_similarity(template, bid):
    """序号按完整值匹配。空白和可填行只作弱证据。"""
    count, serial, fixed, omitted = template
    blog, norms, bid_omitted = bid
    same_number = bool(serial and blog and blog[0]['start'] == 0 and serial == norms[0])
    if not fixed:
        if serial:
            return .32 if same_number else 0
        return .08 if count == len(blog) else 0

    by_position = count == len(blog) and not (omitted or bid_omitted)
    scores = []
    for cell, index, n, fields in fixed:
        value = norms[index] if by_position else _table_label_norm(
            _table_overlap_text(blog, cell['start'], cell['span']))
        if n == value:
            scores.append(1.)
        elif not value or n.isdecimal():
            scores.append(0.)
        elif fields and match_fields(n, fields, value):
            scores.append(.95)
        else:
            ratio = difflib.SequenceMatcher(None, n, value).ratio()
            scores.append(.8 * ratio if ratio >= .5 else 0.)
    content = sum(scores) / len(scores)
    if same_number:
        return .36 + .64 * content
    # 插行导致重新编号时，保留相同的业务内容比只保留序号更可靠。
    if serial:
        return .84 * content if content >= .5 else 0
    if content < .3 and max(scores) < .95:
        return 0
    # 非序号表的首列常为行名。避免相同的单位、金额等覆盖完整行名的匹配。
    if fixed[0][0]['start'] == 0 and scores[0] == 1.:
        return .35 + .65 * content
    return .75 * content


def _align_table_rows(tb, bb):
    trows, brows = tb.get('rows', []), bb.get('rows', [])
    tspans, bspans = tb.get('spans', []), bb.get('spans', [])
    n, m = len(trows), len(brows)
    if not n:
        return [('b', j) for j in range(m)]
    if not m:
        return [('t', i) for i in range(n)]
    numbered = _has_serial_column(trows)
    templates = [_template_row_features(row, tspans[i] if i < len(tspans) else None, numbered,
                                        tb.get('cell_hints', {}).get(i))
                 for i, row in enumerate(trows)]
    bids = [_bid_row_features(row, bspans[i] if i < len(bspans) else None)
            for i, row in enumerate(brows)]
    # 若每行已取得该类型允许的最高分，直接返回对角线，避免长表重复搜索。
    def best_score(template):
        _, serial, fixed, _ = template
        if not fixed:
            return .32 if serial else .08
        return 1. if serial or fixed[0][0]['start'] == 0 else .75

    if n == m and all(_table_row_similarity(t, b) == best_score(t) for t, b in zip(templates, bids)):
        return [('pair', i, i) for i in range(n)]

    def scorer(template):
        return lambda bid: round(1000 * _table_row_similarity(template, bid))

    # 表格允许连续增删多行，完整搜索所有候选，不截断序号相距较远的配对。
    pairs = _align_interval(templates, bids, (0, 0), (n, m), scorer=scorer, ceiling=1000, radius=m)
    # 两个已配对位置（含表边界）之间仅剩各一行时，按相同列结构核对改写。
    # 只在全局配对完成后补位，不能以位置覆盖序号、行名等更强证据。
    ops = []
    gap = []

    def flush_gap():
        left = [i for i, j in gap if i is not None]
        right = [j for i, j in gap if j is not None]
        if len(left) == len(right) == 1:
            i, j = left[0], right[0]
            count, serial, fixed, _ = templates[i]
            cells, norms, _ = bids[j]
            # 序号和业务内容同时冲突，不能只因位置接近而合并真实增删。
            conflict = serial and fixed and norms and norms[0] != serial
            if count == len(cells) and not conflict and (n == m or fixed):
                ops.append(('pair', i, j))
                gap.clear()
                return
        ops.extend(('t', i) if i is not None else ('b', j) for i, j in gap)
        gap.clear()

    for i, j in pairs:
        if i is None or j is None:
            gap.append((i, j))
        else:
            if gap:
                flush_gap()
            ops.append(('pair', i, j))
    if gap:
        flush_gap()
    return ops


def _table_cell_objs(row, spans, kinds_by_start=None, row_index=1):
    out = []
    for c in _logical_table_cells(row, spans):
        kind = 'fixed' if normalize(c['text']) else 'empty'
        if kinds_by_start and c['start'] in kinds_by_start:
            kind = kinds_by_start[c['start']]
        out.append({
            'coord': f'R{row_index}C{c["start"] + 1}', 'col': c['start'] + 1,
            'span': c['span'], 'value': clean_text(c['text']), 'kind': kind,
        })
    return out


def compare_table_rows(tb, bb, with_rows=False):
    findings = []
    fills = 0
    trows, brows = tb.get('rows', []), bb.get('rows', [])
    tspans, bspans = tb.get('spans', []), bb.get('spans', [])
    ncols = max(int(tb.get('nc') or 0), int(bb.get('nc') or 0),
                max((len(r) for r in trows), default=0),
                max((len(r) for r in brows), default=0))
    weights = list(tb.get('col_weights') or bb.get('col_weights') or [])
    if len(weights) < ncols:
        weights = weights + [10.0] * (ncols - len(weights))
    detail_rows = []
    # Exclude illustrative rows before alignment so they cannot consume real rows.
    indices = [i for i, row in enumerate(trows) if not _example_row(row)]
    hints = tb.get('cell_hints', {})
    required = dict(tb, rows=[trows[i] for i in indices],
                    cell_hints={i: hints[ti] for i, ti in enumerate(indices) if ti in hints},
                    spans=[tspans[i] if i < len(tspans) else None for i in indices])
    candidates = [i for i, row in enumerate(brows)
                  if not (_example_row(row) and row in trows)]
    actual = dict(bb, rows=[brows[i] for i in candidates],
                  spans=[bspans[i] if i < len(bspans) else None for i in candidates])
    numbered = _has_serial_column(required['rows'])
    for op in _align_table_rows(required, actual):
        mode = op[0]
        if mode == 't':
            ti = indices[op[1]]
            trow = trows[ti]
            tspan = tspans[ti] if ti < len(tspans) else None
            _, _, fixed, _ = _template_row_features(trow, tspan, numbered, hints.get(ti))
            note = ''
            if fixed:
                snippet = ' | '.join(x for x in trow if x)[:90]
                findings.append({
                    'severity': 'critical', 'rule_id': 'TABLE_ROW_OR_HEADER_CHANGED',
                    'row': ti + 1, 'location': f'table_row:{ti + 1}', 'row_index': len(detail_rows),
                    'message': f'模板表格第 {ti + 1} 行缺失或固定内容被修改：{snippet}',
                })
                note = '我方表格中缺少该行或固定内容不匹配'
            t_cells = _table_cell_objs(trow, tspan, row_index=ti + 1)
            detail_rows.append({
                'type': 'table_row', 'row': ti + 1, 't_row': ti + 1, 'b_row': None,
                'cols': ncols, 'col_weights': weights,
                'status': 'critical' if fixed else 'missing',
                't_cells': t_cells, 'b_cells': [], 'note': note,
            })
            continue
        if mode == 'b':
            bi = candidates[op[1]]
            brow = brows[bi]
            bspan = bspans[bi] if bi < len(bspans) else None
            b_kinds = {c['start']: ('review' if normalize(c['text']) else 'empty')
                       for c in _logical_table_cells(brow, bspan)}
            detail_rows.append({
                'type': 'table_row', 'row': bi + 1, 't_row': None, 'b_row': bi + 1,
                'cols': ncols, 'col_weights': weights,
                'status': 'added',
                't_cells': [],
                'b_cells': _table_cell_objs(brow, bspan, b_kinds, row_index=bi + 1),
                'note': '模板中无此行，请确认是否属于允许增补内容',
            })
            continue
        ti, bi = indices[op[1]], candidates[op[2]]
        trow, brow = trows[ti], brows[bi]
        tspan = tspans[ti] if ti < len(tspans) else None
        bspan = bspans[bi] if bi < len(bspans) else None
        tlog, blog = _logical_table_cells(trow, tspan), _logical_table_cells(brow, bspan)
        t_kinds, b_kinds = {}, {}
        row_findings = []
        vertical_changed = (tb.get('vertical') and bb.get('vertical')
                            and tb['vertical'][ti] != bb['vertical'][bi])
        # A changed grid width is already reported once at the table level.
        if (tspan and bspan and len(tspan) == len(bspan) and tspan != bspan) or vertical_changed:
            change = {'rule_id': 'TABLE_STRUCTURE_CHANGED', 'severity': 'manual_review',
                      'row': ti + 1, 'location': f'table_row:{ti + 1}',
                      'message': f'第 {ti + 1} 行单元格合并范围或列数发生变化，请核对。'}
            findings.append(change)
            row_findings.append(change)
        # Word can repartition the underlying grid without moving visible cells.
        by_position = (len(tlog) == len(blog) and -1 not in (tspan or []) and -1 not in (bspan or []))
        for index, c in enumerate(tlog):
            t_text = c['text']
            peers = [blog[index]] if by_position else _overlapping_cells(blog, c['start'], c['span'])
            b_text = '\n'.join(p['text'] for p in peers if clean_text(p['text']))
            t_kind, b_kind, is_fill, finding = _classify_table_cell(
                t_text, b_text, ti + 1, c['start'] + 1, hints.get(ti, {}).get(c['start'], ()))
            if is_fill:
                fills += 1
            if finding:
                item = dict(finding)
                item['row'] = ti + 1
                if ti != bi or len(peers) != 1 or peers[0]['start'] != c['start']:
                    coords = '、'.join(f"R{bi + 1}C{p['start'] + 1}" for p in peers) or '无对应单元格'
                    item['message'] = f"模板{item['message']}（投标表格：{coords}）"
                findings.append(item)
                row_findings.append(item)
            t_kinds[c['start']] = t_kind
            for peer in peers:
                col = peer['start']
                if _CELL_PRIORITY[b_kind] > _CELL_PRIORITY.get(b_kinds.get(col), -1):
                    b_kinds[col] = b_kind
        for c in blog:
            b_kinds.setdefault(c['start'], 'review' if normalize(c['text']) else 'empty')
        for finding in row_findings:
            finding['row_index'] = len(detail_rows)
        row_status = 'critical' if any(f['severity'] == 'critical' for f in row_findings) else 'review' if row_findings else ('filled' if any(v == 'fill' for v in t_kinds.values()) else 'unchanged')
        detail_rows.append({
            'type': 'table_row', 'row': ti + 1, 't_row': ti + 1, 'b_row': bi + 1,
            'cols': ncols, 'col_weights': weights,
            'status': row_status,
            't_cells': _table_cell_objs(trow, tspan, t_kinds, row_index=ti + 1),
            'b_cells': _table_cell_objs(brow, bspan, b_kinds, row_index=bi + 1),
            'note': '；'.join(f['message'] for f in row_findings[:2]),
        })
    if with_rows:
        return findings, fills, detail_rows
    return findings, fills


_FORMAT_LABELS = {
    'align': '对齐', 'first_indent': '首行缩进', 'line_spacing': '行距', 'bold': '加粗',
    'italic': '斜体', 'underline': '下划线', 'font': '字体', 'size': '字号',
}


def compare_formats(t_sig, b_sig):
    keys = _FORMAT_LABELS
    diffs = []
    for k in keys:
        if k not in t_sig or k not in b_sig:
            continue
        if t_sig.get(k) != b_sig.get(k):
            diffs.append(k)
    return diffs


def add_row(rows, rtype, **kwargs):
    row = {'type': rtype}
    row.update(kwargs)
    rows.append(row)


_EXACT_BLOCK_SCORE = 12
_FULL_ALIGNMENT_CELLS = 65536
_ALIGNMENT_RADIUS = 64


def _paragraph_anchors(left, right):
    """双方唯一的固定段落中，取位置不交叉的最长子序列。"""
    def key(block):
        if block['kind'] != 'paragraph':
            return ''
        text = block['norm']
        if len(text) < 8 or _template_fields(block['text'], block.get('field_hints', ()))[3]:
            return ''
        return text

    keys = [key(block) for block in left]
    counts = Counter(keys)
    positions = {}
    for j, block in enumerate(right):
        text = block.get('norm')
        if block['kind'] == 'paragraph' and text and counts[text] == 1:
            positions[text] = j if text not in positions else None

    tails, ends, links = [], [], []
    for i, text in enumerate(keys):
        j = positions.get(text)
        if j is None:
            continue
        k = bisect_left(tails, j)
        links.append((i, j, ends[k-1] if k else -1))
        if k == len(tails):
            tails.append(j)
            ends.append(len(links)-1)
        else:
            tails[k], ends[k] = j, len(links)-1
    anchors = []
    last = ends[-1] if ends else -1
    while last >= 0:
        i, j, last = links[last]
        anchors.append((i, j))
    return anchors[::-1]


_FIELD_LABEL = re.compile(r'^([^，。；：:]{1,32})[：:]')


def _field_key(label):
    # 忽略字段名的修饰词，仅用于找到对应段落，不能据此放行固定文字。
    return re.sub(r'(?:名称|全称|姓名)$', '', _table_label_norm(label)) or label


def _block_scorer(template):
    """候选分数仅用于对齐，不参与风险分级。"""
    if template['kind'] == 'table':
        def score_table(other):
            if other['kind'] != 'table':
                return 0
            score = table_score(template, other)
            return 6 + round(4 * score) if score >= .55 else 0
        return score_table
    source = template['norm']
    if not source:
        return lambda b: 5 if b['kind'] == 'paragraph' and not b['norm'] and b.get('images') else 0

    _, _, _, slots = _template_fields(template['text'], template.get('field_hints', ()))
    segments = _literals(source, slots)
    total = sum(map(len, segments))
    label = _FIELD_LABEL.match(source)
    key = _field_key(label[1]) if label else ''
    matcher = difflib.SequenceMatcher(None, '', source)

    def score_text(other):
        value = other.get('norm', '')
        if other['kind'] != 'paragraph' or not value:
            return 0
        if source == value:
            return _EXACT_BLOCK_SCORE
        if slots and match_fields(source, slots, value):
            return 9 if segments else 1
        if not segments:
            return 1
        if segments_match(segments, value):
            # 固定原文仅为子串时降低优先级，避免抢占后续完整匹配。
            if source.endswith(('：', ':')) and value.startswith(source):
                return 8
            return 5 if source in value else 8
        if label and (other_label := _FIELD_LABEL.match(value)):
            if label[1] == other_label[1]:
                return 6
            if len(key) >= 2 and key == _field_key(other_label[1]):
                return 5
            # 长签署标签可能包含不同的角色组合。只用共同的完整前缀作弱证据。
            if len(key) >= 4 and key[:4] == other_label[1][:4] and re.search(
                    r'[（(][^（）()]{0,16}(?:签|章)[^（）()]{0,16}[）)]$', value):
                return 3
            if slots and len(key) >= 4 and difflib.SequenceMatcher(None, key, other_label[1]).ratio() >= .5:
                return 2
        # 短字段的单位被改动后仍可用前导文字配对，后续必须继续核对单位。
        if slots and slots[0].start >= 4 and value.startswith(source[:slots[0].start]):
            return 2
        if len(segments) > 1 and total >= 8:
            covered = sum(len(seg) for seg in segments if seg in value)
            if covered >= max(8, .6 * total):
                return 4
        matcher.set_seq1(value)
        if matcher.real_quick_ratio() < .62 or matcher.quick_ratio() < .62:
            return 0
        ratio = matcher.ratio()
        return 3 + round(5 * (ratio-.62)) if ratio >= .62 else 0

    return score_text


def _align_interval(left, right, start, stop, *, scorer=_block_scorer,
                    ceiling=_EXACT_BLOCK_SCORE, radius=None):
    """加权顺序匹配。只保存每行的有效区间及回溯方向。"""
    a, b = start
    n, m = stop[0]-a, stop[1]-b
    if not n or not m:
        return [(a+i, None) for i in range(n)] + [(None, b+j) for j in range(m)]

    # 大区间沿两端连线保留搜索带。相邻行的搜索带重叠，长短不等时也可回溯。
    if radius is None:
        radius = m if n*m <= _FULL_ALIGNMENT_CELLS else _ALIGNMENT_RADIUS
    previous = {}
    trace = []
    for i in range(1, n+1):
        score = scorer(left[a+i-1])
        low = max(0, (i-1)*m//n - radius)
        high = min(m, i*m//n + radius)
        directions = bytearray(high-low+1)
        current = {}
        for j in range(low, high+1):
            best = previous.get(j, 0 if i == 1 else -1)
            if current.get(j-1, -1) > best:
                best = current[j-1]
                directions[j-low] = 1
            if j:
                base = previous.get(j-1, 0 if i == 1 else -1)
                if base >= 0 and base + ceiling > best:
                    weight = score(right[b+j-1])
                    if weight and base+weight > best:
                        best = base+weight
                        directions[j-low] = 2
            current[j] = best
        trace.append((low, directions))
        previous = current

    pairs = []
    i, j = n, m
    while i or j:
        if i:
            low, directions = trace[i-1]
            action = directions[j-low]
        else:
            action = 1
        if action == 2:
            pairs.append((a+i-1, b+j-1))
            i -= 1
            j -= 1
        elif action == 1:
            pairs.append((None, b+j-1))
            j -= 1
        else:
            pairs.append((a+i-1, None))
            i -= 1
    return pairs[::-1]


def _align_section_items(left, right):
    """完整保留两侧顺序；None 表示这一侧缺少对应块。"""
    start = (0, 0)
    for stop in _paragraph_anchors(left, right) + [(len(left), len(right))]:
        ops = _align_interval(left, right, start, stop)
        if (start[0] > 0 and stop[0] < len(left) and len(ops) == 2
                and stop == (start[0]+1, start[1]+1)
                and left[start[0]].get('norm') and right[start[1]].get('norm')):
            # 两个可靠边界间各剩一段，同行展示大幅改写。后续仍须做固定内容判定。
            ops = [start]
        yield from ops
        if stop[0] < len(left):
            yield stop
        start = (stop[0]+1, stop[1]+1)


def compare_matched_section(t_blocks, b_blocks, t_sec, b_sec):
    findings = []
    rows = []
    fills = 0
    t_items, t_images = collect_content(t_blocks, t_sec)
    b_items, b_images = collect_content(b_blocks, b_sec)
    t_items = [b for b in t_items if not is_section_title_dup(b, t_sec)]
    b_items = [b for b in b_items if not is_section_title_dup(b, b_sec)]

    # Title comparison
    t_title = t_sec['title']
    b_title = b_sec['title']
    if normalize(t_title) != normalize(b_title):
        t_main, b_main = main_title(t_title), main_title(b_title)
        suffix = TITLE_PAREN_SUFFIX_RE.search(normalize(t_title))
        if (t_main == b_main and suffix
                and not any(_placeholder_spans(suffix.group()))
                and not normalize(b_title).endswith(suffix.group())):
            findings.append({
                'severity': 'manual_review',
                'rule_id': 'SECTION_TITLE_CHANGED',
                'message': f'章节标题括号内的文字发生变化："{t_title}" → "{b_title}"，请核对原文。',
            })
            add_row(rows, 'pair', t=t_title, b=b_title, status='review', note='标题括号内容变化')
        elif (prefix := NUM_TITLE_RE.match(t_title)) and normalize(prefix.group(2)) == normalize(b_title):
            findings.append({
                'severity': 'manual_review',
                'rule_id': 'SECTION_TITLE_CHANGED',
                'message': '标题正文相同，编号可能由 Word 自动生成，请核对文档中的实际编号。',
            })
            add_row(rows, 'pair', t=t_title, b=b_title, status='review', note='核对标题编号')
        elif t_main == b_main:
            findings.append({
                'severity': 'manual_review',
                'rule_id': 'SECTION_TITLE_OPTION_CHANGED',
                'message': f'章节标题括号内容已调整："{t_title}" → "{b_title}"，请确认是否为允许的选择项填写。',
            })
            add_row(rows, 'pair', t=t_title, b=b_title, status='filled', note='标题选择项调整')
        elif titles_compatible(t_main, b_main):
            findings.append({
                'severity': 'manual_review',
                'rule_id': 'SECTION_TITLE_OPTION_CHANGED',
                'message': f'章节标题表述与模板不同："{t_title}" → "{b_title}"，已按对应章节匹配，请确认是否为允许的标题调整。',
            })
            add_row(rows, 'pair', t=t_title, b=b_title, status='filled', note='标题表述调整')
        else:
            findings.append({
                'severity': 'critical',
                'rule_id': 'SECTION_TITLE_CHANGED',
                'message': f'章节标题被修改："{t_title}" → "{b_title}"。',
            })
            add_row(rows, 'pair', t=t_title, b=b_title, status='changed', note='章节标题修改')

        findings[0]['row_index'] = 0

    t_text_len = sum(len(normalize(b.get('text', ''))) for b in t_items if b.get('kind') == 'paragraph')
    b_text_len = sum(len(normalize(b.get('text', ''))) for b in b_items if b.get('kind') == 'paragraph')
    b_range = b_blocks[b_sec['start']:b_sec['end']]
    section_imgs = sum(int(b.get('images') or 0) for b in b_range)
    first_b = b_items[0] if b_items else None
    first_image = bool(first_b and first_b.get('kind') == 'paragraph'
                       and not first_b.get('text', '').strip() and (first_b.get('images') or 0) > 0)
    cover_image = False
    if first_image and t_items:
        t_first = next((b for b in t_items if b.get('kind') == 'paragraph' and b.get('text', '').strip()), None)
        if t_first:
            b_all = ''.join(normalize(b.get('text', '')) for b in b_items)
            segs = fixed_segments(t_first.get('text', ''))
            cover_image = not any(len(s) >= 4 and s in b_all for s in segs)
    if section_imgs and (cover_image or b_text_len == 0 or (t_text_len >= 40 and b_text_len < t_text_len * 0.15)):
        image_blocks = [b for b in b_range if (b.get('images') or 0) > 0]
        for b in image_blocks:
            add_row(rows, 'image_added', b_images=b.get('image_urls', []), status='review', note='图片内容')
        findings.append({
            'severity': 'manual_review',
            'rule_id': 'BID_SECTION_IMAGE_ONLY',
            'row_index': len(rows) - 1 if rows else None,
            'message': f'该章节我方内容以图片/扫描件呈现（{section_imgs} 张图，可提取文字很少），无法逐段核对模板固定文字，请人工核对。',
        })
        counts = {'critical': 0, 'manual_review': 0, 'info': 0}
        for f in findings:
            counts[f['severity']] = counts.get(f['severity'], 0) + 1
        return {
            'status': 'critical' if counts['critical'] else 'review',
            'findings': findings,
            'rows': rows,
            'fill_count': 0,
            'counts': counts,
            'images': {'template': t_images, 'bid': b_images},
            'template_blocks': len(t_items),
            'bid_blocks': len(b_items),
        }
    format_changes = []
    added_paragraphs = 0
    added_tables = 0
    missing_tables = 0

    def add_bid_extra(bb):
        nonlocal added_paragraphs, added_tables
        if bb['kind'] == 'table':
            added_tables += 1
            add_row(rows, 'table_added', b=bb.get('rows', []), nb=bb.get('nr', 0), mb=bb.get('nc', 0), status='added')
        elif (bb.get('images') or 0) > 0 and not bb.get('text', '').strip():
            add_row(rows, 'image_added', b_images=bb.get('image_urls', []), status='added')
        else:
            added_paragraphs += 1
            add_row(rows, 'added', b=bb.get('text', ''), status='added')

    def image_kwargs(tb, bb):
        kw = {}
        if (tb.get('images') or 0) > 0 and tb.get('image_urls'):
            kw['t_images'] = tb['image_urls']
        if (bb.get('images') or 0) > 0 and bb.get('image_urls'):
            kw['b_images'] = bb['image_urls']
        return kw

    for ti, bi in _align_section_items(t_items, b_items):
        if ti is None:
            add_bid_extra(b_items[bi])
            continue
        tb = t_items[ti]
        bb = b_items[bi] if bi is not None else None
        if tb['kind'] == 'table':
            if bb is None:
                missing_tables += 1
                findings.append({
                    'severity': 'critical',
                    'rule_id': 'TEMPLATE_TABLE_MISSING', 'row_index': len(rows),
                    'message': f'模板中的表格（{tb.get("nr", 0)}行×{tb.get("nc", 0)}列）在我方对应章节中未找到。',
                })
                add_row(rows, 'table_missing', t=tb.get('rows', []), md=tb.get('nr', 0), nd=tb.get('nc', 0), status='missing')
                continue
            t_findings, t_fills, t_rows = compare_table_rows(tb, bb, with_rows=True)
            for finding in t_findings:
                finding['row_index'] += len(rows)
            findings.extend(t_findings)
            fills += t_fills
            t_meaningful = len(_meaningful_rows(tb.get('rows', [])))
            b_meaningful = len(_meaningful_rows(bb.get('rows', [])))
            structure_changed = t_meaningful != b_meaningful or tb.get('nc') != bb.get('nc')
            first_gap = next((i for i, r in enumerate(t_rows)
                              if r['t_row'] is None or r['b_row'] is None), None)
            if structure_changed or first_gap is not None:
                reason = '行列数与模板不同' if structure_changed else '存在未配对行'
                findings.append({
                    'severity': 'manual_review',
                    'rule_id': 'TABLE_STRUCTURE_CHANGED',
                    'row_index': len(rows) + (first_gap or 0) if t_rows else None,
                    'message': f'表格{reason}：模板有效 {t_meaningful}行×{tb.get("nc")}列 → 我方有效 {b_meaningful}行×{bb.get("nc")}列，请核对是否仅因填写/增补行。',
                })
            rows.extend(t_rows)
            continue

        # Image-only template paragraph
        t_text = tb.get('text', '')
        t_norm = tb.get('norm', '')
        if not t_text.strip() and (tb.get('images') or 0) > 0:
            if bb is not None:
                t_imgs = tb.get('image_urls', [])
                b_imgs = bb.get('image_urls', [])
                same = (tb.get('images') or 0) == (bb.get('images') or 0)
                add_row(rows, 'image_pair', t_images=t_imgs, b_images=b_imgs,
                        status='same' if same else 'filled', note='' if same else '图片数量不同')
            else:
                add_row(rows, 'image_missing', t_images=tb.get('image_urls', []), status='missing', note='模板图片/签章缺失')
            continue

        hints = tb.get('field_hints', ())
        parsed = analyze_paragraph_match(t_text, bb['text'], hints) if bb is not None else None
        if parsed is not None:
            b_text = bb['text']
            t_parts = parsed['t_parts']
            b_parts = parsed['b_parts']
            if parsed.get('field_review'):
                findings.append({
                    'severity': 'manual_review', 'rule_id': 'FIELD_VALUE_REVIEW', 'row_index': len(rows),
                    'message': '固定文字保留，填写值与预期字段类型不符，请核对标注位置。',
                })
            if parsed.get('has_extra'):
                add_extra = next((p['text'] for p in parsed['b_parts'] if p['kind'] == 'extra'), '')
                findings.append({
                    'severity': 'manual_review',
                    'rule_id': 'PARAGRAPH_EXTRA_TEXT', 'row_index': len(rows),
                    'message': f'段落固定文字之外新增了内容："{add_extra[:80]}"（模板：{t_text[:60]}）',
                })
            if t_norm == bb.get('norm', ''):
                add_row(rows, 'pair', t=t_text, b=b_text, status='same', t_parts=t_parts, b_parts=b_parts, **image_kwargs(tb, bb))
            elif parsed['status'] == 'review':
                note = '核对填写值' if parsed.get('field_review') else '固定文字外有新增内容'
                add_row(rows, 'pair', t=t_text, b=b_text, status='review', note=note,
                        t_parts=t_parts, b_parts=b_parts, **image_kwargs(tb, bb))
            else:
                fills += 1
                add_row(rows, 'pair', t=t_text, b=b_text, status='filled', note='按模板填写', t_parts=t_parts, b_parts=b_parts, **image_kwargs(tb, bb))
            diffs = compare_formats(tb.get('fmt', {}), bb.get('fmt', {}))
            if diffs and t_norm == bb.get('norm', ''):
                format_changes.append({'text': t_text[:40], 'fields': diffs, 'row_index': len(rows) - 1})
            continue

        if bb is not None:
            segs = fixed_segments(t_text)
            missing_segs = [s for s in segs if s not in bb.get('norm', '')]
            findings.append({
                'severity': 'critical',
                'rule_id': 'FIXED_TEXT_CHANGED', 'row_index': len(rows),
                'message': f'固定文字被修改："{t_text[:80]}" → "{bb.get("text", "")[:80]}"',
                'detail': {'missing_fixed_text': missing_segs[:6]} if missing_segs else None,
            })
            t_parts, b_parts = build_changed_parts(t_text, bb.get('text', ''), hints)
            add_row(rows, 'pair', t=t_text, b=bb.get('text', ''), status='changed', note='固定文字被改', t_parts=t_parts, b_parts=b_parts, **image_kwargs(tb, bb))
            diffs = compare_formats(tb.get('fmt', {}), bb.get('fmt', {}))
            if diffs:
                format_changes.append({'text': t_text[:40], 'fields': diffs, 'row_index': len(rows) - 1})
            continue

        # Template paragraph missing
        is_short_heading = len(t_norm) <= 12 and not any(ch in t_text for ch in '。；，：:,')
        if is_short_heading:
            findings.append({
                'severity': 'manual_review',
                'rule_id': 'TEMPLATE_ITEM_REWRITTEN', 'row_index': len(rows),
                'message': f'模板条目未直接保留（可能被改写或展开）："{t_text[:60]}"',
            })
            add_row(rows, 'missing', t=t_text, status='missing', note='条目被改写/展开')
        else:
            findings.append({
                'severity': 'critical',
                'rule_id': 'TEMPLATE_TEXT_MISSING', 'row_index': len(rows),
                'message': f'模板固定内容在我方文件中缺失："{t_text[:90]}"',
            })
            add_row(rows, 'missing', t=t_text, status='missing', note='固定内容缺失')

    if added_tables:
        findings.append({
            'severity': 'manual_review',
            'rule_id': 'EXTRA_TABLE_ADDED',
            'row_index': next(i for i, r in enumerate(rows) if r['type'] == 'table_added'),
            'message': f'该章节新增了模板中没有的表格 {added_tables} 张，请确认是否属于允许增补的材料。',
        })
    if added_paragraphs:
        main_t = main_title(t_sec['title'])
        hint = any(k in main_t for k in ('资格审查', '技术规范', '技术建议', '偏离', '业绩', '响应', '承诺'))
        # Sections that are mostly fill-by-content; large additions are treated as fill/review.
        severity = 'manual_review' if not hint or added_paragraphs > 3 else 'info'
        findings.append({
            'severity': severity,
            'rule_id': 'ADDED_CONTENT',
            'row_index': next(i for i, r in enumerate(rows) if r['type'] == 'added'),
            'message': f'该章节在模板之外新增了 {added_paragraphs} 段内容，请确认属于填写/补充材料而非擅自增加。',
        })
    if format_changes:
        for change in format_changes:
            change['labels'] = [_FORMAT_LABELS[k] for k in change['fields']]
        labels = '、'.join(dict.fromkeys(label for c in format_changes for label in c['labels']))
        findings.append({
            'severity': 'manual_review',
            'rule_id': 'FORMAT_OR_LAYOUT_CHANGED', 'row_index': format_changes[0]['row_index'],
            'message': f'{len(format_changes)} 处排版差异（{labels}），请按模板要求核对。',
            'detail': {'changes': format_changes},
        })
    if b_images > t_images:
        findings.append({
            'severity': 'manual_review',
            'rule_id': 'IMAGE_OR_SEAL_ADDED',
            'message': f'该章节包含图片/签章 {b_images} 张（模板 {t_images} 张），请人工核对签章及图片是否合规。',
        })
    elif b_images < t_images:
        findings.append({
            'severity': 'critical',
            'rule_id': 'IMAGE_OR_SEAL_MISSING',
            'message': f'该章节图片/签章数量减少：模板 {t_images} 张 → 我方 {b_images} 张。',
        })

    counts = {'critical': 0, 'manual_review': 0, 'info': 0}
    for f in findings:
        counts[f['severity']] = counts.get(f['severity'], 0) + 1
    if counts['critical']:
        status = 'critical'
    elif counts['manual_review']:
        status = 'review'
    elif fills or added_paragraphs or added_tables:
        status = 'filled'
    else:
        status = 'unchanged'
    return {
        'status': status,
        'findings': findings,
        'rows': rows,
        'fill_count': fills,
        'counts': counts,
        'images': {'template': t_images, 'bid': b_images},
        'template_blocks': len(t_items),
        'bid_blocks': len(b_items),
    }


def build_extra_section(b_blocks, b_sec):
    items, images = collect_content(b_blocks, b_sec, skip_guidance=True)
    rows = []
    added_paragraphs = 0
    added_tables = 0
    for b in items:
        if b['kind'] == 'table':
            added_tables += 1
            add_row(rows, 'table_added', b=b.get('rows', []), nb=b.get('nr', 0), mb=b.get('nc', 0), status='added')
        elif (b.get('images') or 0) > 0 and not b.get('text', '').strip():
            add_row(rows, 'image_added', b_images=b.get('image_urls', []), status='added')
        else:
            added_paragraphs += 1
            add_row(rows, 'added', b=b.get('text', ''), status='added')
    findings = [{
        'severity': 'manual_review',
        'rule_id': 'EXTRA_BID_SECTION',
        'message': f'我方文件中存在模板未定义的章节「{b_sec["title"]}」（{added_paragraphs} 段、{added_tables} 张表），请确认是否为允许补充的内容。',
    }]
    if images:
        findings.append({
            'severity': 'manual_review',
            'rule_id': 'IMAGE_OR_SEAL_ADDED',
            'message': f'该新增章节包含图片/签章 {images} 张，请人工核对。',
        })
    return {
        'status': 'extra',
        'findings': findings,
        'rows': rows,
        'fill_count': 0,
        'counts': {'critical': 0, 'manual_review': len(findings), 'info': 0},
        'images': {'template': 0, 'bid': images},
        'template_blocks': 0,
        'bid_blocks': len(items),
    }


def build_missing_section(t_blocks, t_sec):
    items, images = collect_content(t_blocks, t_sec, skip_guidance=True)
    rows = []
    for b in items:
        if b['kind'] == 'table':
            add_row(rows, 'table_missing', t=b.get('rows', []), md=b.get('nr', 0), nd=b.get('nc', 0), status='missing')
        elif (b.get('images') or 0) > 0 and not b.get('text', '').strip():
            add_row(rows, 'image_missing', t_images=b.get('image_urls', []), status='missing', note='整章缺失')
        else:
            add_row(rows, 'missing', t=b.get('text', ''), status='missing', note='整章缺失')
    if not items and not images:
        # 模板中只有标题的占位章节，投标文件不一定原样保留标题。
        findings = [{
            'severity': 'manual_review',
            'rule_id': 'TEMPLATE_SECTION_MISSING',
            'message': f'模板章节「{t_sec["title"]}」仅有标题、无正文内容，我方文件中未找到该标题，请确认是否需要保留。',
        }]
        counts = {'critical': 0, 'manual_review': 1, 'info': 0}
    else:
        findings = [{
            'severity': 'critical',
            'rule_id': 'TEMPLATE_SECTION_MISSING',
            'message': f'模板要求的章节「{t_sec["title"]}」在我方文件中未找到。',
        }]
        counts = {'critical': 1, 'manual_review': 0, 'info': 0}
    return {
        'status': 'missing',
        'findings': findings,
        'rows': rows,
        'fill_count': 0,
        'counts': counts,
        'images': {'template': images, 'bid': 0},
        'template_blocks': len(items),
        'bid_blocks': 0,
    }


def match_sections_global(t_sections, b_sections):
    mapping = {}
    used = set()
    bid_by_key = {}
    for bi, b in enumerate(b_sections):
        bid_by_key.setdefault(main_title(b['title']), []).append(bi)
    for ti, t in enumerate(t_sections):
        key = main_title(t['title'])
        if not key:
            continue
        for bi in bid_by_key.get(key, []):
            if bi not in used:
                mapping[ti] = bi
                used.add(bi)
                break
    for ti, t in enumerate(t_sections):
        if ti in mapping:
            continue
        t_main = main_title(t['title'])
        if not t_main:
            continue
        for bi, b in enumerate(b_sections):
            if bi in used:
                continue
            if titles_compatible(t_main, main_title(b['title'])):
                mapping[ti] = bi
                used.add(bi)
                break
    while True:
        best = None
        for ti, t in enumerate(t_sections):
            if ti in mapping:
                continue
            t_main = main_title(t['title'])
            if not t_main:
                continue
            for bi, b in enumerate(b_sections):
                if bi in used:
                    continue
                b_main = main_title(b['title'])
                if not b_main:
                    continue
                if t_main in b_main or b_main in t_main:
                    score = 0.9
                else:
                    score = difflib.SequenceMatcher(None, t_main, b_main).ratio()
                if t.get('ord') and t.get('ord') == b.get('ord'):
                    score += 0.05
                if best is None or score > best[0]:
                    best = (score, ti, bi)
        if best is None or best[0] < 0.72:
            break
        _, ti, bi = best
        mapping[ti] = bi
        used.add(bi)
    return mapping

def _title_key(text):
    s = main_title(text)
    return re.sub(r'[【】\[\]（）()]', '', s)


def is_section_title_dup(block, sec):
    if block.get('kind') != 'paragraph':
        return False
    text = block.get('text', '')
    if not text or len(normalize(text)) > 40:
        return False
    return _title_key(text) == _title_key(sec['title'])


def _example_row(row):
    if not row:
        return False
    first = normalize(row[0])
    return first == '示例' or (bool(re.fullmatch(r'…{2,}|\.{3,}', first))
                             and not any(fixed_segments(c) for c in row[1:]))


def _meaningful_rows(rows):
    out = []
    for row in rows or []:
        cells = [normalize(c) for c in row]
        if not any(cells):
            continue
        if _example_row(row):
            continue
        out.append(row)
    return out


def _status_label(status):
    return {
        'critical': '严重风险', 'review': '需人工复核', 'filled': '已按模板填写',
        'unchanged': '未发现改动', 'extra': '模板外新增章节', 'missing': '模板章节缺失',
    }.get(status, status)


def analyze_pair(tender_path, bid_path, asset_dir=None, asset_prefix=''):
    return analyze_volumes(tender_path, [bid_path], asset_dir, asset_prefix)


def analyze_volumes(tender_path, paths, asset_dir=None, asset_prefix='', names=None, progress=None):
    paths = list(paths)
    names = names or [Path(path).name for path in paths]
    if not paths or len(names) != len(paths):
        raise ValueError('请提供投标文件及其对应文件名')

    def notify(fraction, message):
        if progress is not None:
            try:
                progress(max(0.0, min(1.0, fraction)), message)
            except Exception:
                pass

    def read_blocks(path, side, prefix=''):
        ctx = None
        if asset_dir is not None:
            ctx = {'dir': Path(asset_dir) / side, 'prefix': f'{asset_prefix}/{side}',
                   'file_prefix': prefix, 'cache': {}}
        return extract_blocks(Document(str(path)), ctx)

    notify(0.02, '正在读取招标模板并定位格式章节…')
    t_blocks = read_blocks(tender_path, 'tender')
    chap = find_format_chapter(t_blocks)
    if not chap:
        raise ValueError('未在招标文件中自动定位到“投标/响应/应答文件格式”章节')
    t_sections = extract_template_sections(t_blocks, chap)
    if not t_sections:
        raise ValueError('已定位到格式章节，但未能自动拆分出章节条目')
    notify(0.10, f'已识别 {len(t_sections)} 个模板章节，正在读取投标分册…')
    b_blocks, b_sections = [], []
    total_volumes = len(paths)
    for number, (path, name) in enumerate(zip(paths, names), 1):
        notify(0.10 + 0.25*(number-1)/total_volumes, f'正在解析投标分册（{number}/{total_volumes}）：{name}')
        blocks = read_blocks(path, 'bid', f'v{number}_' if len(paths) > 1 else '')
        entries = extract_bid_sections(blocks, t_sections)
        if not entries:
            # One-section volumes may lack a sequence of numbered headings.
            keys = {main_title(t['title']) for t in t_sections}
            hits = [(i, b['text']) for i, b in enumerate(blocks)
                    if b['kind'] == 'paragraph' and not b['style'].lower().startswith('toc')
                    and _is_usable_heading(b['text']) and main_title(b['text']) in keys]
            if len(hits) == 1:
                start, title = hits[0]
                entries = [dict(start=start, end=len(blocks), title=title, ord=_heading_ord(title))]
        if not entries:
            raise ValueError(f'无法识别“{name}”中的投标章节，请检查文件及标题格式')
        offset = len(b_blocks)
        b_blocks.extend(blocks)
        for entry in entries:
            b_sections.append(dict(entry, start=offset + entry['start'], end=offset + entry['end'],
                                   source_file=name, volume=number))
        notify(0.10 + 0.25*number/total_volumes, f'已解析投标分册（{number}/{total_volumes}）：{name}')
    notify(0.38, '正在全局匹配模板与投标章节…')
    section_matches = match_sections_global(t_sections, b_sections)
    notify(0.42, f'已匹配 {len(section_matches)}/{len(t_sections)} 个模板章节，开始逐章核对…')
    used_b = set(section_matches.values())
    sections = []
    findings_all = []
    bid_preview_ranges = []
    matched_count = 0
    missing_count = 0
    extra_count = 0
    filled_sections = 0
    fill_total = 0
    total_sections = len(t_sections)
    for idx, t_sec in enumerate(t_sections):
        notify(0.42 + 0.53*idx/max(1, total_sections),
               f'正在核对模板章节（{idx+1}/{total_sections}）：{t_sec["title"][:40]}')
        b_idx = section_matches.get(idx)
        sec_id = f'sec-{idx + 1:02d}'
        if b_idx is None:
            res = build_missing_section(t_blocks, t_sec)
            missing_count += 1
            title = t_sec['title']
            bid_title = ''
        else:
            b_sec = b_sections[b_idx]
            bid_preview_ranges.append([b_sec['start'], b_sec['end']])
            res = compare_matched_section(t_blocks, b_blocks, t_sec, b_sec)
            matched_count += 1
            title = t_sec['title']
            bid_title = b_sec['title']
            if res['status'] == 'filled':
                filled_sections += 1
        fill_total += res.get('fill_count', 0)
        sec_out = {
            'id': sec_id,
            'index': idx + 1,
            'title': title,
            'template_title': t_sec['title'],
            'bid_title': bid_title,
            'source_file': b_sections[b_idx]['source_file'] if b_idx is not None else '',
            'status': res['status'],
            'status_label': _status_label(res['status']),
            'fill_count': res['fill_count'],
            'counts': res['counts'],
            'images': res['images'],
            'template_blocks': res['template_blocks'],
            'bid_blocks': res['bid_blocks'],
            'findings': res['findings'],
            'rows': res['rows'],
        }
        sections.append(sec_out)
        for finding_index, f in enumerate(res['findings']):
            item = dict(f)
            item['source_file'] = sec_out['source_file']
            item['finding_index'] = finding_index
            item['section_id'] = sec_id
            item['section_title'] = title
            item['section_index'] = idx + 1
            findings_all.append(item)
    notify(0.96, '正在整理模板外章节与汇总风险…')
    for b_idx, b_sec in enumerate(b_sections):
        if b_idx in used_b:
            continue
        res = build_extra_section(b_blocks, b_sec)
        extra_count += 1
        sec_idx = len(sections) + 1
        sec_id = f'sec-{sec_idx:02d}'
        sec_out = {
            'id': sec_id,
            'index': sec_idx,
            'title': b_sec['title'],
            'template_title': '',
            'bid_title': b_sec['title'],
            'source_file': b_sec['source_file'],
            'status': 'extra',
            'status_label': _status_label('extra'),
            'fill_count': 0,
            'counts': res['counts'],
            'images': res['images'],
            'template_blocks': 0,
            'bid_blocks': res['bid_blocks'],
            'findings': res['findings'],
            'rows': res['rows'],
        }
        sections.append(sec_out)
        for finding_index, f in enumerate(res['findings']):
            item = dict(f)
            item['source_file'] = sec_out['source_file']
            item['finding_index'] = finding_index
            item['section_id'] = sec_id
            item['section_title'] = b_sec['title']
            item['section_index'] = sec_idx
            findings_all.append(item)
    critical = sum(1 for f in findings_all if f.get('severity') == 'critical')
    review = sum(1 for f in findings_all if f.get('severity') == 'manual_review')
    info = sum(1 for f in findings_all if f.get('severity') == 'info')
    if critical:
        overall = 'critical'
    elif review:
        overall = 'review_required'
    else:
        overall = 'no_configured_rule_violation'
    order = {'critical': 0, 'manual_review': 1, 'info': 2}
    findings_all.sort(key=lambda f: (order.get(f.get('severity'), 9), f.get('section_index', 999)))
    notify(1.0, '原文结构比对完成')
    return {
        'status': overall,
        'overall_status': overall,
        'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'tender_file': Path(tender_path).name,
        'bid_file': '、'.join(names), 'bid_files': names,
        'format_chapter': {
            'heading': chap['heading'],
            'paragraph_start': chap['paragraph_start'],
            'section_count': len(t_sections),
        },
        'preview_ranges': {
            'tender': [[chap['start'], chap['end']]],
            'bid': sorted(bid_preview_ranges),
        },
        'summary': {
            'template_sections': len(t_sections),
            'matched_sections': matched_count,
            'missing_sections': missing_count,
            'extra_sections': extra_count,
            'filled_sections': filled_sections,
            'fill_count': fill_total,
            'critical': critical,
            'manual_review': review,
            'info': info,
        },
        'sections': sections,
        'findings': findings_all,
    }


def _badge_class(sev):
    return {'critical': 'crit', 'manual_review': 'warn', 'info': 'info'}.get(sev, 'info')


_REPORT_RULE_LABELS = {
    'ADDED_CONTENT': '新增段落', 'EXTRA_BID_SECTION': '模板外章节', 'EXTRA_TABLE_ADDED': '新增表格',
    'BID_SECTION_IMAGE_ONLY': '章节为图片/扫描件',
    'FIELD_VALUE_REVIEW': '填写值复核', 'FIXED_TEXT_CHANGED': '固定文字改动', 'FORMAT_OR_LAYOUT_CHANGED': '排版格式差异',
    'IMAGE_OR_SEAL_ADDED': '图片/签章增加', 'IMAGE_OR_SEAL_MISSING': '图片/签章缺失',
    'PARAGRAPH_EXTRA_TEXT': '段落额外文字', 'SECTION_TITLE_CHANGED': '章节标题改动',
    'SECTION_TITLE_OPTION_CHANGED': '标题选项填写', 'TABLE_ROW_OR_HEADER_CHANGED': '表格行/表头改动',
    'TABLE_STRUCTURE_CHANGED': '表格结构变化', 'TEMPLATE_ITEM_REWRITTEN': '模板条目改写',
    'TEMPLATE_SECTION_MISSING': '模板章节缺失', 'TEMPLATE_TABLE_MISSING': '模板表格缺失',
    'TEMPLATE_TEXT_MISSING': '模板文字缺失',
    'TABLE_LABEL_FILLED': '表格标签后填写',
    'TABLE_FIXED_CELL_CHANGED': '表格固定单元格改动',
    'TABLE_FIXED_CELL_CLEARED': '表格固定单元格被清空',
}
_REPORT_SEV_LABELS = {'critical': '严重', 'manual_review': '复核', 'info': '提示'}


def _parts_html(row, side):
    parts = row.get(side + '_parts')
    if not parts:
        return html.escape(str(row.get(side, '')))
    result = []
    for part in parts:
        text = html.escape(part['text'])
        kind = part['kind']
        if kind in ('fill', 'bad', 'extra'):
            text = f"<span class='seg-{kind}'>{text}</span>"
        result.append(text)
    return ''.join(result)


def render_html(result):
    e = html.escape
    trial = result.get('trial')
    if trial and 'error' in trial:
        visual_guide = f"页面对照失败：{trial['error']}"
    elif trial:
        visual = trial['summary']
        visual_guide = (f"本次启用 LibreOffice 页面对照：模板 {visual['template_pages']} 页、"
                        f"投标文件 {visual['bid_pages']} 页。原页需在工作台章节对照或风险清单点击「查看原页」。")
    else:
        visual_guide = "本次未启用 LibreOffice 页面对照；如需核对原页，可在工作台重新检测时勾选。"
    guide = [
        ('结果概览', '顶部统计模板章节、已匹配、严重风险、人工复核和填写/补充位置。检测结果用于辅助人工复核，不代表合规结论。'),
        ('风险清单', '按规则列出命中项；严重风险需逐项回到原文档核对并使用人工判断。'),
        ('章节对比', '展开章节查看模板与投标逐段对照；红色为固定文字改动或缺失，绿色为填写或补充，可点击定位对应段落。'),
        ('页面对照', visual_guide),
    ]
    css = """
*{box-sizing:border-box}
body{margin:0;background:#f5f7fa;color:#15243c;font-family:'Inter','PingFang SC','Microsoft YaHei UI','Microsoft YaHei',system-ui,sans-serif;font-size:14px;line-height:1.65;-webkit-font-smoothing:antialiased}
a{color:#2056c7}
.topbar{position:sticky;top:0;z-index:20;background:#fff;border-bottom:1px solid #dfe5ed}
.topbar-inner{max-width:1220px;margin:auto;padding:0 24px;height:58px;display:flex;align-items:center;gap:16px}
.brand{display:flex;align-items:center;gap:8px;font-size:16px;font-weight:600;letter-spacing:.3px;white-space:nowrap}
.brand small{font-size:11px;font-weight:600;color:#2056c7;background:#ecf3ff;padding:1px 6px;border-radius:3px;letter-spacing:0}
.meta{flex:1;min-width:0;color:#65758c;font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.help{position:relative;margin-left:auto;flex:0 0 auto}
.help summary{list-style:none;width:30px;height:30px;padding:0;display:grid;place-items:center;border:1px solid #dfe5ed;border-radius:50%;background:#fff;color:#475974;font:600 15px/1 Georgia,serif;cursor:pointer;user-select:none}
.help summary::-webkit-details-marker{display:none}
.help summary:hover,.help[open] summary{border-color:#2056c7;background:#ecf3ff;color:#2056c7}
.guide-panel{position:absolute;right:0;top:calc(100% + 10px);width:340px;max-width:calc(100vw - 32px);background:#fff;border:1px solid #dfe5ed;border-radius:8px;padding:16px;box-shadow:0 10px 28px rgba(21,36,60,.14);z-index:30;white-space:normal;cursor:default}
.guide-panel h3{margin:0 0 10px;font-size:14px;font-weight:600;color:#15243c}
.guide-item{padding:9px 0;border-top:1px solid #dfe5ed}
.guide-item:first-of-type{border-top:0;padding-top:0}
.guide-item b{font-size:13px;color:#15243c}
.guide-item p{margin:4px 0 0;font-size:12px;line-height:1.6;color:#475974}
.wrap{max-width:1220px;margin:0 auto;padding:18px 24px 64px}
.cards{display:grid;grid-template-columns:repeat(5,1fr);gap:1px;background:#dfe5ed;border:1px solid #dfe5ed;border-radius:4px;overflow:hidden}
.card{background:#fff;padding:16px;display:flex;flex-direction:column-reverse;gap:6px}
.card b{font-family:'JetBrains Mono','SFMono-Regular',ui-monospace,Menlo,Consolas,monospace;font-size:24px;font-weight:600;line-height:1.1}
.card small{color:#65758c;font-size:12px;letter-spacing:.02em}
.crit{color:#c0564f}.warn{color:#a8792f}.info{color:#2056c7}
.auto-info{margin:10px 0 14px;background:#f1f5fa;border:1px solid #dfe5ed;border-radius:4px;padding:10px 14px;font-size:12px;color:#475974}
.auto-info b{color:#15243c;font-weight:600}
.panel{background:#fff;border:1px solid #dfe5ed;border-radius:4px;padding:14px 16px;margin:14px 0;box-shadow:0 1px 2px rgba(21,36,60,.04)}
.panel h3{margin:0 0 8px;font-size:15px;font-weight:600;color:#15243c}
.panel h3 span{font-family:'JetBrains Mono','SFMono-Regular',ui-monospace,Menlo,Consolas,monospace;font-size:12px;font-weight:600;color:#65758c;background:#f1f5fa;border-radius:3px;padding:1px 6px;margin-left:4px}
.finding{padding:10px 0;border-bottom:1px solid #edf0f4;font-size:13px}
.finding:last-child{border-bottom:0}
.tag{display:inline-block;padding:1px 8px;border-radius:3px;font-size:11px;margin-right:7px;color:#fff;letter-spacing:.3px;line-height:1.6;white-space:nowrap}
.tag.crit{background:#c0564f}.tag.warn{background:#a8792f}.tag.info{background:#2056c7}
.list-title{font-size:15px;font-weight:600;color:#15243c;margin:18px 0 10px;letter-spacing:.2px}
details.sec{border:1px solid #dfe5ed;border-radius:4px;margin:10px 0;background:#fff;overflow:hidden;box-shadow:0 1px 2px rgba(21,36,60,.04)}
details.sec summary{cursor:pointer;padding:12px 14px;font-weight:600;font-size:14px;color:#15243c;background:#fbfcfe}
details.sec summary .right{float:right;font-weight:400;font-size:12px;color:#65758c;margin-right:10px}
.seg-bad{background:#fbe4e1;color:#a0322c;text-decoration:underline wavy}
.seg-fill{background:#e4f3e4;color:#245932}
.t .seg-fill{background:transparent;border:1px dashed #bbb;color:#666}
.seg-extra{background:#fdf3df;color:#805200}
tr:target{outline:2px solid #2056c7}
table.diff{width:100%;border-collapse:collapse;table-layout:fixed;font-size:12px}
table.diff th,table.diff td{border:1px solid #e8edf4;padding:8px 10px;vertical-align:top;overflow-wrap:anywhere;white-space:pre-wrap}
table.diff th{background:#f5f7fa;text-align:left;color:#475974;font-weight:600;letter-spacing:.3px}
table.diff td.t{width:50%;background:#fff}
table.diff td.b{width:50%;background:#fbfcfe}
tr.filled td.b{background:#f2f8f0}tr.changed td.b{background:#fbf0ee}tr.changed td.t{background:#fbf0ee}
tr.missing td.t{background:#fbf0ee}tr.added td.b{background:#f2f8f0}
table.tbl{border-collapse:collapse;width:100%;font-size:11px}
table.tbl td,table.tbl th{border:1px solid #dfe5ed;padding:5px 7px;vertical-align:top}
table.rowtbl{margin-top:2px;table-layout:fixed}
.tcell.empty{color:#9aa6b6}
.tcell.fill{background:#eef7ee;color:#2f6b3c}
.tcell.bad{background:#fbe4e1;color:#a0322c;font-weight:600}
.tcell.review{background:#fdf3df;color:#8a5a14}
.note{color:#65758c;font-size:11px;margin-top:4px}
.imgs{display:flex;gap:8px;align-items:flex-start;overflow-x:auto;padding-top:6px}
.imgs img{flex:0 0 auto;max-height:150px;width:auto;max-width:100%;border:1px solid #dfe5ed;border-radius:4px;background:#fff;padding:2px}
.imgs img:not(:only-child){max-width:calc(50% - 4px)}
.notice{margin:0 0 12px;padding:10px 14px;border:1px solid #e8c4bf;border-radius:4px;background:#fbf0ee;color:#a0322c;font-size:13px}
@media(max-width:820px){.meta{display:none}.topbar-inner,.wrap{padding-left:14px;padding-right:14px}.cards{grid-template-columns:repeat(2,1fr)}}
@media print{.topbar{display:none}.wrap{padding:0}details.sec{break-inside:avoid}details.sec summary{list-style:none}}
"""
    meta = e(f"招标文件：{result['tender_file']} ｜ 我方文件：{result['bid_file']} ｜ 生成时间：{result['generated_at']}")
    out = [f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>智能比对报告</title><style>{css}</style></head><body>"]
    out.append("<header class='topbar'><div class='topbar-inner'><b class='brand'>智能比对报告 <small>Word</small></b>"
               f"<span class='meta' title='{meta}'>{meta}</span>"
               "<details class='help'><summary aria-label='操作指导' title='操作指导'>?</summary><div class='guide-panel'><h3>操作指导</h3>")
    for title, text in guide:
        out.append(f"<div class='guide-item'><b>{e(title)}</b><p>{e(text)}</p></div>")
    out.append("</div></details></div></header><div class='wrap'>")
    if trial and 'error' in trial:
        out.append(f"<div class='notice'>页面对照失败：{e(trial['error'])}</div>")
    s = result['summary']
    out.append("<div class='cards'>")
    for label, key, cls in [('模板章节', 'template_sections', ''), ('已匹配', 'matched_sections', ''),
                            ('严重风险', 'critical', 'crit'), ('人工复核', 'manual_review', 'warn'),
                            ('填写/补充', 'fill_count', 'info')]:
        out.append(f"<div class='card {cls}'><b>{e(str(s[key]))}</b><small>{label}</small></div>")
    out.append('</div>')
    out.append(f"<div class='auto-info'>自动定位模板章节：<b>{e(result['format_chapter']['heading'])}</b>"
               f"（从第 {result['format_chapter']['paragraph_start']} 段开始，共 {result['format_chapter']['section_count']} 个条目）</div>")
    out.append(f"<div class='panel'><h3>风险清单 <span>{len(result['findings'])}</span></h3>")
    if not result['findings']:
        out.append('<div class="note">未发现需要提示的差异。</div>')
    for f in result['findings']:
        sev = f.get('severity', 'info')
        label = {'critical': '严重', 'manual_review': '复核', 'info': '提示'}.get(sev, sev)
        rule_label = _REPORT_RULE_LABELS.get(f.get('rule_id', ''), '规则核对')
        out.append(f"<div class='finding'><span class='tag {_badge_class(sev)}'>{label}</span>"
                   f"<b>{e(str(f.get('section_title', '')))}</b> · {e(rule_label)}<br>{e(f.get('message', ''))}</div>")
    out.append('</div>')
    out.append("<h2 class='list-title'>章节可视化对比</h2>")
    for sec in result['sections']:
        sev_cls = {'critical': 'crit', 'review': 'warn', 'filled': 'info', 'extra': 'warn', 'missing': 'crit'}.get(sec['status'], 'info')
        out.append(f"<details class='sec' {'open' if sec['status'] in ('critical', 'missing') else ''}><summary>"
                   f"{sec['index']:02d} · {e(sec['title'])} "
                   f"{e(sec.get('source_file', '')) if len(result.get('bid_files', [])) > 1 else ''} "
                   f"<span class='tag {sev_cls}' style='float:right'>{e(sec['status_label'])}</span>"
                   f"<span class='right'>模板 {sec['template_blocks']} 段 / 我方 {sec['bid_blocks']} 段 · 填写 {sec['fill_count']} 处</span></summary>")
        if sec.get('findings'):
            for f in sec['findings']:
                sev = f.get('severity', 'info')
                if f.get('rule_id') == 'FORMAT_OR_LAYOUT_CHANGED' and f.get('detail'):
                    out.append(f"<details class='sec'><summary>排版复核 · {e(f['message'])}</summary>")
                    for change in f['detail']['changes']:
                        index = change['row_index']
                        target = e(f"{sec['id']}-row-{index}")
                        labels = e('、'.join(change['labels']))
                        out.append(f"<div class='finding'><a href='#{target}'>{labels} · {e(change['text'])}</a></div>")
                    out.append("</details>")
                    continue
                out.append(f"<div class='finding' style='margin:0 14px'><span class='tag {_badge_class(sev)}'>{e(_REPORT_SEV_LABELS.get(sev, '提示'))}</span>{e(f.get('message', ''))}</div>")
        out.append("<table class='diff'><tr><th>招标模板原文</th><th>我方投标文件</th></tr>")
        def imgs_html(urls):
            if not urls:
                return ''
            return "<div class='imgs'>" + ''.join(f"<img src='{e(str(u))}' loading='lazy'/>" for u in urls) + "</div>"
        for index, r in enumerate(sec['rows']):
            t = r.get('type')
            if t == 'pair':
                target = e(f"{sec['id']}-row-{index}")
                out.append(f"<tr id='{target}' class='{e(r.get('status', ''))}'><td class='t'>{_parts_html(r, 't')}{imgs_html(r.get('t_images'))}</td>"
                           f"<td class='b'>{_parts_html(r, 'b')}{imgs_html(r.get('b_images'))}"
                           f"{'<div class=\"note\">' + e(str(r.get('note'))) + '</div>' if r.get('note') else ''}</td></tr>")
            elif t == 'added':
                out.append(f"<tr class='added'><td class='t'><span class='note'>（模板无）</span></td>"
                           f"<td class='b'>{e(str(r.get('b', '')))}</td></tr>")
            elif t == 'missing':
                out.append(f"<tr class='missing'><td class='t'>{e(str(r.get('t', '')))}"
                           f"{'<div class=\"note\">' + e(str(r.get('note'))) + '</div>' if r.get('note') else ''}</td>"
                           f"<td class='b'><span class='note'>（我方无）</span></td></tr>")
            elif t in ('image_pair', 'image_added', 'image_missing'):
                left = imgs_html(r.get('t_images')) or "<span class='note'>（模板无）</span>"
                right = imgs_html(r.get('b_images')) or "<span class='note'>（我方无）</span>"
                note = f"<div class='note'>{e(str(r.get('note')))}</div>" if r.get('note') else ''
                out.append(f"<tr class='{e(r.get('status', ''))}'><td class='t'>{left}</td><td class='b'>{right}{note}</td></tr>")
            elif t == 'table_row':
                def row_cells(cells, side, hint):
                    if not cells:
                        return f"<span class='note'>{hint}</span>"
                    out_cells = []
                    col = 1
                    for c in cells:
                        if c['col'] > col:
                            out_cells.append(f"<td colspan='{c['col'] - col}'></td>")
                        col = c['col'] + c['span']
                        attrs = f"class='tcell {side} {e(str(c.get('kind', '')))}'"
                        if c.get('span', 1) > 1:
                            attrs += f" colspan='{c['span']}'"
                        out_cells.append(f"<td {attrs}>{e(str(c.get('value', '')))}</td>")
                    if col <= r['cols']:
                        out_cells.append(f"<td colspan='{r['cols'] - col + 1}'></td>")
                    number = r.get(side + '_row', r.get('row'))
                    label = f"<span class='note'>行 {e(str(number))}</span>"
                    return label + "<table class='tbl rowtbl'><tr>" + ''.join(out_cells) + "</tr></table>"
                left = row_cells(r.get('t_cells') or [], 't', '（模板无此行）')
                right = row_cells(r.get('b_cells') or [], 'b', '（我方无此行）')
                note = f"<div class='note'>{e(str(r.get('note')))}</div>" if r.get('note') else ''
                out.append(f"<tr class='{e(r.get('status', ''))}'><td class='t'>{left}</td><td class='b'>{right}{note}</td></tr>")
            elif t in ('table_pair', 'table_missing', 'table_added'):
                def render_tbl(rows):
                    return "<table class='tbl'>" + ''.join('<tr>' + ''.join(f'<td>{e(str(c))}</td>' for c in row) + '</tr>' for row in rows) + '</table>'
                left = render_tbl(r.get('t', [])) if t != 'table_added' else '<span class="note">（模板无）</span>'
                right = render_tbl(r.get('b', [])) if t != 'table_missing' else '<span class="note">（我方无）</span>'
                out.append(f"<tr class='{e(r.get('status', ''))}'><td class='t'>{left}</td><td class='b'>{right}</td></tr>")
        out.append('</table></details>')
    out.append('</div></body></html>')
    return ''.join(out)
