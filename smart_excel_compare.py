from pathlib import Path
from io import BytesIO
from zipfile import ZipFile
from collections import Counter
import hashlib, html, json, posixpath, re, time
from datetime import date, time as clock_time, timedelta
from decimal import Decimal
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell

try:
    from PIL import Image as PILImage
except Exception:
    PILImage = None

SEV_ORDER = {'critical': 0, 'manual_review': 1, 'info': 2}
STATUS_LABEL = {
    'critical': '严重风险', 'review': '人工复核', 'filled': '已填写',
    'unchanged': '未改动', 'extra': '模板外新增', 'missing': '工作表缺失',
}
PLACEHOLDER_RE = re.compile(
    r'【[^】]*】|\[[^\]]+\]|_{2,}|＿{2,}|…{2,}|\.{3,}|[ \u3000]{2,}|'
    r'(?:XX+|xx+|××+|Ｘ{2,}|Ｘ{2,})|[（(]\s*[）)]'
)
PURE_PLACEHOLDER_RE = re.compile(
    r'^(?:【[^】]*】|\[[^\]]+\]|_{2,}|＿{2,}|…+|\.{3,}|[（(]\s*[）)]|'
    r'请填写|待填写|填写|XX+|xx+|××+|/|—+|-+|无)$'
)


def _sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _color_sig(c):
    if c is None:
        return None
    return (c.type, c.rgb if c.type == 'rgb' else None,
            c.indexed if c.type == 'indexed' else None,
            c.theme if c.type == 'theme' else None,
            round(c.tint or 0, 4), bool(c.auto) if c.type == 'auto' else None)


def _font_sig(f):
    return {
        'name': f.name, 'size': f.sz, 'bold': f.bold, 'italic': f.italic,
        'underline': f.u, 'strike': f.strike, 'vertAlign': f.vertAlign,
        'color': _color_sig(f.color), 'charset': f.charset, 'outline': f.outline,
        'shadow': f.shadow, 'condense': f.condense, 'extend': f.extend,
    }


def _fill_sig(f):
    return {'type': f.fill_type, 'fg': _color_sig(f.fgColor),
            'bg': _color_sig(f.bgColor), 'pattern': f.patternType}


def _side_sig(s):
    if s is None:
        return None
    return {'style': s.style, 'color': _color_sig(s.color)}


def _border_sig(b):
    return {k: _side_sig(getattr(b, k)) for k in
            ('left', 'right', 'top', 'bottom', 'diagonal', 'vertical', 'horizontal')}


def _alignment_sig(a):
    return {k: getattr(a, k, None) for k in
            ('horizontal', 'vertical', 'textRotation', 'wrapText', 'shrinkToFit',
             'indent', 'relativeIndent', 'justifyLastLine', 'readingOrder')}


def _style_sig(c):
    return {
        'font': _font_sig(c.font), 'fill': _fill_sig(c.fill), 'border': _border_sig(c.border),
        'alignment': _alignment_sig(c.alignment), 'number_format': c.number_format,
        'protection': {'locked': c.protection.locked, 'hidden': c.protection.hidden},
    }


def _cached_style_sig(cell, cache):
    style_id = cell.style_id
    if style_id not in cache:
        cache[style_id] = _style_sig(cell)
    return cache[style_id]


def _norm_text(v):
    if v is None:
        return None
    if isinstance(v, str):
        s = v.replace('\r\n', '\n').replace('\r', '\n')
        return None if s.strip() == '' else s
    return v


def _is_blank(v):
    return _norm_text(v) is None


def _cell_equal(a, b):
    a, b = _norm_text(a), _norm_text(b)
    if a is None and b is None:
        return True
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return Decimal(str(a)) == Decimal(str(b))
    return a == b


