from pathlib import Path
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.oxml.ns import qn
import re, difflib, html, time, mimetypes, base64
from io import BytesIO

CN_DIGITS = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
TITLE_RE = re.compile(r'^([一二三四五六七八九十]+)、\s*(.+)$')
NUM_TITLE_RE = re.compile(r'^(\d+)[.．、]\s*(.+)$')
PART_DIVIDER_RE = re.compile(r'^第[一二三四五六七八九十]+(?:部分|分册|篇)')
CHAPTER_RE = re.compile(r'^第([一二三四五六七八九十百]+)章')
FORMAT_CHAPTER_RE = re.compile(r'^第[一二三四五六七八九十百]+章.*(投标|响应|应答)?文件格式')
BRACKET_RE = re.compile(r'【[^】]{0,160}】')
PAREN_RE = re.compile(r'[（(]([^（）()]{0,60})[）)]')
BLANK_RE = re.compile(r'[\s\u3000_＿]+|…{2,}|\.{3,}')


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


def strip_tags(text):
    if not text:
        return ''
    s = str(text).replace('\xa0', ' ')
    if '">' in s:
        s = s.split('">', 1)[1]
    if '<' in s:
        s = re.sub(r'<br\s*/?>', '\n', s, flags=re.I)
        s = re.sub(r'<[^>]+>', '', s)
        if re.search(r'<[A-Za-z]', s):
            s = re.sub(r'<[A-Za-z][^<>]*', '', s)
    return s


def clean_text(text):
    s = strip_tags(text or '').replace('\u200b', '').replace('\ufeff', '')
    return re.sub(r'[ \t\r]+', ' ', s).strip()


def normalize(text):
    s = strip_tags(text or '')
    s = s.replace('\u3000', '').replace('\xa0', '').replace('\ufeff', '').replace('\u200b', '')
    s = re.sub(r'\s+', '', s)
    return s


def is_fillable_paren(content):
    c = re.sub(r'\s+', '', content or '')
    if not c:
        return True
    if re.search(r'(XX|xx|××|填写|示例|……|\.\.\.|＿|_)', c):
        return True
    if c in ('如有', '如无', '不涉及', '无'):
        return True
    if '¥' in c or '￥' in c:
        return True
    if re.fullmatch(r'[年月日\d\.\-/至到]+', c) and re.search(r'[年月日]', c):
        return True
    if c in ('大写', '小写'):
        return False
    if re.fullmatch(r'[0-9０-９]+[\.、]?', c):
        return False
    if re.fullmatch(r'[一二三四五六七八九十百]+', c):
        return False
    if re.fullmatch(r'[A-Za-z][\.、]?', c):
        return False
    fixed_hints = ('盖章', '公章', '签字', '签名', '以下称', '详见', '参见', '按', '规定', '要求',
                   '包括', '同时', '如提供', '如为', '为准', '复印件', '扫描件', '加盖', '盖人名章', '签章')
    if any(k in c for k in fixed_hints):
        return False
    keywords = ('项目名称', '项目编号', '采购人', '供应商名称', '投标人名称', '应答人名称', '响应人名称',
                '姓名', '名称', '编号', '地址', '电话', '邮箱', '日期', '金额', '受益人', '印章名称',
                '开立人', '法定代表人', '负责人', '委托代理人', '代理人', '授权', '职务', '性别', '年龄',
                '标段', '包号', '折扣', '税率', '品牌', '型号', '产地', '数量', '单价', '合计', '总价',
                '报价', '工期', '交货期', '有效期', '服务期', '区域', '单位', '公司', '比例', '份额',
                '户名', '开户行', '账号', '联系人', '联系方式', '所投', '承诺', '偏离', '页码')
    if any(k in c for k in keywords):
        return True
    return False


def fixed_segments(text):
    s = strip_tags(text or '').replace('\xa0', ' ')
    parts = []
    last = 0
    for m in re.finditer(r'【[^】]{0,160}】|[（(][^（）()]{0,60}[）)]', s):
        token = m.group(0)
        if token.startswith('【'):
            is_ph = True
        else:
            inner = PAREN_RE.match(token).group(1)
            is_ph = is_fillable_paren(inner)
        if is_ph:
            parts.append(s[last:m.start()])
            last = m.end()
        # fixed parenthesis stays in the surrounding raw segment
    parts.append(s[last:])
    segs = []
    for part in parts:
        for sub in BLANK_RE.split(part):
            n = normalize(sub)
            if n:
                segs.append(n)
    return segs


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
DISPLAY_SPLIT_RE = re.compile(r'([\s\u3000_＿]+|…{2,}|\.{3,})')


def paragraph_tokens(text):
    s = strip_tags(text or '').replace('\xa0', ' ')
    tokens = []
    last = 0
    for m in PLACEHOLDER_TOKEN_RE.finditer(s):
        token = m.group(0)
        if token.startswith('【'):
            is_ph = True
        else:
            inner = PAREN_RE.match(token).group(1)
            is_ph = is_fillable_paren(inner)
        if not is_ph:
            continue
        if m.start() > last:
            chunk = s[last:m.start()]
            if chunk:
                tokens.append({'kind': 'fixed', 'text': chunk})
        tokens.append({'kind': 'fill', 'text': token})
        last = m.end()
    if last < len(s):
        chunk = s[last:]
        if chunk:
            tokens.append({'kind': 'fixed', 'text': chunk})
    return tokens


