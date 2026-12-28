"""Optional DOCX visual comparison using LibreOffice + PyMuPDF.
All visual differences are review findings, never automatic pass/fail decisions.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess, shutil, json


def _render(docx: Path, outdir: Path):
    exe = shutil.which('libreoffice') or shutil.which('soffice')
    if not exe:
        raise RuntimeError('未找到 LibreOffice/soffice，跳过 Word 页面渲染')
    profile = outdir / 'lo-profile'
    cmd = [exe, '-env:UserInstallation=' + profile.as_uri(), '--headless',
           '--convert-to', 'pdf', '--outdir', str(outdir), str(docx)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    pdf = outdir / (docx.stem + '.pdf')
    if proc.returncode != 0 or not pdf.exists():
        raise RuntimeError('LibreOffice 转换失败：' + (proc.stderr or proc.stdout)[-500:])
    return pdf


def compare_docx_render(source, candidate, dpi=96, pixel_threshold=28):
    import fitz
    from PIL import Image, ImageChops, ImageStat
    from io import BytesIO
    source, candidate = Path(source), Path(candidate)
    with TemporaryDirectory(prefix='tender-render-') as tmp:
        root = Path(tmp); sd=root/'source'; cd=root/'candidate'; sd.mkdir(); cd.mkdir()
        spdf=_render(source,sd); cpdf=_render(candidate,cd)
        sdoc=fitz.open(spdf); cdoc=fitz.open(cpdf)
        findings=[]
        if len(sdoc)!=len(cdoc):
            findings.append({'rule_id':'WORD_RENDER_PAGE_COUNT_CHANGED','severity':'review',
                'before':len(sdoc),'after':len(cdoc),
                'message':'Word 经 LibreOffice 渲染后的页数发生变化；需核对分页、页码和签章位置。'})
        page_metrics=[]
        scale=dpi/72
        for i in range(max(len(sdoc),len(cdoc))):
            if i>=len(sdoc) or i>=len(cdoc): continue
            sp=sdoc[i].get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
            cp=cdoc[i].get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
            si=Image.open(BytesIO(sp.tobytes('png'))).convert('RGB')
            ci=Image.open(BytesIO(cp.tobytes('png'))).convert('RGB')
            if si.size != ci.size:
                page_metrics.append({'page':i+1,'source_size':si.size,'candidate_size':ci.size,
                                     'changed_ratio':1.0,'mean_abs_pixel_delta':255.0})
                findings.append({'rule_id':'WORD_RENDER_PAGE_DIMENSIONS_CHANGED','severity':'review',
                    'location':{'page':i+1},'before':si.size,'after':ci.size})
                continue
            diff=ImageChops.difference(si,ci)
            stat=ImageStat.Stat(diff)
            mean=sum(stat.mean)/3
            # Pixel ratio above a modest channel threshold. Font rasterization can create
            # small noise, so this is a visual review signal only.
            hist=diff.convert('L').point(lambda x:255 if x>pixel_threshold else 0).histogram()
            changed=sum(hist[1:])/(si.width*si.height)
            page_metrics.append({'page':i+1,'width':si.width,'height':si.height,
                                 'changed_ratio':round(changed,6),
                                 'mean_abs_pixel_delta':round(mean,4)})
            if changed>0.002:
                findings.append({'rule_id':'WORD_RENDER_PAGE_VISUAL_DIFF','severity':'review',
                    'location':{'page':i+1},'changed_ratio':round(changed,6),
                    'mean_abs_pixel_delta':round(mean,4),
                    'message':'页面视觉内容存在差异；可能来自允许填写内容、字体替换或版式变化，需人工查看。'})
        return {'engine':'LibreOffice headless + PyMuPDF','dpi':dpi,
                'source_pages':len(sdoc),'candidate_pages':len(cdoc),
                'page_metrics':page_metrics,'findings':findings}
