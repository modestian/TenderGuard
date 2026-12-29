"""LibreOffice 页面比对。所有标注坐标使用页面宽高的百分比。"""
from collections import Counter, defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from difflib import SequenceMatcher
from html import escape
from threading import Lock

import pymupdf
from PIL import Image, ImageChops, ImageDraw

# MuPDF 的页面对象只在同一个调用内使用，避免并发访问原生库。
_pdf_lock = Lock()
LABELS = {
    "text_changed": "文字变化", "text_removed": "仅模板有文字", "text_added": "仅投标页有文字",
    "moved": "文字位置变化", "graphic": "图片区域变化", "appearance": "画面变化",
    "size": "纸张尺寸变化", "unpaired": "未匹配模板页", "extra": "未匹配投标页",
    "weak": "页面对应关系待确认",
}


@dataclass
class Sheet:
    doc: int
    number: int
    features: set
    width: float
    height: float

    def descriptor(self, names, prefix):
        return dict(file=names[self.doc], page=self.number, width=self.width, height=self.height,
                    url=f"{prefix}/{self.doc}/{self.number}.png")


def raster(page, side):
    scale = side / max(page.rect.width, page.rect.height)
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False)


def page_png(path, number):
    with _pdf_lock, pymupdf.open(path) as doc:
        if not 1 <= number <= len(doc):
            raise IndexError
        return raster(doc[number - 1], 2200).tobytes("png")


def describe(page, index):
    text = "".join(page.get_text("text", sort=True).split())
    # 短片段允许换行、填写和局部改写。稀疏页用缩略图补充匹配依据。
    tokens = {text[i:i+3] for i in range(len(text) - 2)}
    if len(text) < 30:
        tokens.update(text)
        pix = raster(page, 48)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
        tokens.update(i for i, value in enumerate(img.tobytes()) if value < 249)
    return Sheet(index, page.number + 1, tokens, page.rect.width, page.rect.height)


def pair_pages(left, right):
    """优先锁定相似度高的页，避免封面、插页或分册顺序变化使后续页整体错位。"""
    postings = defaultdict(list)
    for j, page in enumerate(right):
        for token in page.features:
            postings[token].append(j)
    edges = []
    for i, page in enumerate(left):
        hits = Counter()
        for token in page.features:
            hits.update(postings.get(token, ()))
        # 完全空白的页面也需要保留。
        if not page.features:
            hits.update(j for j, b in enumerate(right) if not b.features)
        for j, common in hits.items():
            total = len(page.features) + len(right[j].features)
            score = 2 * common / total if total else 1
            if score >= .18:
                edges.append((-score, abs(i-j), i, j))
    pairs, used = {}, set()
    for neg, _, i, j in sorted(edges):
        if i not in pairs and j not in used:
            pairs[i] = (right[j], -neg)
            used.add(j)
    # 等长文档的同位置剩余页允许比较完全改写的内容，明确提示低置信匹配。
    if len(left) == len(right):
        for i in range(len(left)):
            if i not in pairs and i not in used:
                pairs[i] = (right[i], 0)
                used.add(i)
    for i, page in enumerate(left):
        yield page, *pairs.get(i, (None, 0))
    for j, page in enumerate(right):
        if j not in used:
            yield None, page, 0


def box(rect, page):
    x, y, r, b = rect
    w, h = page.rect.width, page.rect.height
    x, y, r, b = max(0, x), max(0, y), min(w, r), min(h, b)
    return [round(v, 3) for v in (100*x/w, 100*y/h, 100*max(0,r-x)/w, 100*max(0,b-y)/h)]


def lines(page):
    result = []
    for block in page.get_text("rawdict", flags=0, sort=True)["blocks"]:
        for line in block.get("lines", []):
            chars = [c for span in line["spans"] for c in span["chars"] if not c["c"].isspace()]
            if chars:
                result.append(("".join(c["c"] for c in chars), [c["bbox"] for c in chars]))
    return result


def extent(rectangles):
    xs, ys, rs, bs = zip(*rectangles)
    return min(xs), min(ys), max(rs), max(bs)


def text_diff(a, b, add):
    left, right = lines(a), lines(b)
    matcher = SequenceMatcher(None, [v[0] for v in left], [v[0] for v in right])
    for op, i, k, j, l in matcher.get_opcodes():
        for n in range(max(k-i, l-j)):
            x, xr = left[i+n] if i+n < k else ("", [])
            y, yr = right[j+n] if j+n < l else ("", [])
            if op == "equal":
                if max(abs(xr[0][t]-yr[0][t]) for t in (0, 1)) > 5:
                    add("moved", x[:80], [box(extent(xr), a)], [box(extent(yr), b)])
                continue
            # 只框出变动的字，整行增删时框出该行。
            for tag, u, v, s, t in SequenceMatcher(None, x, y).get_opcodes():
                if tag == "equal":
                    continue
                before = [box(extent(xr[u:v]), a)] if v > u else []
                after = [box(extent(yr[s:t]), b)] if t > s else []
                code = "text_changed" if before and after else "text_removed" if before else "text_added"
                msg = (x[u:v][:80] or "∅") + " → " + (y[s:t][:80] or "∅")
                rect = (before or after)[0]
                if rect[1] < 8 or rect[1] > 90:
                    msg = ("页眉区域 · " if rect[1] < 8 else "页脚区域 · ") + msg
                add(code, msg, before, after)


def clusters(cells):
    while cells:
        todo = [cells.pop()]
        group = []
        while todo:
            x, y = todo.pop()
            group.append((x, y))
            for pt in ((x-1,y), (x+1,y), (x,y-1), (x,y+1)):
                if pt in cells:
                    cells.remove(pt)
                    todo.append(pt)
        xs, ys = zip(*group)
        yield min(xs), min(ys), max(xs)+1, max(ys)+1