def segments_from_tokens(tokens):
    segs = []
    for tok in tokens:
        if tok['kind'] != 'fixed':
            continue
        for sub in BLANK_RE.split(tok['text']):
            n = normalize(sub)
            if n:
                segs.append(n)
    return segs


def normalize_with_positions(text):
    raw = strip_tags(text or '').replace('\xa0', ' ').replace('\u200b', '')
    chars = []
    ends = []
    for i, ch in enumerate(raw):
        if ch.isspace() or ch in '\ufeff':
            continue
        chars.append(ch)
        ends.append(i + 1)
    return ''.join(chars), ends, raw


def _split_fixed_display(text, b_norm):
    parts = []
    for piece in DISPLAY_SPLIT_RE.split(text or ''):
        if not piece:
            continue
        n = normalize(piece)
        if not n:
            parts.append({'kind': 'fixed', 'text': piece})
        elif n in b_norm:
            parts.append({'kind': 'fixed', 'text': piece})
        else:
            parts.append({'kind': 'bad', 'text': piece})
    return parts


def analyze_paragraph_match(t_text, b_text):
    tokens = paragraph_tokens(t_text)
    segs = segments_from_tokens(tokens)
    b_norm, b_ends, b_raw = normalize_with_positions(b_text)
    if not b_norm:
        return None
    matches = []
    cursor = 0
    for seg in segs:
        pos = b_norm.find(seg, cursor)
        if pos < 0:
            return None
        orig_start = 0 if pos == 0 else b_ends[pos - 1]
        orig_end = b_ends[pos + len(seg) - 1]
        matches.append((seg, orig_start, orig_end))
        cursor = pos + len(seg)
    t_parts = []
    for tok in tokens:
        if tok['kind'] == 'fill':
            t_parts.append({'kind': 'fill', 'text': clean_text(tok['text'])})
        else:
            for piece in DISPLAY_SPLIT_RE.split(tok['text']):
                if not piece:
                    continue
                n = normalize(piece)
                if not n:
                    if piece.strip():
                        t_parts.append({'kind': 'fill', 'text': piece.strip()})
                    continue
                t_parts.append({'kind': 'fixed', 'text': piece})
    if not segs:
        return {
            'status': 'same' if normalize(t_text) == normalize(b_text) else 'filled',
            't_parts': t_parts,
            'b_parts': [{'kind': 'fill', 'text': clean_text(b_text)}],
            'has_extra': False,
        }
    b_parts = []
    prev_end = 0
    for idx, (seg, orig_start, orig_end) in enumerate(matches):
        gap = b_raw[prev_end:orig_start]
        gap_text = gap.strip()
        if gap_text:
            b_parts.append({'kind': 'fill', 'text': gap_text})
        b_parts.append({'kind': 'fixed', 'text': b_raw[orig_start:orig_end]})
        prev_end = orig_end
    tail = b_raw[prev_end:].strip()
    t_clean = clean_text(t_text)
    trailing_editable = bool(tokens) and (tokens[-1]['kind'] == 'fill' or t_clean.endswith(('：', ':')))
    has_extra = False
    if tail:
        if trailing_editable:
            b_parts.append({'kind': 'fill', 'text': tail})
        else:
            b_parts.append({'kind': 'extra', 'text': tail})
            has_extra = True
    if any(p['kind'] == 'extra' for p in b_parts):
        has_extra = True
    return {
        'status': 'same' if normalize(t_text) == normalize(b_text) else 'filled',
        't_parts': t_parts,
        'b_parts': b_parts,
        'has_extra': has_extra,
    }


def build_changed_parts(t_text, b_text):
    b_norm = normalize(b_text)
    t_parts = []
    for tok in paragraph_tokens(t_text):
        if tok['kind'] == 'fill':
            t_parts.append({'kind': 'fill', 'text': clean_text(tok['text'])})
        else:
            t_parts.extend(_split_fixed_display(tok['text'], b_norm))
    return t_parts, [{'kind': 'bad', 'text': clean_text(b_text)}]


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


