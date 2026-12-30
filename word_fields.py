"""Word 表单字段。结构识别只读取模板，匹配时逐段验证全部固定文字。"""
from bisect import bisect_right
from dataclasses import dataclass
from difflib import SequenceMatcher
import re


@dataclass(frozen=True)
class Field:
    start: int
    end: int
    kind: str
    pattern: str
    # 空白在去空格文本中长度为零，保留其原文边界用于展示。
    raw: tuple[int, int] | None = None


_NUMBER = r'(?:\d+(?:,\d{3})*(?:\.\d+)?|[零〇一二三四五六七八九十百千万亿两]+)'
_UNIT = re.compile(r'(?:个?工作日|个?日历天|个月|天|日|年|月|小时|元|[%％])')
_MONEY = r'[零〇一二三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟萬億圆元角分整正]+'
_DATE = r'(?:\d{4}年\d{1,2}月\d{1,2}日|\d{4}[-./]\d{1,2}[-./]\d{1,2})'
_PERIOD = rf'自?{_DATE}起?(?:(?:至|到|[-—~～]){_DATE}止?)?'
_TEXT = r'[^。！？；：:\r\n]{1,240}?'
_LABEL = re.compile(r'([^\s，,。；;：:（）()、]{1,20})[：:]')
_MONEY_SLOT = re.compile(r'([（(])(大写|小写|[¥￥])([）)])')
_EXPLICIT = re.compile(r'[_＿]+|…{2,}|\.{3,}|(?<![a-zA-Z0-9])[XxＸ×]{2,}(?![a-zA-Z0-9])')
_HINT = re.compile(r'(?<![a-zA-Z])[XxＸ]{2,}(?:公司|项目|采购包)?(\[[^\[\]。；]{1,36}(?:姓名|名称)\])')
_AGENCY = re.compile(r'[（(](?:招标|采购)?代理机构(?:单位)?(?:全称|名称)[）)](?=[：:]$)')
_AGENCY_VALUE = r'[^：:，。；！？]{1,120}(?:公司|事务所|中心|研究院|招标局|集团|合作社|商行)'
_SEAL = re.compile(r'(?<=[：:])(?=[（(]盖单位公章[）)])')
_DATE_BLANK = re.compile(r'(?P<prefix>[^：:。；]{1,18}[：:])?(?:[_＿]+|[XxＸ]{2,})?年(?:[_＿]+|[XxＸ]{2,})?月(?:[_＿]+|[XxＸ]{2,})?日')
# 约束宽泛的文本空位，避免把额外的否定词当作姓名、主体或项目名称的一部分。
_NEGATION = re.compile(r'(?:不|未|并不|拒绝|无需|不得|不予)$')
_VERB = re.compile(r'(?:愿意|承担|履行|遵守|同意|接受|承诺|负责|执行|提供|保证|撤销|修改)')


def _label_type(label):
    if label.endswith(('期限', '日期', '起止时间')):
        return 'period', _PERIOD
    if label.endswith(('编号', '号码', '账号')):
        return 'code', r'[\w.（）()/－—\-]{1,100}'
    if label == '年龄':
        return 'number', r'\d{1,3}岁?'
    return 'text', _TEXT


def _value_type(left, right):
    if _UNIT.match(right):
        return 'number', _NUMBER
    if left.endswith(('（大写', '(大写')):
        return 'money', _MONEY
    if left.endswith(('¥', '￥')):
        return 'money', _NUMBER + '元?'
    label = re.search(r'([^，。；：:（）()]{1,20})[：:]$', left)
    if label:
        return _label_type(label[1])
    return 'text', _TEXT