def _report_value(value):
    if isinstance(value, (date, clock_time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if hasattr(value, 'text') and hasattr(value, 'ref'):
        return f'{value.ref}: {value.text}'
    return value


def _display_value(v):
    v = _norm_text(v)
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    return str(_report_value(v))


def _placeholder_segments(text):
    if not isinstance(text, str) or not PLACEHOLDER_RE.search(text):
        return None
    segs, last = [], 0
    for m in PLACEHOLDER_RE.finditer(text):
        if m.start() > last:
            segs.append(text[last:m.start()])
        last = m.end()
    if last < len(text):
        segs.append(text[last:])
    return [s for s in segs if s != '']


def _mixed_fill_ok(old, new):
    """Return (is_fill, fixed_segments) when new only fills template placeholders."""
    if not isinstance(old, str) or not isinstance(new, str):
        return False, []
    old, new = _norm_text(old) or '', _norm_text(new) or ''
    if PURE_PLACEHOLDER_RE.fullmatch(old.strip()):
        return True, []
    old_lines, new_lines = old.split('\n'), new.split('\n')
    if len(old_lines) != len(new_lines):
        return False, []
    fixed_all = []
    for oline, nline in zip(old_lines, new_lines):
        segs = _placeholder_segments(oline)
        if segs is None:
            if oline == nline:
                continue
            return False, []
        fixed = [s for s in segs if s.strip()]
        if not fixed:
            continue
        pos = 0
        for seg in segs:
            idx = nline.find(seg, pos)
            if idx < 0:
                return False, []
            if seg == segs[0] and idx > 0 and nline[:idx].strip() and oline.startswith(seg):
                return False, []
            pos = idx + len(seg)
        if segs[0] != '' and oline.startswith(segs[0]) and not nline.startswith(segs[0]):
            if nline[:nline.find(segs[0])].strip():
                return False, []
        if segs[-1] != '' and oline.endswith(segs[-1]) and not nline.endswith(segs[-1]):
            return False, []
        fixed_all.extend(fixed)
    return True, fixed_all


def _external_targets(path):
    with ZipFile(path) as z:
        out = []
        for n in z.namelist():
            if n.startswith('xl/externalLinks/_rels/') and n.endswith('.rels'):
                import xml.etree.ElementTree as ET
                root = ET.fromstring(z.read(n))
                for rel in root:
                    if rel.attrib.get('TargetMode') == 'External':
                        out.append(rel.attrib.get('Target', ''))
        return sorted(out)


def _package_inventory(path):
    prefixes = {
        'comments': 'xl/comments', 'threaded_comments': 'xl/threadedComments',
        'vml': 'xl/drawings/vmlDrawing', 'charts': 'xl/charts/',
        'pivot_tables': 'xl/pivotTables/', 'pivot_cache': 'xl/pivotCache/',
        'embeddings': 'xl/embeddings/', 'controls': 'xl/activeX/', 'slicers': 'xl/slicers/',
    }
    with ZipFile(path) as z:
        names = z.namelist()
        counts = {k: sum(1 for n in names if n.startswith(p) and not n.endswith('/'))
                  for k, p in prefixes.items()}
        parts = sorted(n for n in names if any(n.startswith(p) for p in prefixes.values()))
    return {'counts': counts, 'parts': parts}


def _sheet_images(ws, side, sheet_index, asset_dir, asset_prefix):
    out = []
    base = Path(asset_dir) / side if asset_dir is not None else None
    if base is not None:
        base.mkdir(parents=True, exist_ok=True)
    for idx, img in enumerate(getattr(ws, '_images', []) or []):
        try:
            data = img._data()
            digest = _sha_bytes(data)
            row = col = None
            anchor = getattr(img, 'anchor', None)
            frm = getattr(anchor, '_from', None)
            if frm is not None:
                row, col = int(frm.row) + 1, int(frm.col) + 1
            ext = '.png'
            if PILImage is not None:
                try:
                    fmt = (PILImage.open(BytesIO(data)).format or 'PNG').lower()
                    ext = {'jpeg': '.jpg', 'emf': '.emf', 'wmf': '.wmf'}.get(fmt, '.' + fmt)
                except Exception:
                    pass
            url = ''
            if base is not None:
                name = f's{sheet_index:02d}_img{idx + 1:02d}{ext}'
                (base / name).write_bytes(data)
                url = f'{asset_prefix}/{side}/{name}'
            out.append({'hash': digest, 'row': row, 'col': col, 'url': url})
        except Exception:
            continue
    return out


def _merged_maps(ws):
    spans, covered = {}, set()
    for rng in ws.merged_cells.ranges:
        # Each preview row is an independent grid. Reserve the same columns
        # on continuation rows so cells to the right retain their coordinates.
        for r in range(rng.min_row, rng.max_row + 1):
            spans[(r, rng.min_col)] = (rng.min_col, rng.min_row, rng.max_col - rng.min_col + 1)
            for c in range(rng.min_col, rng.max_col + 1):
                if (r, c) != (rng.min_row, rng.min_col):
                    covered.add((r, c))
    return spans, covered


def _row_cells(ws, row, ncols, spans, covered):
    cells = []
    for col in range(1, ncols + 1):
        if (row, col) in covered and (row, col) not in spans:
            continue
        span = 1
        key = (row, col)
        if key in spans:
            span = spans[key][2]
        cell = ws._cells.get(key)
        if isinstance(cell, MergedCell):
            val = None
        elif cell is None:
            val = None
        else:
            val = cell.value
        cells.append({'coord': f'{_col_letter(col)}{row}', 'value': _display_value(val),
                      'raw': val, 'col': col, 'span': span})
    return cells


def _col_letter(col):
    s = ''
    while col:
        col, rem = divmod(col - 1, 26)
        s = chr(65 + rem) + s
    return s


def _dimension_changed(old, new):
    if old is None or new is None:
        return old != new
    return abs(old - new) > 0.5


def _column_map(ws):
    return {col: dim for dim in ws.column_dimensions.values()
            for col in range(dim.min, dim.max + 1)}


def _col_weights(t_ws, b_ws, ncols):
    weights = []
    for col in range(1, ncols + 1):
        letter = _col_letter(col)
        tw = t_ws.column_dimensions[letter].width if letter in t_ws.column_dimensions else None
        bw = b_ws.column_dimensions[letter].width if letter in b_ws.column_dimensions else None
        w = tw if tw is not None else bw
        if w is None:
            w = 10.0
        weights.append(round(max(9.0, min(42.0, float(w))), 2))
    return weights


def _compare_sheet(t_ws, b_ws, sec_id, sheet_index, asset_dir, asset_prefix, add, findings_sec):
    findings = findings_sec
    t_merged = sorted(map(str, t_ws.merged_cells.ranges))
    b_merged = sorted(map(str, b_ws.merged_cells.ranges))
    if t_merged != b_merged:
        add('MERGED_RANGES_CHANGED', 'critical', '工作表合并单元格范围发生变化', location='merged_ranges',
            before=t_merged, after=b_merged)
    if t_ws.sheet_state != b_ws.sheet_state:
        add('SHEET_STATE_CHANGED', 'critical', f'工作表可见状态变化：{t_ws.sheet_state} → {b_ws.sheet_state}',
            location='sheet_state', before=t_ws.sheet_state, after=b_ws.sheet_state)
    t_print, b_print = str(t_ws.print_area), str(b_ws.print_area)
    if t_print != b_print:
        add('PRINT_AREA_CHANGED', 'critical', f'工作表打印区域变化：{t_print} → {b_print}',
            location='print_area', before=t_print, after=b_print)
    t_setup = (t_ws.page_setup.orientation, t_ws.page_setup.paperSize, t_ws.page_setup.scale,
               t_ws.page_setup.fitToWidth, t_ws.page_setup.fitToHeight)
    b_setup = (b_ws.page_setup.orientation, b_ws.page_setup.paperSize, b_ws.page_setup.scale,
               b_ws.page_setup.fitToWidth, b_ws.page_setup.fitToHeight)
    if t_setup != b_setup:
        add('PAGE_SETUP_CHANGED', 'critical', '工作表页面设置变化（纸张/方向/缩放）',
            location='page_setup', before=t_setup, after=b_setup)
    if bool(t_ws.protection.sheet) != bool(b_ws.protection.sheet):
        add('SHEET_PROTECTION_CHANGED', 'manual_review',
            f'工作表保护状态变化：{"开启" if t_ws.protection.sheet else "关闭"} → {"开启" if b_ws.protection.sheet else "关闭"}',
            location='sheet_protection', before=bool(t_ws.protection.sheet), after=bool(b_ws.protection.sheet))

    t_spans, t_covered = _merged_maps(t_ws)
    b_spans, b_covered = _merged_maps(b_ws)
    t_max_row, t_max_col = max(1, t_ws.max_row), max(1, t_ws.max_column)
    b_max_row, b_max_col = max(1, b_ws.max_row), max(1, b_ws.max_column)
    max_row = max(t_max_row, b_max_row)
    max_col = max(t_max_col, b_max_col)
    col_weights = _col_weights(t_ws, b_ws, max_col)

    t_nonempty = b_nonempty = 0
    fill_count = 0
    row_has_fill, row_has_change = set(), set()
    col_has_fill = set()
    cell_states = {}
    # 样式编号只在所属工作簿内有效，两侧分别缓存后比较实际格式。
    template_styles, bid_styles = {}, {}
    for row in range(1, t_max_row + 1):
        for col in range(1, t_max_col + 1):
            if (row, col) in t_covered:
                continue
            old_cell = t_ws._cells.get((row, col))
            if isinstance(old_cell, MergedCell):
                continue
            old_val = old_cell.value if old_cell is not None else None
            if not _is_blank(old_val):
                t_nonempty += 1
            new_cell = b_ws._cells.get((row, col))
            if isinstance(new_cell, MergedCell):
                new_val = None
                new_style = None
            else:
                new_val = new_cell.value if new_cell is not None else None
                new_style = new_cell if new_cell is not None else None
            coord = f'{_col_letter(col)}{row}'
            old_blank, new_blank = _is_blank(old_val), _is_blank(new_val)
            state = 'fixed'
            if old_blank and new_blank:
                coord_state = 'empty'
            elif old_blank and not new_blank:
                fill_count += 1
                row_has_fill.add(row); col_has_fill.add(col)
                state = 'fill'; coord_state = 'fill'
            elif not old_blank and new_blank:
                add('FIXED_CELL_CLEARED', 'critical', f'固定单元格 {coord} 内容被清空',
                    location=coord, row=row, before=old_val, after=new_val)
                state = 'bad'; coord_state = 'bad'; row_has_change.add(row)
            elif old_cell.data_type == 'f' or new_cell.data_type == 'f':
                # Spaces may be intersection operators or part of a quoted literal.
                if old_cell.data_type != new_cell.data_type or _report_value(old_val) != _report_value(new_val):
                    add('FORMULA_CHANGED', 'critical',
                        f'单元格 {coord} 的公式或类型被修改：{_display_value(old_val)} → {_display_value(new_val)}',
                        location=coord, row=row, before=old_val, after=new_val)
                    state = 'bad'; coord_state = 'bad'; row_has_change.add(row)
                else:
                    coord_state = 'fixed'
            elif not _cell_equal(old_val, new_val):
                ok_mix, fixed = _mixed_fill_ok(old_val, new_val)
                if ok_mix:
                    fill_count += 1
                    row_has_fill.add(row); col_has_fill.add(col)
                    if fixed:
                        add('MIXED_TEXT_FILLED', 'manual_review',
                            f'单元格 {coord} 为混合文本，固定文字保持一致，已填写/替换占位内容，请核对填写内容',
                            location=coord, row=row, before=old_val, after=new_val)
                        row_has_change.add(row)
                        state = 'review'; coord_state = 'fill'
                    else:
                        state = 'fill'; coord_state = 'fill'
                else:
                    add('FIXED_CELL_CHANGED', 'critical',
                        f'固定单元格 {coord} 内容被修改：{_display_value(old_val)} → {_display_value(new_val)}',
                        location=coord, row=row, before=old_val, after=new_val)
                    state = 'bad'; coord_state = 'bad'; row_has_change.add(row)
            else:
                coord_state = 'fixed'
            # Style check for cells inside the original template range.
            if old_cell is not None and (new_style is not None or old_cell.has_style):
                if (new_style is None or
                        _cached_style_sig(old_cell, template_styles) != _cached_style_sig(new_style, bid_styles)):
                    if state in ('fill', 'review'):
                        add('FILLED_CELL_STYLE_CHANGED', 'manual_review',
                            f'填写单元格 {coord} 后格式发生变化，请确认是否符合模板要求',
                            location=coord, row=row, before='模板格式', after='填写后格式')
                        row_has_change.add(row)
                        if coord_state == 'fill':
                            coord_state = 'review'
                        if state == 'fill':
                            state = 'review'
                    else:
                        add('CELL_STYLE_CHANGED', 'critical',
                            f'固定单元格 {coord} 格式发生变化（字体/填充/边框/对齐/数字格式等）',
                            location=coord, row=row, before='模板格式', after='当前格式')
                        state = 'bad'; coord_state = 'bad'; row_has_change.add(row)
            cell_states[(row, col)] = {'state': state, 'coord_state': coord_state,
                                       'old': old_val, 'new': new_val}

    # Candidate content outside the original template used range.
    extra_rows = {}
    for row in range(1, b_max_row + 1):
        for col in range(1, b_max_col + 1):
            if row <= t_max_row and col <= t_max_col:
                continue
            if row > t_max_row or col > t_max_col:
                bcell = b_ws._cells.get((row, col))
                if isinstance(bcell, MergedCell):
                    continue
                val = bcell.value if bcell is not None else None
                if _is_blank(val):
                    continue
                b_nonempty += 1
                coord = f'{_col_letter(col)}{row}'
                extra_rows.setdefault(row, []).append(f'{coord}={_display_value(val)}')
    for row, items in sorted(extra_rows.items()):
        preview = '；'.join(items[:4]) + ('…' if len(items) > 4 else '')
        add('EXTRA_CELL_CONTENT', 'manual_review',
            f'模板使用范围外新增内容（第 {row} 行）：{preview}',
            location=f'row:{row}', row=row, after=items[:12])
        row_has_change.add(row)

    # Count candidate non-empty cells in template range.
    for row in range(1, b_max_row + 1):
        for col in range(1, b_max_col + 1):
            if row <= t_max_row and col <= t_max_col:
                bcell = b_ws._cells.get((row, col))
                if isinstance(bcell, MergedCell):
                    continue
                if bcell is not None and not _is_blank(bcell.value):
                    b_nonempty += 1

    # Compare effective dimensions, including grouped columns and removed overrides.
    critical_rows = set()
    default_rows = []
    populated_rows = {row for (row, _), cell in t_ws._cells.items() if not _is_blank(cell.value)}
    for row in range(1, t_max_row + 1):
        td, bd = t_ws.row_dimensions.get(row), b_ws.row_dimensions.get(row)
        th = td.height if td and td.height is not None else t_ws.sheet_format.defaultRowHeight
        bh = bd.height if bd and bd.height is not None else b_ws.sheet_format.defaultRowHeight
        if bool(td and td.hidden) != bool(bd and bd.hidden):
            add('ROW_VISIBILITY_CHANGED', 'critical', f'第 {row} 行被{"隐藏" if bd and bd.hidden else "取消隐藏"}',
                location=f'row:{row}', row=row)
            critical_rows.add(row)
        if _dimension_changed(th, bh):
            if (td is None or td.height is None) and (bd is None or bd.height is None):
                if row in populated_rows:
                    default_rows.append(row)
                continue
            sev = 'manual_review' if row in row_has_fill else 'critical'
            add('ROW_HEIGHT_CHANGED', sev, f'第 {row} 行行高变化：{th} → {bh}',
                location=f'row:{row}', row=row, before=th, after=bh)
            (critical_rows if sev == 'critical' else row_has_change).add(row)
    if default_rows:
        add('ROW_HEIGHT_CHANGED', 'manual_review',
            f'默认行高变化，影响 {len(default_rows)} 个有内容的模板行', location='defaultRowHeight',
            before=t_ws.sheet_format.defaultRowHeight, after=b_ws.sheet_format.defaultRowHeight)
        row_has_change.update(default_rows)
    t_dims, b_dims = _column_map(t_ws), _column_map(b_ws)
    if _dimension_changed(t_ws.sheet_format.defaultColWidth, b_ws.sheet_format.defaultColWidth):
        add('COLUMN_WIDTH_CHANGED', 'manual_review', '工作表默认列宽变化', location='defaultColWidth',
            before=t_ws.sheet_format.defaultColWidth, after=b_ws.sheet_format.defaultColWidth)
    for col in range(1, t_max_col + 1):
        letter = _col_letter(col)
        td, bd = t_dims.get(col), b_dims.get(col)
        tw = td.width if td else t_ws.sheet_format.defaultColWidth
        bw = bd.width if bd else b_ws.sheet_format.defaultColWidth
        if bool(td and td.hidden) != bool(bd and bd.hidden):
            add('COLUMN_VISIBILITY_CHANGED', 'critical', f'{letter} 列被{"隐藏" if bd and bd.hidden else "取消隐藏"}',
                location=f'col:{letter}')
        if td is None and bd is None:
            continue
        if _dimension_changed(tw, bw):
            sev = 'manual_review' if col in col_has_fill else 'critical'
            add('COLUMN_WIDTH_CHANGED', sev, f'{letter} 列列宽变化：{tw if tw is not None else "默认"} → {bw if bw is not None else "默认"}',
                location=f'col:{letter}', before=tw, after=bw)

    # Images per worksheet.
    t_imgs = _sheet_images(t_ws, 'tender', sheet_index, asset_dir, asset_prefix)
    b_imgs = _sheet_images(b_ws, 'bid', sheet_index, asset_dir, asset_prefix)
    t_hashes = Counter(x['hash'] for x in t_imgs)
    b_hashes = Counter(x['hash'] for x in b_imgs)
    removed = t_hashes - b_hashes
    added = b_hashes - t_hashes
    image_rows = []
    if removed:
        miss = [x for x in t_imgs if removed[x['hash']] > 0]
        seen = set(); uniq = []
        for x in miss:
            if x['hash'] not in seen:
                seen.add(x['hash']); uniq.append(x)
        add('ORIGINAL_IMAGE_REMOVED', 'critical',
            f'工作表 {sheet_index} 中原有图片/签章缺失或被替换',
            location='images', before=[x['hash'] for x in uniq], after=None)
        image_rows.append({'type': 'image_missing', 'status': 'critical',
                           't_images': [x['url'] for x in uniq if x['url']],
                           'b_images': [], 'note': '原有图片/签章缺失或被替换'})
    if added:
        extra = [x for x in b_imgs if added[x['hash']] > 0]
        seen = set(); uniq = []
        for x in extra:
            if x['hash'] not in seen:
                seen.add(x['hash']); uniq.append(x)
        add('IMAGE_ADDED', 'manual_review',
            f'工作表 {sheet_index} 新增图片/签章，请人工核验内容、位置和真实性',
            location='images', before=None,
            after=[{'hash': x['hash'], 'row': x['row'], 'col': x['col']} for x in uniq])
        image_rows.append({'type': 'image_added', 'status': 'review',
                           't_images': [], 'b_images': [x['url'] for x in uniq if x['url']],
                           'note': '新增图片/签章，请人工核验'})

    # Build row-aligned visual rows.
    rows = []
    for row in range(1, max_row + 1):
        t_cells_in = _row_cells(t_ws, row, max_col, t_spans, t_covered)
        b_cells_in = _row_cells(b_ws, row, max_col, b_spans, b_covered)
        t_cells, b_cells = [], []
        for c in t_cells_in:
            info = cell_states.get((row, c['col']))
            kind = info['coord_state'] if info else ('fixed' if _norm_text(c['raw']) is not None else 'empty')
            if row > t_max_row:
                kind = 'empty'
            t_cells.append({'coord': c['coord'], 'col': c['col'], 'value': c['value'], 'kind': kind, 'span': c['span']})
        for c in b_cells_in:
            key = (row, c['col'])
            info = cell_states.get(key)
            if info:
                kind = info['coord_state']
            else:
                kind = 'fixed' if _norm_text(c['raw']) is not None else 'empty'
                if row > t_max_row and kind == 'fixed':
                    kind = 'review'
            b_cells.append({'coord': c['coord'], 'col': c['col'], 'value': c['value'], 'kind': kind, 'span': c['span']})
        if not t_cells and not b_cells:
            continue
        row_sev = None
        row_states = [cell_states.get((row, c['col']), {}).get('state') for c in t_cells_in]
        row_states += [cell_states.get((row, c['col']), {}).get('state') for c in b_cells_in]
        if row in critical_rows or any(s == 'bad' for s in row_states if s):
            row_sev = 'critical'
        elif any(s == 'review' for s in row_states if s):
            row_sev = 'review'
        elif any(s == 'fill' for s in row_states if s):
            row_sev = 'filled'
        elif row in extra_rows:
            row_sev = 'review'
        elif row > t_max_row:
            row_sev = 'added'
        else:
            row_sev = 'unchanged'
        # Row-level findings (layout/extra) can make row critical/review even without cell state.
        if row_sev in ('unchanged', 'filled') and row in row_has_change:
            row_sev = 'review'
        row_notes = []
        for f in findings:
            if f.get('row') == row:
                row_notes.append(f['message'])
        rows.append({
            'type': 'sheet_row', 'row': row, 'cols': max_col,
            'col_weights': col_weights, 'status': row_sev,
            't_cells': t_cells if row <= t_max_row else [],
            'b_cells': b_cells,
            'note': '；'.join(row_notes[:2]),
        })
    rows.extend(image_rows)

    sec_has_critical = any(f['severity'] == 'critical' for f in findings)
    sec_has_review = any(f['severity'] in ('manual_review', 'info') for f in findings)
    if sec_has_critical:
        status = 'critical'
    elif sec_has_review:
        status = 'review'
    elif fill_count:
        status = 'filled'
    else:
        status = 'unchanged'
    return {
        'status': status, 'status_label': STATUS_LABEL[status],
        'fill_count': fill_count,
        'template_blocks': t_nonempty, 'bid_blocks': b_nonempty,
        'images': {'template': len(t_imgs), 'bid': len(b_imgs)},
        'findings': findings, 'rows': rows,
    }


def analyze_excel_pair(template_path, candidate_path, asset_dir=None, asset_prefix='', progress=None):
    template_path, candidate_path = Path(template_path), Path(candidate_path)

    def notify(fraction, message):
        if progress is not None:
            try:
                progress(max(0.0, min(1.0, fraction)), message)
            except Exception:
                pass

    notify(0.02, '正在读取 Excel 模板与投标工作簿…')
    try:
        twb = load_workbook(template_path, data_only=False, keep_links=True)
        bwb = load_workbook(candidate_path, data_only=False, keep_links=True)
    except Exception as e:
        raise ValueError(f'无法读取 Excel 工作簿，请确认文件为有效的 XLSX：{e}')
    t_names = list(twb.sheetnames)
    b_names = list(bwb.sheetnames)
    notify(0.15, f'正在比对 {len(t_names)} 个模板工作表…')
    findings_all, sections = [], []
    matched_count = missing_count = extra_count = filled_sections = fill_total = 0
    if t_names != b_names:
        common_t = [n for n in t_names if n in b_names]
        common_b = [n for n in b_names if n in t_names]
        if common_t != common_b:
            # Reported after sections exist; remember for global finding.
            order_changed = (common_t, common_b)
        else:
            order_changed = None
    else:
        order_changed = None

    for idx, name in enumerate(t_names):
        notify(0.15 + 0.72*idx/max(1, len(t_names)), f'正在比对工作表（{idx+1}/{len(t_names)}）：{name[:40]}')
        sec_id = f'sec-{idx + 1:02d}'
        title = name
        sec_findings = []

        def make_add(section_index, section_title, sec_id_local):
            def add(rule_id, severity, message, location=None, before=None, after=None,
                    row=None, **extra):
                item = {'rule_id': rule_id, 'severity': severity, 'message': message,
                        'location': location, 'before': _report_value(before), 'after': _report_value(after),
                        'row': row, 'section_id': sec_id_local,
                        'section_title': section_title, 'section_index': section_index}
                item.update(extra)
                sec_findings.append(item)
                findings_all.append(item)
            return add
        add = make_add(idx + 1, title, sec_id)
        if name not in bwb:
            missing_count += 1
            add('SHEET_MISSING', 'critical', f'模板工作表“{name}”在我方文件中缺失',
                location='sheet', before=name, after=b_names)
            sections.append({
                'id': sec_id, 'index': idx + 1, 'title': title,
                'template_title': title, 'bid_title': '',
                'status': 'missing', 'status_label': STATUS_LABEL['missing'],
                'fill_count': 0,
                'template_blocks': sum(1 for r in twb[name].iter_rows() for c in r if not _is_blank(c.value)),
                'bid_blocks': 0, 'images': {'template': len(getattr(twb[name], '_images', []) or []), 'bid': 0},
                'findings': sec_findings, 'rows': [],
            })
            continue
        matched_count += 1
        t_ws, b_ws = twb[name], bwb[name]
        res = _compare_sheet(t_ws, b_ws, sec_id, idx + 1, asset_dir, asset_prefix, add, sec_findings)
        notify(0.15 + 0.72*(idx+1)/max(1, len(t_names)), f'已完成工作表比对（{idx+1}/{len(t_names)}）')
        fill_total += res['fill_count']
        if res['status'] == 'filled':
            filled_sections += 1
        sections.append({
            'id': sec_id, 'index': idx + 1, 'title': title,
            'template_title': title, 'bid_title': name,
            'status': res['status'], 'status_label': res['status_label'],
            'fill_count': res['fill_count'], 'counts': {'cells': res['template_blocks']},
            'images': res['images'], 'template_blocks': res['template_blocks'],
            'bid_blocks': res['bid_blocks'], 'findings': res['findings'], 'rows': res['rows'],
        })

    for name in b_names:
        if name in t_names:
            continue
        extra_count += 1
        sec_idx = len(sections) + 1
        sec_id = f'sec-{sec_idx:02d}'
        ws = bwb[name]
        nonempty = sum(1 for r in ws.iter_rows() for c in r if not _is_blank(c.value))
        sec_findings = [{
            'rule_id': 'EXTRA_SHEET', 'severity': 'manual_review',
            'message': f'我方文件包含模板外工作表“{name}”，请确认是否允许新增',
            'location': 'sheet', 'before': None, 'after': name, 'row': None,
            'section_id': sec_id, 'section_title': name, 'section_index': sec_idx,
        }]
        findings_all.extend(sec_findings)
        rows = []
        ncols = max(1, ws.max_column)
        spans, covered = _merged_maps(ws)
        weights = _col_weights(ws, ws, ncols)
        for row in range(1, max(1, ws.max_row) + 1):
            cells = _row_cells(ws, row, ncols, spans, covered)
            rows.append({
                'type': 'sheet_row', 'row': row, 'cols': ncols, 'col_weights': weights,
                'status': 'added', 't_cells': [],
                'b_cells': [{'coord': c['coord'], 'col': c['col'], 'value': c['value'],
                             'kind': 'review' if _norm_text(c['raw']) is not None else 'empty',
                             'span': c['span']} for c in cells],
                'note': '',
            })
        imgs = len(getattr(ws, '_images', []) or [])
        sections.append({
            'id': sec_id, 'index': sec_idx, 'title': name,
            'template_title': '', 'bid_title': name,
            'status': 'extra', 'status_label': STATUS_LABEL['extra'],
            'fill_count': 0, 'counts': {'cells': nonempty},
            'images': {'template': 0, 'bid': imgs}, 'template_blocks': 0,
            'bid_blocks': nonempty, 'findings': sec_findings, 'rows': rows,
        })

    notify(0.90, '正在检查工作簿外链、对象与全局设置…')
    # Workbook-level checks.
    if order_changed:
        common_t, common_b = order_changed
        t_order = ', '.join(common_t)
        b_order = ', '.join(common_b)
        existing = sections[0] if sections else None
        finding = {
            'rule_id': 'SHEET_ORDER_CHANGED', 'severity': 'critical',
            'message': f'工作表顺序与模板不同：模板 [{t_order}] → 我方 [{b_order}]',
            'location': 'sheet_order', 'before': common_t, 'after': common_b,
            'row': None, 'section_id': existing['id'] if existing else '',
            'section_title': existing['title'] if existing else '工作簿',
            'section_index': existing['index'] if existing else 1,
        }
        if existing is not None:
            existing['findings'].append(finding)
            if existing['status'] in ('filled', 'unchanged', 'review'):
                existing['status'] = 'critical'; existing['status_label'] = STATUS_LABEL['critical']
        findings_all.append(finding)

    t_ext, b_ext = _external_targets(template_path), _external_targets(candidate_path)

    def _base_names(items):
        return sorted(posixpath.basename(x.replace('\\', '/')) for x in items)

    if _base_names(t_ext) != _base_names(b_ext):
        sec = sections[0] if sections else None
        f = {'rule_id': 'EXTERNAL_LINK_TARGET_CHANGED', 'severity': 'critical',
             'message': '工作簿外部链接目标发生变化', 'location': 'external_links',
             'before': t_ext, 'after': b_ext, 'row': None,
             'section_id': sec['id'] if sec else '', 'section_title': sec['title'] if sec else '工作簿',
             'section_index': sec['index'] if sec else 1}
        findings_all.append(f)
        if sec:
            sec['findings'].append(f)
            if sec['status'] != 'critical':
                sec['status'] = 'critical'; sec['status_label'] = STATUS_LABEL['critical']
    elif t_ext != b_ext:
        sec = sections[0] if sections else None
        f = {'rule_id': 'EXTERNAL_LINK_PATH_REWRITTEN', 'severity': 'manual_review',
             'message': '外部链接文件名未变，但绝对路径被重写，请确认不需要刷新外部数据',
             'location': 'external_links', 'before': t_ext, 'after': b_ext, 'row': None,
             'section_id': sec['id'] if sec else '', 'section_title': sec['title'] if sec else '工作簿',
             'section_index': sec['index'] if sec else 1}
        findings_all.append(f)
        if sec:
            sec['findings'].append(f)
            if sec['status'] in ('unchanged', 'filled'):
                sec['status'] = 'review'; sec['status_label'] = STATUS_LABEL['review']

    t_inv, b_inv = _package_inventory(template_path), _package_inventory(candidate_path)
    if t_inv['counts'] != b_inv['counts']:
        sec = sections[0] if sections else None
        f = {'rule_id': 'OOXML_FEATURE_INVENTORY_CHANGED', 'severity': 'critical',
             'message': '工作簿批注、图表、数据透视、嵌入对象或控件数量发生变化',
             'location': 'workbook_objects', 'before': t_inv['counts'], 'after': b_inv['counts'],
             'row': None, 'section_id': sec['id'] if sec else '',
             'section_title': sec['title'] if sec else '工作簿',
             'section_index': sec['index'] if sec else 1}
        findings_all.append(f)
        if sec:
            sec['findings'].append(f)
            if sec['status'] != 'critical':
                sec['status'] = 'critical'; sec['status_label'] = STATUS_LABEL['critical']
    elif t_inv['parts'] != b_inv['parts']:
        sec = sections[0] if sections else None
        f = {'rule_id': 'OOXML_FEATURE_PARTS_REVIEW', 'severity': 'manual_review',
             'message': '工作簿内部非单元格部件清单发生变化，可能是重新编号或对象增删，请人工核验',
             'location': 'workbook_objects', 'before': t_inv['parts'], 'after': b_inv['parts'],
             'row': None, 'section_id': sec['id'] if sec else '',
             'section_title': sec['title'] if sec else '工作簿',
             'section_index': sec['index'] if sec else 1}
        findings_all.append(f)
        if sec:
            sec['findings'].append(f)
            if sec['status'] in ('unchanged', 'filled'):
                sec['status'] = 'review'; sec['status_label'] = STATUS_LABEL['review']

    critical = sum(1 for f in findings_all if f.get('severity') == 'critical')
    review = sum(1 for f in findings_all if f.get('severity') == 'manual_review')
    info = sum(1 for f in findings_all if f.get('severity') == 'info')
    overall = 'critical' if critical else ('review_required' if review else 'no_configured_rule_violation')
    findings_all.sort(key=lambda f: (SEV_ORDER.get(f.get('severity'), 9),
                                     f.get('section_index', 999),
                                     f.get('row') or 0))
    notify(1.0, '工作簿结构比对完成')
    return {
        'kind': 'excel',
        'status': overall,
        'overall_status': overall,
        'generated_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'tender_file': template_path.name,
        'bid_file': candidate_path.name,
        'format_chapter': {
            'heading': f'工作簿自动分析（{len(t_names)} 个工作表）',
            'paragraph_start': 1,
            'section_count': len(t_names),
        },
        'summary': {
            'template_sections': len(t_names),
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


_EXCEL_RULE_LABELS = {
    'SHEET_MISSING': '模板工作表缺失', 'EXTRA_SHEET': '模板外工作表',
    'SHEET_ORDER_CHANGED': '工作表顺序变化', 'SHEET_STATE_CHANGED': '工作表可见状态变化',
    'SHEET_PROTECTION_CHANGED': '工作表保护状态变化', 'MERGED_RANGES_CHANGED': '合并单元格变化',
    'PRINT_AREA_CHANGED': '打印区域变化', 'PAGE_SETUP_CHANGED': '页面设置变化',
    'FIXED_CELL_CHANGED': '固定单元格内容改动', 'FIXED_CELL_CLEARED': '固定单元格内容被清空',
    'MIXED_TEXT_FILLED': '混合文本填写', 'FORMULA_CHANGED': '公式改动',
    'CELL_STYLE_CHANGED': '单元格格式改动', 'FILLED_CELL_STYLE_CHANGED': '填写单元格格式变化',
    'ROW_HEIGHT_CHANGED': '行高变化', 'COLUMN_WIDTH_CHANGED': '列宽变化',
    'ORIGINAL_IMAGE_REMOVED': '原有图片/签章缺失', 'IMAGE_ADDED': '新增图片/签章',
    'EXTRA_CELL_CONTENT': '模板外新增内容', 'EXTERNAL_LINK_TARGET_CHANGED': '外部链接目标变化',
    'EXTERNAL_LINK_PATH_REWRITTEN': '外部链接路径重写',
    'OOXML_FEATURE_INVENTORY_CHANGED': '工作簿对象数量变化',
    'OOXML_FEATURE_PARTS_REVIEW': '工作簿对象部件变化',
}


def _render_cells(cells, side):
    if not cells:
        return '<span class="note">（模板无此行）</span>' if side == 't' else '<span class="note">（我方无此行）</span>'
    tds = []
    for c in cells:
        cls = {'bad': 'xbad', 'fill': 'xfill', 'review': 'xreview'}.get(c.get('kind'), '')
        span = f' colspan="{c["span"]}"' if c.get('span', 1) > 1 else ''
        val = html.escape(str(c.get('value', ''))).replace('\n', '<br>')
        tds.append(f'<td class="{cls}"{span} title="{html.escape(c.get("coord", ""))}">{val}</td>')
    return '<table class="xlsrow"><tr>' + ''.join(tds) + '</tr></table>'


def render_html(result):
    e = html.escape
    trial = result.get('trial')
    if trial and 'error' in trial:
        visual_guide = f"页面对照失败：{trial['error']}"
    elif trial:
        visual = trial['summary']
        visual_guide = (f"本次启用 LibreOffice 页面对照：模板 {visual['template_pages']} 页、"
                        f"投标文件 {visual['bid_pages']} 页；可在工作台「页面对照」查看打印页差异。")
    else:
        visual_guide = "本次未启用 LibreOffice 页面对照；如需核对打印页，可在工作台重新检测时勾选。"
    guide = [
        ('结果概览', '顶部统计模板工作表、已匹配、严重风险、人工复核和填写/替换位置。检测结果用于辅助人工复核，不代表合规结论。'),
        ('风险清单', '按规则列出命中项；严重风险需逐项回到原工作簿核对并使用人工判断。'),
        ('工作表对比', '展开工作表查看模板与投标逐行、逐单元格对照；红色为固定内容或公式改动，黄色为人工复核，绿色为填写或替换。'),
        ('页面对照', visual_guide),
    ]
    css = """
*{box-sizing:border-box}
body{margin:0;background:#f5f7fa;color:#15243c;font-family:'Inter','PingFang SC','Microsoft YaHei UI','Microsoft YaHei',system-ui,sans-serif;font-size:14px;line-height:1.65;-webkit-font-smoothing:antialiased}
a{color:#2056c7}
.topbar{position:sticky;top:0;z-index:20;background:#fff;border-bottom:1px solid #dfe5ed}
.topbar-inner{max-width:1320px;margin:auto;padding:0 24px;height:58px;display:flex;align-items:center;gap:16px}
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
.wrap{max-width:1320px;margin:0 auto;padding:18px 24px 64px}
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
table.diff{width:100%;border-collapse:collapse;table-layout:fixed;font-size:12px}
table.diff th,table.diff td{border:1px solid #e8edf4;padding:8px 10px;vertical-align:top;overflow-wrap:anywhere;white-space:pre-wrap}
table.diff th{background:#f5f7fa;text-align:left;color:#475974;font-weight:600;letter-spacing:.3px}
table.diff td.t{width:50%;background:#fff}
table.diff td.b{width:50%;background:#fbfcfe}
tr.filled td.b{background:#f2f8f0}tr.critical td.t,tr.critical td.b{background:#fbf0ee}
tr.review td.b{background:#fbf7ec}tr.missing td.t{background:#fbf0ee}tr.added td.b{background:#f2f8f0}
table.xlsrow{border-collapse:separate;border-spacing:3px;width:100%;table-layout:fixed;font-size:11px}
table.xlsrow td{border:1px solid #e2e8f0;border-radius:3px;padding:3px 5px;vertical-align:top;background:#fff;overflow-wrap:anywhere;white-space:pre-wrap}
table.xlsrow td.xfill{background:#f1f8ee;border-color:#a9cda8}
table.xlsrow td.xbad{background:#fbeeec;border-color:#d9a39c}
table.xlsrow td.xreview{background:#fbf6e9;border-color:#d9c49a}
.note{color:#65758c;font-size:11px;margin-top:4px}
.imgs{display:flex;gap:8px;align-items:flex-start;overflow-x:auto;padding-top:6px}
.imgs img{flex:0 0 auto;max-height:150px;width:auto;max-width:100%;border:1px solid #dfe5ed;border-radius:4px;background:#fff;padding:2px}
.notice{margin:0 0 12px;padding:10px 14px;border:1px solid #e8c4bf;border-radius:4px;background:#fbf0ee;color:#a0322c;font-size:13px}
@media(max-width:820px){.meta{display:none}.topbar-inner,.wrap{padding-left:14px;padding-right:14px}.cards{grid-template-columns:repeat(2,1fr)}}
@media print{.topbar{display:none}.wrap{padding:0}details.sec{break-inside:avoid}details.sec summary{list-style:none}}
"""
    meta = e(f"招标模板：{result.get('tender_file', '')} ｜ 我方工作簿：{result.get('bid_file', '')} ｜ 生成时间：{result.get('generated_at', '')}")
    out = [f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Excel 智能比对报告</title><style>{css}</style></head><body>"]
    out.append("<header class='topbar'><div class='topbar-inner'><b class='brand'>智能比对报告 <small>Excel</small></b>"
               f"<span class='meta' title='{meta}'>{meta}</span>"
               "<details class='help'><summary aria-label='操作指导' title='操作指导'>?</summary><div class='guide-panel'><h3>操作指导</h3>")
    for title, text in guide:
        out.append(f"<div class='guide-item'><b>{e(title)}</b><p>{e(text)}</p></div>")
    out.append("</div></details></div></header><div class='wrap'>")
    if trial and 'error' in trial:
        out.append(f"<div class='notice'>页面对照失败：{e(trial['error'])}</div>")
    s = result['summary']
    out.append("<div class='cards'>")
    for label, key, cls in [('模板工作表', 'template_sections', ''), ('已匹配', 'matched_sections', ''),
                            ('严重风险', 'critical', 'crit'), ('人工复核', 'manual_review', 'warn'),
                            ('填写/替换', 'fill_count', 'info')]:
        out.append(f"<div class='card {cls}'><b>{e(str(s.get(key, 0)))}</b><small>{label}</small></div>")
    out.append('</div>')
    out.append(f"<div class='auto-info'>自动分析工作簿：<b>{e(result['format_chapter']['heading'])}</b>"
               f"，共 {result['format_chapter']['section_count']} 个工作表</div>")
    out.append(f"<div class='panel'><h3>风险清单 <span>{len(result['findings'])}</span></h3>")
    if not result['findings']:
        out.append('<div class="note">未发现需要提示的差异。</div>')
    for f in result['findings']:
        sev = f.get('severity', 'info')
        label = {'critical': '严重', 'manual_review': '复核', 'info': '提示'}.get(sev, sev)
        rule_label = _EXCEL_RULE_LABELS.get(f.get('rule_id', ''), '规则核对')
        out.append(f"<div class='finding'><span class='tag {_badge_class(sev)}'>{label}</span>"
                   f"<b>{e(str(f.get('section_title', '')))}</b> · {e(rule_label)}<br>{e(str(f.get('message', '')))}</div>")
    out.append('</div>')
    out.append("<h2 class='list-title'>工作表可视化对比</h2>")
    for sec in result['sections']:
        sev_cls = {'critical': 'crit', 'review': 'warn', 'filled': 'info', 'extra': 'warn', 'missing': 'crit'}.get(sec['status'], 'info')
        out.append(f"<details class='sec' {'open' if sec['status'] in ('critical', 'missing') else ''}><summary>"
                   f"{sec['index']:02d} · {e(sec['title'])} "
                   f"<span class='tag {sev_cls}' style='float:right'>{e(sec['status_label'])}</span>"
                   f"<span class='right'>模板 {sec['template_blocks']} 格 / 我方 {sec['bid_blocks']} 格 · 填写 {sec['fill_count']} 处</span></summary>")
        for f in sec.get('findings', []):
            sev = f.get('severity', 'info')
            out.append(f"<div class='finding' style='margin:0 14px'><span class='tag {_badge_class(sev)}'>{e({'critical':'严重','manual_review':'复核','info':'提示'}.get(sev,'提示'))}</span>{e(f.get('message',''))}</div>")
        out.append("<table class='diff'><tr><th>招标模板工作表（原文）</th><th>我方投标工作簿（对应内容）</th></tr>")
        for r in sec['rows']:
            t = r.get('type')
            cls = e(r.get('status', ''))
            if t == 'sheet_row':
                left = _render_cells(r.get('t_cells', []), 't')
                right = _render_cells(r.get('b_cells', []), 'b')
                note = f"<div class='note'>{e(str(r.get('note')))}</div>" if r.get('note') else ''
                out.append(f"<tr class='{cls}'><td class='t'><span class='note'>行 {r['row']}</span>{left}</td>"
                           f"<td class='b'><span class='note'>行 {r['row']}</span>{right}{note}</td></tr>")
            elif t in ('image_pair', 'image_added', 'image_missing'):
                def imgs(urls):
                    return ("<div class='imgs'>" + ''.join(f"<img src='{e(str(u))}' loading='lazy'/>" for u in urls) + "</div>") if urls else "<span class='note'>（无）</span>"
                note = f"<div class='note'>{e(str(r.get('note')))}</div>" if r.get('note') else ''
                out.append(f"<tr class='{cls}'><td class='t'>{imgs(r.get('t_images', []))}</td>"
                           f"<td class='b'>{imgs(r.get('b_images', []))}{note}</td></tr>")
            elif t in ('pair', 'added', 'missing'):
                left = e(str(r.get('t', ''))) if t != 'added' else '（模板无）'
                right = e(str(r.get('b', ''))) if t != 'missing' else '（我方无）'
                out.append(f"<tr class='{cls}'><td class='t'>{left}</td><td class='b'>{right}</td></tr>")
        out.append('</table></details>')
    out.append('</div></body></html>')
    return ''.join(out)
