"""按 Word 结构风险分别定位两份 PDF，页码从 1 开始。"""
from html import escape
from unicodedata import normalize

import pymupdf

from .page_compare import _pdf_lock


def compact(text):
    return "".join(normalize("NFKC", text).split()).casefold()


def row_text(row, side):
    cells = row.get(side + "_cells")
    if cells:
        return compact("".join(c["value"] for c in cells))
    value = row.get(side, "")
    if isinstance(value, list):
        value = "".join(cell for line in value for cell in line)
    return compact(value)


def matches(pages, text):
    if len(text) < 3:
        return []
    found = [n for n, page in enumerate(pages, 1) if text in page]
    # 跨页段落优先定位起始页，短片段不作为证据。
    if not found and len(text) > 30:
        found = [n for n, page in enumerate(pages, 1) if text[:24] in page]
    return found


def unique(numbers):
    return numbers[0] if len(numbers) == 1 else None


def anchors(sections, texts, side, volumes):
    result = {}
    for sec in sections:
        doc = 0 if side == "t" else volumes.get(sec["source_file"])
        title = sec["template_title" if side == "t" else "bid_title"]
        if doc is None or not title:
            continue
        pages = texts[doc]
        hits = matches(pages, compact(title))
        start = unique(hits)
        if not start:
            # 目录也会出现标题。用正文消歧，不能确定时保留空位。
            for row in sec["rows"][:6]:
                text = row_text(row, side)
                if len(text) < 8:
                    continue
                body = unique(matches(pages, text))
                if body and (not hits or body in hits):
                    start = body
                    break
        result[sec["id"]] = (doc, start)
    return result


def locate(sec, row, side, index, texts):
    anchor = index.get(sec["id"])
    if not anchor:
        return None
    doc, start = anchor
    if row:
        pages = matches(texts[doc], row_text(row, side))
        if start:
            # 两章可共用一页，分册内的章节顺序也可能不同。
            end = min((n for d, n in index.values() if d == doc and n and n > start),
                      default=len(texts[doc]))
            pages = [n for n in pages if start <= n <= end]
        if page := unique(pages):
            return dict(document=doc, page=page, basis="原文匹配")
    return dict(document=doc, page=start, basis="章节附近" if start else "未可靠定位")


def build_preview(paths, names, prefix, original, progress):
    texts, documents = [], []
    for i, path in enumerate(paths):
        progress(i / len(paths) * .7, f"正在读取渲染页文字（{i+1}/{len(paths)}）")
        with _pdf_lock, pymupdf.open(path) as pdf:
            texts.append([compact(page.get_text("text")) for page in pdf])
        documents.append(dict(file=names[i], pages=len(texts[-1]), url=f"{prefix}/{i}"))

    sections = original.get("sections", [])
    volumes = {name: i for i, name in enumerate(names[1:], 1)}
    left = anchors(sections, texts, "t", volumes)
    right = anchors(sections, texts, "b", volumes)
    links = []
    for i, sec in enumerate(sections):
        progress(.7 + .3*i/len(sections), f"正在定位章节风险（{i+1}/{len(sections)}）")
        for j, finding in enumerate(sec["findings"] or [None]):
            row = None
            if finding:
                k = finding.get("row_index")
                if k is not None and k < len(sec["rows"]):
                    row = sec["rows"][k]
            links.append(dict(section_id=sec["id"], finding_index=j if finding else None,
                              title=sec["title"], message=finding["message"] if finding else "",
                              left=locate(sec, row, "t", left, texts),
                              right=locate(sec, row, "b", right, texts)))
    summary = dict(template_pages=len(texts[0]), bid_pages=sum(map(len, texts[1:])),
                   risks=len(original.get("findings", [])))
    return dict(kind="visual", mode="word_preview", documents=documents, sections=links,
                summary=summary, error=original.get("error"))


def render_html(report):
    out = ['<meta charset="utf-8"><h1>Word 原页复核</h1>']
    if report["error"]:
        out.append(f'<p>结构检测未完成：{escape(report["error"])}</p>')
    for link in report["sections"]:
        out.append(f'<h3>{escape(link["title"])}</h3><p>{escape(link["message"])}</p>')
        for key, label in (("left", "模板"), ("right", "投标")):
            ref = link[key]
            if not ref:
                out.append(f"<p>{label} · 无对应章节</p>")
                continue
            doc = report["documents"][ref["document"]]
            page = ref["page"]
            text = f'{label} · {escape(doc["file"])} · {ref["basis"]}'
            if page:
                text = f'<a href="{escape(doc["url"])}/{page}.png">{text} · 第 {page} 页</a>'
            out.append(f"<p>{text}</p>")
    return "".join(out)