def identify_fields(raw, source, ends, placeholders, hints=()):
    """返回规范化文本中的非重叠字段。已有数字、单位、标签和标点保留在字段外。"""
    candidates = []

    def add(start, end, kind, pattern, span=None):
        candidates.append(Field(start, end, kind, pattern, span))

    date = _DATE_BLANK.fullmatch(source)
    start = len(date['prefix'] or '') if date else 0
    if date and (re.search(r'年\s+月\s+日', raw) or re.search(r'[_＿XxＸ]', source[start:])
                 or source[start:] == '年月日'):
        for unit, pattern in zip('年月日', (r'\d{4}', r'\d{1,2}', r'\d{1,2}')):
            end = source.index(unit, start)
            prefix = r'(?:日期[：:])?' if start == 0 else ''
            # 下划线空位补填后常残留两侧底线或空格。
            add(start, end, 'date', prefix + r'[_＿]*(?:' + pattern + r')[_＿]*')
            start = end + 1
        return candidates

    for m in _HINT.finditer(source):
        add(*m.span(), 'hint', r'[^。；，：\[\]]{1,160}?(?:' + re.escape(m[1]) + ')?')
    for m in _AGENCY.finditer(source):
        add(*m.span(), 'agency', _AGENCY_VALUE)
    for m in _SEAL.finditer(source):
        add(*m.span(), 'text', r'[^。；，：（）()]{1,120}')
    for m in _MONEY_SLOT.finditer(source):
        pos = m.start(3)
        add(pos, pos, 'money', _MONEY if m[2] == '大写' else _NUMBER + '元?')

    for a, b in placeholders:
        i, j = bisect_right(ends, a), bisect_right(ends, b)
        token = source[i:j]
        if _MONEY_SLOT.fullmatch(token) or _AGENCY.fullmatch(token + '：'):
            continue
        if token.startswith(('(', '（')) and re.fullmatch(r'[¥￥]?[_＿XxＸ×]+(?:元|天|日|%)?', token[1:-1]):
            continue
        add(i, j, *_value_type(source[:i], source[j:]), (a, b))

    for m in _EXPLICIT.finditer(raw):
        a, b = m.span()
        i, j = bisect_right(ends, a), bisect_right(ends, b)
        kind, pattern = _value_type(source[:i], source[j:])
        if kind == 'text' and j == len(source):
            # 句末空位可以填写整句（含句号等标点），不吞掉固定的后续文字。
            pattern = r'[^\r\n]{0,240}'
        add(i, j, kind, pattern, (a, b))

    # 冒号本身不打开任意长度的正文。只接受末尾、标点前或紧邻下一个字段。
    labels = list(_LABEL.finditer(raw))
    for k, m in enumerate(labels):
        pos = bisect_right(ends, m.end())
        right = source[pos:]
        next_label = labels[k+1] if k+1 < len(labels) else None
        chained = next_label and not raw[m.end():next_label.start()].strip()
        # 句末的承诺引导语和方括号提示后的冒号都不是自由输入框。
        if not right and (m[1].endswith(']') or re.search(r'承诺|声明|如下|以下|兹证明', m[1])):
            continue
        if not right or right[0] in '。；，,;）)' or chained:
            kind, pattern = _label_type(m[1])
            if chained or k:
                kind = 'label' if kind == 'text' else kind
            add(pos, pos, kind, pattern)

    for match in re.finditer(r'\s+', raw):
        pos = bisect_right(ends, match.start())
        left, right = source[:pos], source[pos:]
        if (_UNIT.match(right) and re.search(r'(?:为|计|共|达|不少于|不超过|[：:])$', left)):
            add(pos, pos, 'number', _NUMBER, match.span())

    for a, b, evidence in hints:
        i, j = bisect_right(ends, a), bisect_right(ends, b)
        if i != j and evidence != 'placeholder':
            continue
        if i and i < len(source) and (source[i-1].isdigit() or source[i].isdigit()):
            continue
        if evidence == 'placeholder' or (i and i < len(source) and
                re.search(r'(?:指定|委托|为|由|系|[：:])$', source[:i])):
            add(i, j, *_value_type(source[:i], source[j:]), (a, b))

    # 同位置优先保留完整提示，跳过被包含的 XX、括号等次级标记。
    fields = []
    for field in sorted(candidates, key=lambda f: (f.start, -f.end)):
        if fields and (field.start < fields[-1].end or field.start == fields[-1].start):
            continue
        if field.start == field.end:
            a = ends[field.start-1] if field.start else 0
            b = ends[field.start]-1 if field.start < len(ends) else len(raw)
            field = Field(field.start, field.end, field.kind, field.pattern, (a, b))
        fields.append(field)
    return fields