def paragraph_signature(p, normal_style):
    pf = p.paragraph_format
    st = p.style
    run = next((r for r in p.runs if (r.text or '').strip()), None)
    sig = {
        'align': str(pf.alignment) if pf.alignment is not None else '',
        'first_indent': round(pf.first_line_indent.pt, 1) if pf.first_line_indent else None,
        'line_spacing': str(pf.line_spacing) if pf.line_spacing is not None else '',
    }
    if run is not None:
        size = run.font.size or (st.font.size if st and st.font else None) or (normal_style.font.size if normal_style else None)
        name = run.font.name or (st.font.name if st and st.font else None)
        sig.update({
            'bold': bool(_resolve(run.bold, st.font.bold if st and st.font else None)),
            'italic': bool(_resolve(run.italic, st.font.italic if st and st.font else None)),
            'underline': bool(_resolve(run.underline, st.font.underline if st and st.font else None)),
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
        name = f'img_{len(cache) + 1:03d}.{ext}'
        (target_dir / name).write_bytes(data)
        url = f'{ctx["prefix"]}/{name}'
    else:
        url = f'data:{mime};base64,' + base64.b64encode(data).decode('ascii')
    cache[rid] = url
    return url


def extract_blocks(doc, image_ctx=None):
    normal_style = doc.styles['Normal'] if 'Normal' in [s.name for s in doc.styles] else None
    blocks = []
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn('w:p'):
            p = Paragraph(child, doc)
            text = clean_text(p.text)
            rids = _element_image_rids(child)
            image_urls = []
            if image_ctx is not None:
                for rid in rids:
                    url = _image_url_for_rid(doc, rid, image_ctx)
                    if url:
                        image_urls.append(url)
            blocks.append({
                'kind': 'paragraph',
                'style': p.style.name if p.style else '',
                'text': text,
                'norm': normalize(text),
                'images': len(rids),
                'image_urls': image_urls,
                'fmt': paragraph_signature(p, normal_style),
            })
        elif child.tag == qn('w:tbl'):
            t = Table(child, doc)
            rows = [[clean_text(c.text) for c in r.cells] for r in t.rows]
            rids = _element_image_rids(child)
            image_count = len(rids)
            image_urls = []
            if image_ctx is not None:
                for rid in rids:
                    url = _image_url_for_rid(doc, rid, image_ctx)
                    if url:
                        image_urls.append(url)
            ncols = max((len(r) for r in rows), default=0)
            blocks.append({
                'kind': 'table',
                'rows': rows,
                'nr': len(rows),
                'nc': ncols,
                'images': image_count,
                'image_urls': image_urls,
                'text': '',
                'norm': '',
                'fmt': {},
            })
    return blocks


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
        return None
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
    cands = _candidate_sections(blocks, start, end)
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
    in_guidance = False
    images = 0
    for i in range(sec['start'] + 1, sec['end']):
        b = blocks[i]
        images += int(b.get('images') or 0)
        if b['kind'] == 'table':
            in_guidance = False
            if b.get('nr', 0) > 0:
                items.append(b)
            continue
        text = b.get('text', '')
        if not text.strip() and (b.get('images') or 0) > 0:
            items.append(b)
            continue
        if skip_guidance and is_guidance(text):
            in_guidance = True
            continue
        if in_guidance:
            continue
        if text.strip():
            items.append(b)
    return items, images


def table_score(tb, bb):
    if not tb.get('rows') or not bb.get('rows'):
        return 0.0
    th = normalize('|'.join(tb['rows'][0]))
    bh = normalize('|'.join(bb['rows'][0]))
    if not th or not bh:
        return 0.0
    if th == bh:
        label = th
        base = 1.0
    else:
        label = bh
        base = difflib.SequenceMatcher(None, th, bh).ratio()
    tl = {normalize(r[0]) for r in tb['rows'] if r and r[0].strip()}
    bl = {normalize(r[0]) for r in bb['rows'] if r and r[0].strip()}
    shared = len(tl & bl)
    bonus = (shared / max(1, len(tl))) * 0.7 if tl else 0
    return max(base, bonus)


def compare_table_rows(tb, bb):
    findings = []
    fills = 0
    used = set()
    brows = bb.get('rows', [])
    for row in tb.get('rows', []):
        if not row:
            continue
        first = normalize(row[0])
        if first in ('示例', '……', '...', ''):
            continue
        fixed = []
        for ci, cell in enumerate(row):
            c_norm = normalize(cell)
            if c_norm in ('……', '...', '示例'):
                continue
            segs = fixed_segments(cell)
            if segs:
                fixed.append((ci, segs, c_norm))
        if not fixed:
            continue
        if len(fixed) == 1 and fixed[0][0] == 0 and re.fullmatch(r'\d+', fixed[0][2]):
            continue
        matched_idx = None
        for bi, brow in enumerate(brows):
            if bi in used:
                continue
            ok = True
            for ci, segs, _ in fixed:
                if ci >= len(brow) or not segments_match(segs, normalize(brow[ci])):
                    ok = False
                    break
            if ok:
                matched_idx = bi
                break
        if matched_idx is None:
            snippet = ' | '.join(x for x in row if x)[:90]
            findings.append({
                'severity': 'critical',
                'rule_id': 'TABLE_ROW_OR_HEADER_CHANGED',
                'message': f'表格固定行缺失或被修改：{snippet}',
            })
        else:
            used.add(matched_idx)
            brow = brows[matched_idx]
            for ci, cell in enumerate(row):
                if ci < len(brow) and not normalize(cell) and normalize(brow[ci]):
                    fills += 1
    return findings, fills


def compare_formats(t_sig, b_sig):
    keys = ('align', 'first_indent', 'line_spacing', 'bold', 'italic', 'underline', 'font', 'size')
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
        if t_main == b_main:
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

    j = 0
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

    for ti, tb in enumerate(t_items):
        if tb['kind'] == 'table':
            best_k = None
            best_score = 0.0
            for k in range(j, len(b_items)):
                if b_items[k]['kind'] != 'table':
                    continue
                sc = table_score(tb, b_items[k])
                if sc > best_score:
                    best_score, best_k = sc, k
            if best_k is None or best_score < 0.55:
                missing_tables += 1
                findings.append({
                    'severity': 'critical',
                    'rule_id': 'TEMPLATE_TABLE_MISSING',
                    'message': f'模板中的表格（{tb.get("nr", 0)}行×{tb.get("nc", 0)}列）在我方对应章节中未找到。',
                })
                add_row(rows, 'table_missing', t=tb.get('rows', []), md=tb.get('nr', 0), nd=tb.get('nc', 0), status='missing')
                continue
            for k in range(j, best_k):
                add_bid_extra(b_items[k])
            bb = b_items[best_k]
            t_findings, t_fills = compare_table_rows(tb, bb)
            findings.extend(t_findings)
            fills += t_fills
            status = 'same' if tb.get('rows') == bb.get('rows') else 'filled'
            t_meaningful = len(_meaningful_rows(tb.get('rows', [])))
            structure_changed = t_meaningful != bb.get('nr', 0) or tb.get('nc') != bb.get('nc')
            if structure_changed:
                status = 'changed'
                findings.append({
                    'severity': 'manual_review',
                    'rule_id': 'TABLE_STRUCTURE_CHANGED',
                    'message': f'表格行列数与模板不同：模板有效 {t_meaningful}行×{tb.get("nc")}列 → 我方 {bb.get("nr")}行×{bb.get("nc")}列，请核对是否仅因填写/增补行。',
                })
            add_row(rows, 'table_pair', t=tb.get('rows', []), b=bb.get('rows', []),
                    md=tb.get('nr', 0), nd=tb.get('nc', 0), mb=bb.get('nr', 0), nb=bb.get('nc', 0), status=status)
            j = best_k + 1
            continue

        # Image-only template paragraph
        t_text = tb.get('text', '')
        t_norm = tb.get('norm', '')
        if not t_text.strip() and (tb.get('images') or 0) > 0:
            matched_k = None
            for k in range(j, len(b_items)):
                bb = b_items[k]
                if bb['kind'] != 'paragraph':
                    continue
                if not bb.get('text', '').strip() and (bb.get('images') or 0) > 0:
                    matched_k = k
                    break
            if matched_k is not None:
                for k in range(j, matched_k):
                    add_bid_extra(b_items[k])
                bb = b_items[matched_k]
                t_imgs = tb.get('image_urls', [])
                b_imgs = bb.get('image_urls', [])
                same = (tb.get('images') or 0) == (bb.get('images') or 0)
                add_row(rows, 'image_pair', t_images=t_imgs, b_images=b_imgs,
                        status='same' if same else 'filled', note='' if same else '图片数量不同')
                j = matched_k + 1
            else:
                add_row(rows, 'image_missing', t_images=tb.get('image_urls', []), status='missing', note='模板图片/签章缺失')
            continue

        segs = fixed_segments(t_text)
        matched_k = None
        for k in range(j, len(b_items)):
            bb = b_items[k]
            if bb['kind'] != 'paragraph':
                continue
            if not bb.get('norm', '') and (bb.get('images') or 0) > 0:
                continue
            if segments_match(segs, bb.get('norm', '')):
                matched_k = k
                break
        if matched_k is not None:
            for k in range(j, matched_k):
                add_bid_extra(b_items[k])
            bb = b_items[matched_k]
            b_text = bb.get('text', '')
            parsed = analyze_paragraph_match(t_text, b_text)
            t_parts = parsed['t_parts'] if parsed else None
            b_parts = parsed['b_parts'] if parsed else None
            if parsed and parsed.get('has_extra'):
                add_extra = next((p['text'] for p in parsed['b_parts'] if p['kind'] == 'extra'), '')
                findings.append({
                    'severity': 'manual_review',
                    'rule_id': 'PARAGRAPH_EXTRA_TEXT',
                    'message': f'段落固定文字之外新增了内容："{add_extra[:80]}"（模板：{t_text[:60]}）',
                })
            if t_norm == bb.get('norm', ''):
                add_row(rows, 'pair', t=t_text, b=b_text, status='same', t_parts=t_parts, b_parts=b_parts, **image_kwargs(tb, bb))
            else:
                fills += 1
                add_row(rows, 'pair', t=t_text, b=b_text, status='filled', note='按模板填写', t_parts=t_parts, b_parts=b_parts, **image_kwargs(tb, bb))
            diffs = compare_formats(tb.get('fmt', {}), bb.get('fmt', {}))
            if diffs and t_norm == bb.get('norm', ''):
                format_changes.append({'text': t_text[:40], 'fields': diffs})
            j = matched_k + 1
            continue

        # Try to find a tampered paragraph with high similarity
        best_k = None
        best_ratio = 0.0
        seg_chars = sum(len(s) for s in segs)
        for k in range(j, len(b_items)):
            bb = b_items[k]
            if bb['kind'] != 'paragraph':
                continue
            if not bb.get('norm', '') and (bb.get('images') or 0) > 0:
                continue
            b_norm = bb.get('norm', '')
            ratio = difflib.SequenceMatcher(None, t_norm, b_norm).ratio()
            covered = sum(len(s) for s in segs if s in b_norm)
            if seg_chars and covered >= 8:
                coverage = covered / seg_chars
                if coverage >= 0.6:
                    ratio = max(ratio, 0.63)
            if ratio > best_ratio:
                best_ratio, best_k = ratio, k
        if best_k is not None and best_ratio >= 0.62:
            for k in range(j, best_k):
                add_bid_extra(b_items[k])
            bb = b_items[best_k]
            missing_segs = [s for s in segs if s not in bb.get('norm', '')]
            findings.append({
                'severity': 'critical',
                'rule_id': 'FIXED_TEXT_CHANGED',
                'message': f'固定文字被修改："{t_text[:80]}" → "{bb.get("text", "")[:80]}"',
                'detail': {'missing_fixed_text': missing_segs[:6]} if missing_segs else None,
            })
            t_parts, b_parts = build_changed_parts(t_text, bb.get('text', ''))
            add_row(rows, 'pair', t=t_text, b=bb.get('text', ''), status='changed', note='固定文字被改', t_parts=t_parts, b_parts=b_parts, **image_kwargs(tb, bb))
            diffs = compare_formats(tb.get('fmt', {}), bb.get('fmt', {}))
            if diffs:
                format_changes.append({'text': t_text[:40], 'fields': diffs})
            j = best_k + 1
            continue

        # Template paragraph missing
        is_short_heading = len(t_norm) <= 12 and not any(ch in t_text for ch in '。；，：:,')
        if is_short_heading:
            findings.append({
                'severity': 'manual_review',
                'rule_id': 'TEMPLATE_ITEM_REWRITTEN',
                'message': f'模板条目未直接保留（可能被改写或展开）："{t_text[:60]}"',
            })
            add_row(rows, 'missing', t=t_text, status='missing', note='条目被改写/展开')
        else:
            findings.append({
                'severity': 'critical',
                'rule_id': 'TEMPLATE_TEXT_MISSING',
                'message': f'模板固定内容在我方文件中缺失："{t_text[:90]}"',
            })
            add_row(rows, 'missing', t=t_text, status='missing', note='固定内容缺失')

    # Remaining bid content is added
    for k in range(j, len(b_items)):
        add_bid_extra(b_items[k])

    if added_tables:
        findings.append({
            'severity': 'manual_review',
            'rule_id': 'EXTRA_TABLE_ADDED',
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
            'message': f'该章节在模板之外新增了 {added_paragraphs} 段内容，请确认属于填写/补充材料而非擅自增加。',
        })
    if format_changes:
        sample = '；'.join(f'{c["text"]}({",".join(c["fields"])})' for c in format_changes[:3])
        findings.append({
            'severity': 'manual_review',
            'rule_id': 'FORMAT_OR_LAYOUT_CHANGED',
            'message': f'检测到 {len(format_changes)} 处段落排版属性（字体/字号/缩进/行距/对齐）与模板不同：{sample}',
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
    findings = [{
        'severity': 'critical',
        'rule_id': 'TEMPLATE_SECTION_MISSING',
        'message': f'模板要求的章节「{t_sec["title"]}」在我方文件中未找到。',
    }]
    return {
        'status': 'missing',
        'findings': findings,
        'rows': rows,
        'fill_count': 0,
        'counts': {'critical': 1, 'manual_review': 0, 'info': 0},
        'images': {'template': images, 'bid': 0},
        'template_blocks': len(items),
        'bid_blocks': 0,
    }


def match_bid_section(t_sec, bid_sections, used):
    t_main = main_title(t_sec['title'])
    best = None
    best_score = 0.0
    for idx, b in enumerate(bid_sections):
        if idx in used:
            continue
        b_main = main_title(b['title'])
        score = 0.0
        if b_main == t_main:
            score += 2.0
        elif t_main and (t_main in b_main or b_main in t_main):
            score += 0.8
        else:
            score += difflib.SequenceMatcher(None, t_main, b_main).ratio()
        if t_sec['ord'] == b['ord']:
            score += 1.0
        if score > best_score:
            best_score, best = score, idx
    if best is not None and best_score >= 1.2:
        return best
    return None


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


def _meaningful_rows(rows):
    out = []
    for row in rows or []:
        cells = [normalize(c) for c in row]
        if not any(cells):
            continue
        if cells[0] in ('示例', '……', '...'):
            continue
        out.append(row)
    return out


def _status_label(status):
    return {
        'critical': '严重风险', 'review': '需人工复核', 'filled': '已按模板填写',
        'unchanged': '未发现改动', 'extra': '模板外新增章节', 'missing': '模板章节缺失',
    }.get(status, status)


def analyze_pair(tender_path, bid_path, asset_dir=None, asset_prefix=''):
    tender_doc = Document(str(tender_path))
    bid_doc = Document(str(bid_path))
    t_ctx = None
    b_ctx = None
    if asset_dir is not None:
        base = Path(asset_dir)
        t_ctx = {'dir': base / 'tender', 'prefix': f'{asset_prefix}/tender', 'cache': {}}
        b_ctx = {'dir': base / 'bid', 'prefix': f'{asset_prefix}/bid', 'cache': {}}
    t_blocks = extract_blocks(tender_doc, t_ctx)
    b_blocks = extract_blocks(bid_doc, b_ctx)
    chap = find_format_chapter(t_blocks)
    if not chap:
        raise ValueError('未在招标文件中自动定位到“投标/响应/应答文件格式”章节')
    t_sections = extract_template_sections(t_blocks, chap)
    if not t_sections:
        raise ValueError('已定位到格式章节，但未能自动拆分出章节条目')
    b_sections = extract_bid_sections(b_blocks, t_sections)
    section_matches = match_sections_global(t_sections, b_sections)
    used_b = set(section_matches.values())
    sections = []
    findings_all = []
    bid_preview_ranges = []
    matched_count = 0
    missing_count = 0
    extra_count = 0
    filled_sections = 0
    fill_total = 0
    for idx, t_sec in enumerate(t_sections):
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
        for f in res['findings']:
            item = dict(f)
            item['section_id'] = sec_id
            item['section_title'] = title
            item['section_index'] = idx + 1
            findings_all.append(item)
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
        for f in res['findings']:
            item = dict(f)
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
    return {
        'status': overall,
        'overall_status': overall,
        'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'tender_file': Path(tender_path).name,
        'bid_file': Path(bid_path).name,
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


def _preview_css():
    return """
*{box-sizing:border-box}
body{margin:0;padding:18px 22px 40px;background:#fff;color:#1f2a33;font-family:'Microsoft YaHei','SimSun',Arial,sans-serif;font-size:13px;line-height:1.75}
p{margin:0 0 7px;white-space:pre-wrap;overflow-wrap:anywhere}
p.heading1{font-size:17px;font-weight:700;color:#163b57;margin:18px 0 10px;padding:6px 10px;background:#eef5fa;border-left:4px solid #2d6f99;border-radius:0 6px 6px 0}
p.heading{font-size:15px;font-weight:700;color:#1d4562;margin:14px 0 8px}
p.center{text-align:center}
p.right{text-align:right}
p.img-p{margin:8px 0}
img{max-width:100%;height:auto;display:block;margin:4px 0;border:1px solid #e5ebef;border-radius:3px}
table{border-collapse:collapse;width:100%;margin:8px 0 14px;font-size:12px}
td{border:1px solid #bccbd7;padding:4px 6px;vertical-align:top;overflow-wrap:anywhere;white-space:pre-wrap}
tr:first-child td{background:#f2f7fa;font-weight:600}
"""


def build_docx_preview(docx_path, assets_dir, asset_prefix, ranges=None):
    doc = Document(str(docx_path))
    assets_dir.mkdir(parents=True, exist_ok=True)
    cache = {}
    range_list = [(int(a), int(b)) for a, b in (ranges or [])]

    def in_range(idx):
        if not range_list:
            return True
        return any(a <= idx < b for a, b in range_list)

    def image_tags(element):
        rids = []
        try:
            for blip in element.findall('.//' + qn('a:blip')):
                rid = blip.get(qn('r:embed'))
                if rid:
                    rids.append(rid)
        except Exception:
            pass
        try:
            for im in element.findall('.//' + qn('v:imagedata')):
                rid = im.get(qn('r:id'))
                if rid:
                    rids.append(rid)
        except Exception:
            pass
        out = []
        for rid in rids:
            part = doc.part.related_parts.get(rid)
            if part is None:
                continue
            if rid not in cache:
                ctype = getattr(part, 'content_type', '') or ''
                ext = mimetypes.guess_extension(ctype) or ''
                if not ext:
                    ext = Path(str(getattr(part, 'partname', ''))).suffix
                if not ext:
                    ext = '.png'
                name = f'img_{len(cache) + 1:03d}{ext}'
                try:
                    (assets_dir / name).write_bytes(part.blob)
                except Exception:
                    continue
                cache[rid] = f'{asset_prefix}/{name}'
            out.append(f'<img src="{html.escape(cache[rid])}" alt="image"/>')
        return ''.join(out)

    parts = []
    children = [c for c in doc.element.body.iterchildren() if c.tag in (qn('w:p'), qn('w:tbl'))]
    for block_idx, child in enumerate(children):
        if not in_range(block_idx):
            continue
        if child.tag == qn('w:p'):
            p = Paragraph(child, doc)
            raw = (p.text or '').replace('\u200b', '').strip('\n')
            imgs = image_tags(child)
            if not raw.strip() and not imgs:
                continue
            classes = []
            style = p.style.name if p.style else ''
            if style.lower().startswith('heading') or '标题' in style:
                classes.append('heading1' if style.endswith('1') or '1' in style else 'heading')
            if p.alignment is not None:
                al = str(p.alignment).lower()
                if 'center' in al:
                    classes.append('center')
                elif 'right' in al:
                    classes.append('right')
            if raw.strip():
                content = html.escape(raw).replace('\n', '<br>')
                parts.append(f'<p class="{" ".join(classes)}">{content}</p>')
            if imgs:
                parts.append(f'<p class="img-p">{imgs}</p>')
        elif child.tag == qn('w:tbl'):
            t = Table(child, doc)
            rows_html = []
            for row in t.rows:
                cells = []
                for cell in row.cells:
                    texts = [(p.text or '').replace('\u200b', '').strip() for p in cell.paragraphs]
                    ctext = '\n'.join(x for x in texts if x)
                    cimgs = image_tags(cell._tc)
                    content = html.escape(ctext).replace('\n', '<br>')
                    cells.append(f'<td>{content}{cimgs}</td>')
                rows_html.append('<tr>' + ''.join(cells) + '</tr>')
            parts.append('<table>' + ''.join(rows_html) + '</table>')
    return f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>{_preview_css()}</style></head><body>{"".join(parts)}</body></html>'


def _badge_class(sev):
    return {'critical': 'crit', 'manual_review': 'warn', 'info': 'info'}.get(sev, 'info')


_REPORT_RULE_LABELS = {
    'ADDED_CONTENT': '新增段落', 'EXTRA_BID_SECTION': '模板外章节', 'EXTRA_TABLE_ADDED': '新增表格',
    'FIXED_TEXT_CHANGED': '固定文字改动', 'FORMAT_OR_LAYOUT_CHANGED': '排版格式差异',
    'IMAGE_OR_SEAL_ADDED': '图片/签章增加', 'IMAGE_OR_SEAL_MISSING': '图片/签章缺失',
    'PARAGRAPH_EXTRA_TEXT': '段落额外文字', 'SECTION_TITLE_CHANGED': '章节标题改动',
    'SECTION_TITLE_OPTION_CHANGED': '标题选项填写', 'TABLE_ROW_OR_HEADER_CHANGED': '表格行/表头改动',
    'TABLE_STRUCTURE_CHANGED': '表格结构变化', 'TEMPLATE_ITEM_REWRITTEN': '模板条目改写',
    'TEMPLATE_SECTION_MISSING': '模板章节缺失', 'TEMPLATE_TABLE_MISSING': '模板表格缺失',
    'TEMPLATE_TEXT_MISSING': '模板文字缺失',
}
_REPORT_SEV_LABELS = {'critical': '严重', 'manual_review': '复核', 'info': '提示'}


def render_html(result):
    e = html.escape
    css = """
body{margin:0;background:#f4f2ec;color:#24313a;font-family:'Noto Sans SC','Source Han Sans SC','PingFang SC','Microsoft YaHei UI','Microsoft YaHei',sans-serif;line-height:1.65}
.wrap{max-width:1220px;margin:0 auto;padding:34px 24px 64px}
h1{font-family:'Noto Serif SC','Source Han Serif SC','Songti SC','SimSun',serif;font-size:26px;letter-spacing:1px;margin:0 0 8px;color:#1f3a44}
h2,h3{font-family:'Noto Serif SC','Source Han Serif SC','Songti SC','SimSun',serif;color:#1f3a44;letter-spacing:.5px}
.sub{color:#6f7c82;font-size:12px;margin-bottom:20px}
.cards{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin:18px 0}
.card{background:#fffdf9;border:1px solid #e5e0d6;border-radius:10px;padding:16px 18px;box-shadow:0 1px 2px rgba(36,49,58,.04)}
.card b{display:block;font-family:'Noto Serif SC','Songti SC','SimSun',serif;font-size:26px;line-height:1.3;font-weight:700}
.card small{color:#7d888c;font-size:12px;letter-spacing:.5px}
.crit{color:#a93d32}.warn{color:#8f671f}.info{color:#2a5663}
.panel{background:#fffdf9;border:1px solid #e5e0d6;border-radius:10px;padding:18px 20px;margin:16px 0;box-shadow:0 1px 2px rgba(36,49,58,.04)}
.finding{padding:11px 0;border-bottom:1px solid #eee9df;font-size:13px}
.finding:last-child{border-bottom:0}
.tag{display:inline-block;padding:2px 9px;border-radius:4px;font-size:11px;margin-right:8px;color:#fff;letter-spacing:.5px}
.tag.crit{background:#a93d32}.tag.warn{background:#9a7a53}.tag.info{background:#2a5663}
details{border:1px solid #e5e0d6;border-radius:10px;margin:12px 0;background:#fffdf9;overflow:hidden;box-shadow:0 1px 2px rgba(36,49,58,.04)}
summary{cursor:pointer;padding:13px 16px;font-weight:600;font-size:14px;color:#24313a;background:#fbf9f4}
summary .right{float:right;font-weight:400;font-size:12px;color:#7d888c;margin-right:10px}
table.diff{width:100%;border-collapse:collapse;table-layout:fixed;font-size:12px}
table.diff th,table.diff td{border:1px solid #ebe6dc;padding:8px 10px;vertical-align:top;overflow-wrap:anywhere;white-space:pre-wrap}
table.diff th{background:#f6f3ec;text-align:left;color:#4d5a5f;font-weight:600;letter-spacing:.5px}
table.diff td.t{width:50%;background:#fffdf9}
table.diff td.b{width:50%;background:#fdfcf8}
tr.filled td.b{background:#f2f8f0}tr.changed td.b{background:#fbf0ee}tr.changed td.t{background:#fbf0ee}
tr.missing td.t{background:#fbf0ee}tr.added td.b{background:#f2f8f0}
table.tbl{border-collapse:collapse;width:100%;font-size:11px}
table.tbl td,table.tbl th{border:1px solid #e5e0d6;padding:5px 7px;vertical-align:top}
.note{color:#879195;font-size:11px;margin-top:4px}
.imgs{display:flex;gap:8px;align-items:flex-start;overflow-x:auto;padding-top:6px}
.imgs img{flex:0 0 auto;max-height:150px;width:auto;max-width:100%;border:1px solid #ded8cc;border-radius:4px;background:#fff;padding:2px}
.imgs img:not(:only-child){max-width:calc(50% - 4px)}
@media print{details{break-inside:avoid}summary{list-style:none}}
"""
    out = [f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>智能比对报告</title><style>{css}</style></head><body><div class='wrap'>"]
    out.append('<h1>投标文件智能比对报告</h1>')
    out.append(f"<div class='sub'>招标文件：{e(result['tender_file'])} ｜ 我方文件：{e(result['bid_file'])} ｜ 生成时间：{e(result['generated_at'])}</div>")
    s = result['summary']
    out.append("<div class='cards'>")
    for label, key, cls in [('模板章节', 'template_sections', ''), ('已匹配', 'matched_sections', ''),
                            ('严重风险', 'critical', 'crit'), ('人工复核', 'manual_review', 'warn'),
                            ('填写/补充', 'fill_count', 'info')]:
        out.append(f"<div class='card {cls}'><b>{e(str(s[key]))}</b><small>{label}</small></div>")
    out.append('</div>')
    out.append(f"<div class='panel'><b>自动定位模板章节：</b>{e(result['format_chapter']['heading'])}"
               f"（从第 {result['format_chapter']['paragraph_start']} 段开始，共 {result['format_chapter']['section_count']} 个条目）</div>")
    out.append("<div class='panel'><h3>风险清单</h3>")
    if not result['findings']:
        out.append('<div class="note">未发现需要提示的差异。</div>')
    for f in result['findings']:
        sev = f.get('severity', 'info')
        label = {'critical': '严重', 'manual_review': '复核', 'info': '提示'}.get(sev, sev)
        rule_label = _REPORT_RULE_LABELS.get(f.get('rule_id', ''), '规则核对')
        out.append(f"<div class='finding'><span class='tag {_badge_class(sev)}'>{label}</span>"
                   f"<b>{e(str(f.get('section_title', '')))}</b> · {e(rule_label)}<br>{e(f.get('message', ''))}</div>")
    out.append('</div>')
    out.append("<h2 style='font-size:18px'>章节可视化对比</h2>")
    for sec in result['sections']:
        sev_cls = {'critical': 'crit', 'review': 'warn', 'filled': 'info', 'extra': 'warn', 'missing': 'crit'}.get(sec['status'], 'info')
        out.append(f"<details {'open' if sec['status'] in ('critical', 'missing') else ''}><summary>"
                   f"{sec['index']:02d} · {e(sec['title'])} "
                   f"<span class='tag {sev_cls}' style='float:right'>{e(sec['status_label'])}</span>"
                   f"<span class='right'>模板 {sec['template_blocks']} 段 / 我方 {sec['bid_blocks']} 段 · 填写 {sec['fill_count']} 处</span></summary>")
        if sec.get('findings'):
            for f in sec['findings']:
                sev = f.get('severity', 'info')
                out.append(f"<div class='finding' style='margin:0 14px'><span class='tag {_badge_class(sev)}'>{e(_REPORT_SEV_LABELS.get(sev, '提示'))}</span>{e(f.get('message', ''))}</div>")
        out.append("<table class='diff'><tr><th>招标模板原文</th><th>我方投标文件</th></tr>")
        def imgs_html(urls):
            if not urls:
                return ''
            return "<div class='imgs'>" + ''.join(f"<img src='{e(str(u))}' loading='lazy'/>" for u in urls) + "</div>"
        for r in sec['rows']:
            t = r.get('type')
            if t == 'pair':
                out.append(f"<tr class='{e(r.get('status', ''))}'><td class='t'>{e(str(r.get('t', '')))}{imgs_html(r.get('t_images'))}</td>"
                           f"<td class='b'>{e(str(r.get('b', '')))}{imgs_html(r.get('b_images'))}"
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
            elif t in ('table_pair', 'table_missing', 'table_added'):
                def render_tbl(rows):
                    return "<table class='tbl'>" + ''.join('<tr>' + ''.join(f'<td>{e(str(c))}</td>' for c in row) + '</tr>' for row in rows) + '</table>'
                left = render_tbl(r.get('t', [])) if t != 'table_added' else '<span class="note">（模板无）</span>'
                right = render_tbl(r.get('b', [])) if t != 'table_missing' else '<span class="note">（我方无）</span>'
                out.append(f"<tr class='{e(r.get('status', ''))}'><td class='t'>{left}</td><td class='b'>{right}</td></tr>")
        out.append('</table></details>')
    out.append('</div></body></html>')
    return ''.join(out)