def pixel_diff(a, b, findings, add):
    """检查栅格差异，覆盖图片、线条、底色、文字被遮挡等无法从文本层读出的变化。"""
    if abs(a.rect.width-b.rect.width) > 1 or abs(a.rect.height-b.rect.height) > 1:
        add("size", "页面尺寸或方向不同，按各自页面比例对照", [], [])

    def image(page):
        pix = raster(page, 1000)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    left, right = image(a), image(b)
    if left.size != right.size:
        right = right.resize(left.size)
    red, green, blue = ImageChops.difference(left, right).split()
    diff = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    w, h = diff.size
    dw, dh = max(1, w//14), max(1, h//14)
    draw = ImageDraw.Draw(diff)
    # 排除已报告的文字位置，避免为每个字重复生成像素提示。
    for finding in findings:
        for x, y, width, height in finding["left"] + finding["right"]:
            draw.rectangle((x*w/100-1, y*h/100-1, (x+width)*w/100+1, (y+height)*h/100+1), fill=0)
    grid = diff.resize((dw, dh), Image.Resampling.BOX)
    cells = {(i % dw, i // dw) for i, val in enumerate(grid.tobytes()) if val >= 5}
    pictures = [box(info["bbox"], page) for page in (a,b) for info in page.get_image_info()]
    for x, y, r, bot in clusters(cells):
        rect = [round(t, 3) for t in (100*x/dw, 100*y/dh, 100*(r-x)/dw, 100*(bot-y)/dh)]
        x0, y0, width, height = rect
        graphic = any(x0 < u+du and x0+width > u and y0 < v+dv and y0+height > v
                      for u, v, du, dv in pictures)
        add("graphic" if graphic else "appearance",
            "请核对图片、位置或签章外观" if graphic else "请核对线条、样式或遮挡", [rect], [rect])


def compare_pages(paths, names, prefix):
    sections, findings = [], []
    with _pdf_lock, ExitStack() as stack:
        docs = [stack.enter_context(pymupdf.open(path)) for path in paths]
        pages = []
        for index, doc in enumerate(docs):
            if not len(doc):
                raise ValueError(f"{names[index]} 没有可渲染页面")
            pages.append([describe(page, index) for page in doc])
        left = pages[0]
        right = [page for volume in pages[1:] for page in volume]
        for number, (a, b, score) in enumerate(pair_pages(left, right), 1):
            section = dict(id=number, left=a.descriptor(names, prefix) if a else None,
                           right=b.descriptor(names, prefix) if b else None,
                           score=round(score*100) if a and b else None)
            start = len(findings)

            def add(rule, message, before, after):
                level = "info" if rule in ("text_added", "extra", "moved") else "manual_review"
                findings.append(dict(id=len(findings)+1, section_id=number, rule_id=rule,
                                     label=LABELS[rule], message=message, severity=level,
                                     left=before, right=after))

            if a and b:
                if score < .4:
                    add("weak", "内容相似度较低，请先确认两页是否对应", [], [])
                pa, pb = docs[0][a.number-1], docs[b.doc][b.number-1]
                text_diff(pa, pb, add)
                pixel_diff(pa, pb, findings[start:], add)
            elif a:
                add("unpaired", "未找到对应投标页，请核对模板范围及跨页内容", [], [])
            else:
                add("extra", "投标页未与模板配对，请核对新增或跨页内容", [], [])
            section["count"] = len(findings)-start
            sections.append(section)
    review = sum(f["severity"] == "manual_review" for f in findings)
    summary = dict(template_pages=len(left), bid_pages=len(right),
                   paired=sum(s["score"] is not None for s in sections),
                   manual_review=review, info=len(findings)-review)
    return dict(kind="visual", summary=summary, sections=sections, findings=findings)


def render_html(result):
    summary = result["summary"]
    out = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>页面对照</title>',
           '<style>body{font:15px sans-serif;background:#eef2f7;color:#21334b}section{display:flex;gap:12px}'
           'article{width:49%;overflow-wrap:anywhere}div{position:relative}img{width:100%;display:block}'
           'i{position:absolute;outline:1px solid #d35b08;background:#fca52833}li{overflow-wrap:anywhere}</style>',
           f'<h1>LibreOffice 页面对照</h1>已配对 {summary["paired"]} 页 · 复核 {summary["manual_review"]} · '
           f'提示 {summary["info"]}。含正常填写及排版变化，请结合结构检测人工核对。']
    grouped = defaultdict(list)
    for f in result["findings"]:
        grouped[f["section_id"]].append(f)
    for sec in result["sections"]:
        out.append(f'<h2>对照 {sec["id"]}</h2><section>')
        for side in ("left", "right"):
            page = sec[side]
            out.append('<article>')
            if page:
                out.append(f'{escape(page["file"])} · 第 {page["page"]} 页<div>'
                           f'<img loading="lazy" src="{escape(page["url"])}">')
                for f in grouped[sec["id"]]:
                    for x,y,w,h in f[side]:
                        out.append(f'<i title="{escape(f["label"])}" style="left:{x}%;top:{y}%;width:{w}%;height:{h}%"></i>')
                out.append('</div>')
            else:
                out.append('无配对页面')
            out.append('</article>')
        out.append('</section><ol>')
        for f in grouped[sec["id"]]:
            level = "复核" if f["severity"] == "manual_review" else "提示"
            out.append(f'<li>{level} · {escape(f["label"])} · {escape(f["message"])}</li>')
        out.append('</ol>')
    return ''.join(out) + '</html>'