def match_fields(source, fields, value):
    """只在左右固定文字均吻合时接受填写。逐个字段匹配，避免整段可变长正则回溯。"""
    spans = []
    prev = cursor = 0
    for i, field in enumerate(fields):
        fixed = source[prev:field.start]
        if not value.startswith(fixed, cursor):
            return None
        cursor += len(fixed)
        last = i+1 == len(fields)
        following = source[field.end:] if last else source[field.end:fields[i+1].start]
        boundary = re.escape(following) + (r'\Z' if last else '')
        if (last and not following and cursor == len(value) and field.start == field.end
                and field.kind == 'text'):
            spans.append((cursor, cursor))
            continue
        if not boundary:
            boundary = r'(?<=\])'
        match = re.compile('(?:' + field.pattern + ')(?=' + boundary + ')').match(value, cursor)
        if not match:
            return None
        if _NEGATION.search(match.group()) and _VERB.match(following):
            return None
        spans.append(match.span())
        prev, cursor = field.end, match.end()
    return spans


def uncertain_fields(source, fields, value):
    """仅对边界确定但值类型不明的新增内容提示复核，固定文字变更始终交给差异检查。"""
    if not fields or any(f.kind in ('agency', 'date') for f in fields):
        return None
    relaxed = []
    for f in fields:
        if relaxed and relaxed[-1].end == f.start and f.kind == 'hint':
            # 连续名称都去掉方括号提示后，不能再可靠地分开两次填写。
            previous = relaxed.pop()
            relaxed.append(Field(previous.start, f.end, 'ambiguous', _TEXT))
        elif f.kind in ('label', 'number', 'code', 'period', 'money'):
            relaxed.append(Field(f.start, f.end, f.kind, r'[^，。；：:（）()]{0,160}?'))
        else:
            relaxed.append(f)
    spans = match_fields(source, relaxed, value)
    if not spans or relaxed == fields:
        return None
    return spans


def display_parts(raw, ends, marks):
    """按规范化字符区间着色，保留两侧的空白、标点和原始字符顺序。"""
    parts = []
    cursor = 0
    for start, end, kind, span in marks:
        if span is None and start == end:
            continue
        a, b = span if span is not None else (ends[start]-1, ends[end-1])
        if b <= a:
            continue
        if cursor < a:
            parts.append({'kind': 'fixed', 'text': raw[cursor:a]})
        parts.append({'kind': kind, 'text': raw[a:b]})
        cursor = b
    if cursor < len(raw):
        parts.append({'kind': 'fixed', 'text': raw[cursor:]})
    return parts


def changed_marks(source, fields, value):
    """先把各空位缩成单个标记，再定位文字增删。此处的近似对齐只用于展示。"""
    skeleton, offsets = [], []
    by_index = {}
    prev = 0
    for f in fields:
        skeleton.extend(source[prev:f.start])
        offsets.extend(range(prev, f.start))
        by_index[len(skeleton)] = f
        skeleton.append(None)
        offsets.append(f.start)
        prev = f.end
    skeleton.extend(source[prev:])
    offsets.extend(range(prev, len(source)))
    offsets.append(len(source))
    left, right = [], []
    for op, a, b, c, d in SequenceMatcher(None, skeleton, list(value)).get_opcodes():
        if op == 'equal':
            continue
        start = a
        for k in range(a, b):
            if k not in by_index:
                continue
            f = by_index[k]
            if start < k:
                left.append((offsets[start], f.start, 'bad', None))
            left.append((f.start, f.end, 'fill', f.raw))
            start = k+1
        if start < b:
            left.append((offsets[start], offsets[b], 'bad', None))
        if c == d:
            continue
        field = by_index.get(a)
        if field:
            # 填写值和紧接着的单位改写或否定词可能属于同一次替换。
            text = value[c:d]
            negative = _NEGATION.search(text)
            if negative and _VERB.match(source[field.end:]):
                cut = c + negative.start()
                if cut > c:
                    right.append((c, cut, 'fill', None))
                c = cut
            elif b == a+1 and re.fullmatch(field.pattern, text):
                right.append((c, d, 'fill', None))
                continue
            elif field.kind == 'number' and (number := re.match(field.pattern, text)):
                right.append((c, c + number.end(), 'fill', None))
                c += number.end()
        if c < d:
            right.append((c, d, 'bad', None))
    return left, right
