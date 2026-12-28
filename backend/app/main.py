from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, BackgroundTasks
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List
import json, uuid, shutil, subprocess, sys, threading, time, os, re, mimetypes

ROOT=Path(__file__).resolve().parents[2]
STORAGE=ROOT/"backend"/"storage"
UPLOADS=STORAGE/"uploads"; JOBS=STORAGE/"jobs"
UPLOADS.mkdir(parents=True,exist_ok=True); JOBS.mkdir(parents=True,exist_ok=True)
app=FastAPI(title="Tender Integrity Workbench",version="13.0.0")
app.add_middleware(CORSMiddleware,allow_origins=["http://localhost:5173","http://127.0.0.1:5173"],allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
LOCK=threading.Lock()
MAX_FILE=300*1024*1024
ALLOWED={".docx",".xlsx",".json"}

def read_state(job_id):
    p=JOBS/job_id/"state.json"
    if not p.exists(): raise HTTPException(404,"任务不存在")
    return json.loads(p.read_text(encoding="utf-8"))

def write_state(job_id,state):
    p=JOBS/job_id/"state.json"
    p.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding="utf-8")

async def save_upload(upload, destination):
    suffix=Path(upload.filename or "").suffix.lower()
    if suffix not in ALLOWED: raise HTTPException(400,f"不支持的文件类型：{suffix}")
    destination.parent.mkdir(parents=True,exist_ok=True)
    size=0
    with destination.open("wb") as out:
        while True:
            chunk=await upload.read(1024*1024)
            if not chunk: break
            size+=len(chunk)
            if size>MAX_FILE:
                out.close(); destination.unlink(missing_ok=True)
                raise HTTPException(413,"单个文件不能超过300MB")
            out.write(chunk)
    if size==0:
        destination.unlink(missing_ok=True)
        raise HTTPException(400,"不能上传空文件")
    return size

def execute_job(job_id):
    folder=JOBS/job_id
    state=read_state(job_id)
    state.update({"status":"running","progress":10,"message":"正在校验模板与文件清单"})
    write_state(job_id,state)
    try:
        manifest=folder/"package_manifest.json"
        # Validate manifest and source hashes before invoking the batch engine.
        sys.path.insert(0,str(ROOT))
        from batch_runner import validate_package
        validate_package(manifest)
        state.update({"progress":25,"message":"配置校验通过，开始检测","status":"running"})
        write_state(job_id,state)
        cmd=[sys.executable,str(ROOT/"batch_runner.py"),"--manifest",str(manifest),
             "--json",str(folder/"report.json"),"--html",str(folder/"report.html")]
        proc=subprocess.run(cmd,capture_output=True,text=True,timeout=60*60)
        if proc.returncode!=0:
            raise RuntimeError((proc.stderr or proc.stdout)[-4000:])
        report=json.loads((folder/"report.json").read_text(encoding="utf-8"))
        state.update({"status":"completed","progress":100,"message":"检测完成",
                      "overall_status":report["overall_status"],"summary":report["summary"],
                      "finished_at":time.time()})
        write_state(job_id,state)
    except Exception as e:
        state.update({"status":"failed","progress":100,"message":"检测未完成",
                      "error":str(e),"finished_at":time.time()})
        write_state(job_id,state)

@app.get("/api/health")
def health():
    return {"status":"ok","service":"tender-integrity-workbench","version":"13.0.0"}

@app.post("/api/jobs")
async def create_job(background_tasks:BackgroundTasks,
                     documents:str=Form(...),
                     files:List[UploadFile]=File(...)):
    try:
        docs=json.loads(documents)
        if not isinstance(docs,list) or not docs: raise ValueError("documents 必须是非空数组")
    except Exception as e:
        raise HTTPException(400,f"文件清单格式错误：{e}")
    job_id=uuid.uuid4().hex[:12]
    folder=JOBS/job_id; folder.mkdir(parents=True,exist_ok=False)
    expected=set()
    for d in docs:
        for key in ("source_name","candidate_name","native_manifest_name"):
            name=d.get(key)
            if not name or Path(name).name!=name:
                shutil.rmtree(folder,ignore_errors=True)
                raise HTTPException(400,"上传文件名必须是简单文件名，不能包含路径")
            expected.add(name)
    received={}
    try:
        for f in files:
            name=Path(f.filename or "").name
            if name not in expected or name in received:
                raise HTTPException(400,f"存在未声明或重复的上传文件：{name}")
            size=await save_upload(f,folder/name)
            received[name]=size
        missing=expected-set(received)
        if missing: raise HTTPException(400,f"缺少文件：{', '.join(sorted(missing))}")
        package_docs=[]
        for d in docs:
            fmt=d.get("format")
            if fmt not in ("docx","xlsx"): raise ValueError("format 只支持 docx/xlsx")
            package_docs.append({
              "document_id":d["document_id"],"format":fmt,
              "source":d["source_name"],"candidate":d["candidate_name"],
              "native_manifest":d["native_manifest_name"],"role":d.get("role","")
            })
        package={
          "schema_version":"1.2","package_id":job_id,
          "policy":{
            "default_action":"protect","editable_scope":"explicit_allowlist_only",
            "editable_value_does_not_authorize_style_change":True,
            "unclassified_change":"critical","human_review_never_auto_pass":True,
            "source_hash_required":True
          },
          "documents":package_docs,
          "execution":{"max_workers":min(4,len(package_docs))}
        }
        (folder/"package_manifest.json").write_text(json.dumps(package,ensure_ascii=False,indent=2),encoding="utf-8")
        state={"job_id":job_id,"status":"queued","progress":0,"message":"文件已上传，等待检测",
               "created_at":time.time(),"files":len(received),"bytes":sum(received.values())}
        write_state(job_id,state)
        background_tasks.add_task(execute_job,job_id)
        return {"job_id":job_id,"status":"queued","files":len(received)}
    except HTTPException:
        shutil.rmtree(folder,ignore_errors=True); raise
    except Exception as e:
        shutil.rmtree(folder,ignore_errors=True)
        raise HTTPException(400,str(e))

@app.get("/api/jobs")
def list_jobs():
    items=[]
    for p in sorted(JOBS.iterdir(),key=lambda x:x.stat().st_mtime,reverse=True):
        if p.is_dir() and (p/"state.json").exists():
            items.append(json.loads((p/"state.json").read_text(encoding="utf-8")))
    return {"items":items[:100]}

@app.get("/api/jobs/{job_id}")
def get_job(job_id:str):
    return read_state(job_id)

@app.get("/api/jobs/{job_id}/report")
def get_report(job_id:str):
    p=JOBS/job_id/"report.json"
    if not p.exists(): raise HTTPException(409,"检测报告尚未生成")
    return json.loads(p.read_text(encoding="utf-8"))

@app.get("/api/jobs/{job_id}/report.html")
def get_html_report(job_id:str):
    p=JOBS/job_id/"report.html"
    if not p.exists(): raise HTTPException(409,"HTML报告尚未生成")
    return FileResponse(p,media_type="text/html",filename=f"{job_id}-report.html")


TEMPLATES=STORAGE/"templates"
TEMPLATES.mkdir(parents=True,exist_ok=True)

def validate_template_id(template_id:str):
    if not re.fullmatch(r"[a-f0-9]{12}",template_id):
        raise HTTPException(400,"模板 ID 格式无效")


@app.post("/api/templates/analyze")
async def analyze_template(file:UploadFile=File(...)):
    try:
        from .template_analyzer import analyze_template as analyze
    except ImportError:
        from template_analyzer import analyze_template as analyze
    suffix=Path(file.filename or "").suffix.lower()
    if suffix not in (".docx",".xlsx"): raise HTTPException(400,"仅支持 DOCX / XLSX")
    template_id=uuid.uuid4().hex[:12]
    folder=TEMPLATES/template_id;folder.mkdir(parents=True)
    path=folder/("source"+suffix)
    try:
        await save_upload(file,path)
        result=analyze(path)
        (folder/"analysis.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        return {"template_id":template_id,"filename":file.filename,"analysis":result}
    except Exception as e:
        shutil.rmtree(folder,ignore_errors=True)
        raise HTTPException(400,f"模板分析失败：{e}")

class ManifestDraftRequest(BaseModel):
    template_id:str
    editable_cells:List[str]=[]
    editable_paragraph_indexes:List[int]=[]
    editable_table_columns:List[dict]=[]

@app.post("/api/templates/{template_id}/manifest-draft")
def create_manifest_draft(template_id:str, request:ManifestDraftRequest):
    validate_template_id(template_id)
    folder=TEMPLATES/template_id
    analysis_path=folder/"analysis.json"
    if not analysis_path.exists(): raise HTTPException(404,"模板分析记录不存在")
    analysis=json.loads(analysis_path.read_text(encoding="utf-8"))
    ext=Path(next(folder.glob("source.*"))).suffix.lower()
    allowed_cells=set()
    if ext==".xlsx":
        for sh in analysis["sheets"]:
            allowed_cells.update(c["coordinate"] for c in sh["cells"] if not c["is_formula"])
        unknown=set(request.editable_cells)-allowed_cells
        if unknown: raise HTTPException(400,f"选择了不存在或公式单元格：{sorted(unknown)}")
    else:
        para_indexes={p["index"] for p in analysis["paragraphs"]}
        unknown=set(request.editable_paragraph_indexes)-para_indexes
        if unknown: raise HTTPException(400,f"段落索引不存在：{sorted(unknown)}")
    draft={
      "draft_schema_version":"1.0","status":"DRAFT_REQUIRES_HUMAN_REVIEW",
      "template_id":template_id,"source_sha256":analysis["sha256"],"format":analysis["format"],
      "authorization":{
        "editable_cells":sorted(set(request.editable_cells)),
        "editable_paragraph_indexes":sorted(set(request.editable_paragraph_indexes)),
        "editable_table_columns":request.editable_table_columns
      },
      "protection_policy":{
        "default_action":"protect","unselected_objects":"protected",
        "editable_value_does_not_authorize_style_change":True,
        "formula_cells_always_protected":True,
        "human_confirmation_required":True
      },
      "analysis_summary":{
        "paragraphs":len(analysis.get("paragraphs",[])),
        "tables":len(analysis.get("tables",[])),
        "sheets":len(analysis.get("sheets",[])),
        "images":analysis.get("images_count",sum(s.get("images_count",0) for s in analysis.get("sheets",[])))
      },
      "important":"这是授权草案，不是可直接用于生产检测的原生 Manifest。请复核每个区域的语义、固定标签、格式及业务约束，再由格式专用规则编译器生成检测规则。"
    }
    out=folder/"authorization_draft.json"
    out.write_text(json.dumps(draft,ensure_ascii=False,indent=2),encoding="utf-8")
    return draft

@app.get("/api/templates/{template_id}/manifest-draft")
def download_manifest_draft(template_id:str):
    validate_template_id(template_id)
    p=TEMPLATES/template_id/"authorization_draft.json"
    if not p.exists(): raise HTTPException(404,"尚未生成授权草案")
    return FileResponse(p,media_type="application/json",filename="authorization_draft.json")


class VisualCompileRequest(BaseModel):
    confirmed: bool
    source_sha256: str
    sheets: List[dict]

@app.post("/api/templates/{template_id}/compile")
def compile_visual_manifest(template_id:str, request:VisualCompileRequest):
    validate_template_id(template_id)
    folder=TEMPLATES/template_id
    analysis_path=folder/"analysis.json"
    source_files=list(folder.glob("source.*"))
    if not analysis_path.exists() or not source_files:
        raise HTTPException(404,"模板分析记录或原始文件不存在")
    analysis=json.loads(analysis_path.read_text(encoding="utf-8"))
    if request.confirmed is not True:
        raise HTTPException(400,"必须人工确认授权配置")
    if request.source_sha256 != analysis.get("sha256"):
        raise HTTPException(400,"模板哈希不匹配，请重新分析")
    if analysis.get("format")!="xlsx":
        raise HTTPException(400,"当前可视化编译器先支持 Excel；Word 句内字段编译仍需单独适配")
    try:
        try:
            from compiler_v16 import compile_xlsx_multi
        except ImportError:
            import sys
            sys.path.insert(0,str(ROOT))
            from compiler_v16 import compile_xlsx_multi
        config={"confirmed":request.confirmed,"source_sha256":request.source_sha256,"sheets":request.sheets}
        out=folder/"compiled_manifests"
        index=compile_xlsx_multi(source_files[0],config,out)
        return {"status":"COMPILED_REQUIRES_REVIEW","template_id":template_id,
                "index":index,"download_url":f"/api/templates/{template_id}/compiled"}
    except Exception as e:
        raise HTTPException(400,f"规则编译失败：{e}")

@app.get("/api/templates/{template_id}/compiled")
def download_compiled_index(template_id:str):
    validate_template_id(template_id)
    p=TEMPLATES/template_id/"compiled_manifests"/"index.json"
    if not p.exists(): raise HTTPException(404,"尚未生成编译结果")
    return FileResponse(p,media_type="application/json",filename="manifest-index.json")


@app.post("/api/templates/{template_id}/detect")
async def detect_candidate(template_id:str, background_tasks:BackgroundTasks,
                           candidate:UploadFile=File(...)):
    validate_template_id(template_id)
    folder=TEMPLATES/template_id
    source_files=list(folder.glob("source.*"))
    index_path=folder/"compiled_manifests"/"index.json"
    if not source_files or not index_path.exists():
        raise HTTPException(409,"请先分析原始模板并编译 Excel 授权规则")
    source=source_files[0]
    if Path(candidate.filename or "").suffix.lower() != ".xlsx":
        raise HTTPException(400,"当前自动检测入口仅接受 XLSX 候选文件")
    job_id=uuid.uuid4().hex[:12]
    job_folder=JOBS/job_id;job_folder.mkdir(parents=True)
    shutil.copy2(source,job_folder/source.name)
    candidate_path=job_folder/"candidate.xlsx"
    await save_upload(candidate,candidate_path)
    index=json.loads(index_path.read_text(encoding="utf-8"))
    manifest_entries=index.get("sheet_manifests",[])
    if not manifest_entries:
        shutil.rmtree(job_folder,ignore_errors=True)
        raise HTTPException(400,"编译索引中没有工作表规则")
    docs=[]
    for i,item in enumerate(manifest_entries):
        src_manifest=(folder/"compiled_manifests"/item["manifest"])
        if not src_manifest.is_file():
            shutil.rmtree(job_folder,ignore_errors=True)
            raise HTTPException(400,f"缺少工作表 Manifest：{item['manifest']}")
        dest=job_folder/f"sheet_{i+1}.manifest.json"
        shutil.copy2(src_manifest,dest)
        docs.append({"document_id":f"{template_id}-sheet-{i+1}","format":"xlsx",
                     "role":f"工作表：{item['sheet']}","source":source.name,
                     "candidate":candidate_path.name,"native_manifest":dest.name})
    package={"schema_version":"1.2","package_id":job_id,
      "policy":{"default_action":"protect","editable_scope":"explicit_allowlist_only",
        "editable_value_does_not_authorize_style_change":True,"unclassified_change":"critical",
        "human_review_never_auto_pass":True,"source_hash_required":True},
      "documents":docs,"execution":{"max_workers":min(4,len(docs))}}
    (job_folder/"package_manifest.json").write_text(json.dumps(package,ensure_ascii=False,indent=2),encoding="utf-8")
    write_state(job_id,{"job_id":job_id,"status":"queued","progress":0,
        "message":"候选文件已上传，等待逐工作表检测","files":2+len(docs),"created_at":time.time()})
    background_tasks.add_task(execute_job,job_id)
    return {"job_id":job_id,"status":"queued","sheets":len(docs)}


class WordCompileRequest(BaseModel):
    confirmed: bool
    source_sha256: str
    boundary: dict
    editable_paragraphs: List[dict] = []
    tables: List[dict] = []
    protected_parts: dict = {"header": True, "footer": True, "images": True}

@app.post("/api/templates/{template_id}/compile-word")
def compile_word_manifest(template_id:str, request:WordCompileRequest):
    validate_template_id(template_id)
    folder=TEMPLATES/template_id
    analysis_path=folder/"analysis.json"
    sources=list(folder.glob("source.docx"))
    if not analysis_path.exists() or not sources:
        raise HTTPException(404,"Word 模板不存在，请先上传并分析 DOCX")
    analysis=json.loads(analysis_path.read_text(encoding="utf-8"))
    if not request.confirmed:
        raise HTTPException(400,"必须人工确认授权配置")
    if request.source_sha256 != analysis.get("sha256"):
        raise HTTPException(400,"原始模板哈希不匹配")
    if not request.boundary.get("start_regex") or not request.boundary.get("end_regex"):
        raise HTTPException(400,"必须配置唯一的起始与结束锚点")
    try:
        sys.path.insert(0,str(ROOT/"材料"/"word"))
        import manifest_docx_engine as we
        blocks=we.read_blocks(sources[0])
        we.find_boundary(blocks,request.boundary["start_regex"],request.boundary["end_regex"])
        seen_table_anchors=set()
        for trule in request.tables:
            anchor=trule.get("anchor_regex")
            if anchor in seen_table_anchors: raise ValueError("同一表格不能重复配置，请检查表格锚点")
            seen_table_anchors.add(anchor)
            if not anchor: raise ValueError("表格规则缺少 anchor_regex")
            matches=[b for b in blocks if b["kind"]=="table" and we.table_anchor_matches(b,trule["anchor_regex"])]
            if len(matches)!=1: raise ValueError(f"表格锚点必须唯一匹配，当前匹配数：{len(matches)}")
            col_count=len(matches[0]["rows"][0]["cells"]) if matches[0]["rows"] else 0
            key_col=int(trule.get("business_key_column",0))
            protected=set(int(x) for x in trule.get("protected_columns",[]))
            editable=set(int(x) for x in trule.get("editable_columns",[]))
            if key_col<0 or key_col>=col_count: raise ValueError("业务主键列超出表格范围")
            if protected & editable: raise ValueError("同一列不能同时设置为保护列和可编辑列")
            if any(x<0 or x>=col_count for x in protected|editable): raise ValueError("表格授权列索引超出范围")
            if key_col not in protected: raise ValueError("业务主键列必须属于保护列")
        for rule in request.editable_paragraphs:
            idx=int(rule["source_relative_index"])
            if idx<0: raise ValueError("段落相对索引不能为负数")
            for slot in rule.get("slots",[]):
                if not slot.get("text"): raise ValueError("占位符原文不能为空")
                if not any(slot["text"] in b.get("text","") for b in blocks if b["kind"]=="paragraph"):
                    raise ValueError(f"找不到占位符原文：{slot['text']}")
                re.compile(slot.get("candidate_regex",r".{1,120}?"))
        manifest={"manifest_version":"1.2","object_id":template_id,
            "source_sha256":analysis["sha256"],"boundary":request.boundary,
            "editable_paragraphs":request.editable_paragraphs,"tables":request.tables,
            "protected_parts":request.protected_parts,
            "visual_comparison":{"enabled":True,"dpi":96}}
        out=folder/"word_manifest.json"
        out.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
        return {"status":"COMPILED_REQUIRES_REVIEW","manifest":manifest,
                "download_url":f"/api/templates/{template_id}/word-manifest"}
    except Exception as e:
        raise HTTPException(400,f"Word 规则编译失败：{e}")

@app.get("/api/templates/{template_id}/word-manifest")
def download_word_manifest(template_id:str):
    validate_template_id(template_id)
    p=TEMPLATES/template_id/"word_manifest.json"
    if not p.exists(): raise HTTPException(404,"尚未编译 Word Manifest")
    return FileResponse(p,media_type="application/json",filename="word_manifest.json")

def execute_word_job(job_id:str):
    folder=JOBS/job_id
    state=read_state(job_id)
    state.update({"status":"running","progress":20,"message":"正在执行 Word 结构与格式检测"})
    write_state(job_id,state)
    try:
        sys.path.insert(0,str(ROOT/"材料"/"word"))
        import manifest_docx_engine as we
        result=we.evaluate(folder/"source.docx",folder/"candidate.docx",folder/"word_manifest.json")
        (folder/"report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        html="<html><meta charset='utf-8'><title>Word 完整性检测报告</title><body><h1>Word 完整性检测报告</h1><pre>"+json.dumps(result,ensure_ascii=False,indent=2)+"</pre></body></html>"
        (folder/"report.html").write_text(html,encoding="utf-8")
        state.update({"status":"completed","progress":100,"message":"Word 检测完成",
            "overall_status":result["status"],"summary":result["counts"],"finished_at":time.time()})
        write_state(job_id,state)
    except Exception as e:
        state.update({"status":"failed","progress":100,"message":"Word 检测失败","error":str(e),"finished_at":time.time()})
        write_state(job_id,state)

@app.post("/api/templates/{template_id}/detect-word")
async def detect_word_candidate(template_id:str, background_tasks:BackgroundTasks,
                                candidate:UploadFile=File(...)):
    validate_template_id(template_id)
    folder=TEMPLATES/template_id
    source=folder/"source.docx"; manifest=folder/"word_manifest.json"
    if not source.exists() or not manifest.exists():
        raise HTTPException(409,"请先分析 Word 模板并编译 Word Manifest")
    if Path(candidate.filename or "").suffix.lower()!=".docx":
        raise HTTPException(400,"候选文件必须为 DOCX")
    job_id=uuid.uuid4().hex[:12]; job=JOBS/job_id;job.mkdir(parents=True)
    try:
        shutil.copy2(source,job/"source.docx")
        shutil.copy2(manifest,job/"word_manifest.json")
        await save_upload(candidate,job/"candidate.docx")
        write_state(job_id,{"job_id":job_id,"status":"queued","progress":0,
            "message":"Word 候选文件已上传","files":3,"created_at":time.time()})
        background_tasks.add_task(execute_word_job,job_id)
        return {"job_id":job_id,"status":"queued"}
    except Exception:
        shutil.rmtree(job,ignore_errors=True);raise


def validate_smart_job_id(job_id:str):
    if not re.fullmatch(r"[a-f0-9]{12}",job_id):
        raise HTTPException(400,"任务 ID 格式无效")


@app.post("/api/smart/word-detect")
async def smart_word_detect(tender_file:UploadFile=File(...), bid_file:List[UploadFile]=File(...)):
    if Path(tender_file.filename or "").suffix.lower() != ".docx":
        raise HTTPException(400,"招标文件必须为 DOCX")
    if not bid_file or any(Path(f.filename or "").suffix.lower() != ".docx" for f in bid_file):
        raise HTTPException(400,"我方投标文件必须为 DOCX")
    names=[Path(f.filename.replace("\\","/")).name for f in bid_file]
    if len(set(names))!=len(names):
        raise HTTPException(400,"投标分册存在同名文件，请重命名后再上传")
    job_id=uuid.uuid4().hex[:12]
    folder=JOBS/job_id
    folder.mkdir(parents=True,exist_ok=False)
    try:
        tender_path=folder/"tender.docx"
        paths=[folder/("bid.docx" if i==0 else f"bid_{i+1}.docx") for i in range(len(names))]
        await save_upload(tender_file,tender_path)
        for upload,path in zip(bid_file,paths):
            await save_upload(upload,path)
        write_state(job_id,{"job_id":job_id,"status":"running","progress":20,
            "message":"正在自动定位招标文件格式章节并比对","files":1+len(paths),
            "tender_file":tender_file.filename,"bid_file":"、".join(names),"bid_files":names,
            "created_at":time.time()})
        sys.path.insert(0,str(ROOT))
        from smart_word_compare import analyze_volumes, render_html
        asset_dir=folder/"align_assets"
        result=await run_in_threadpool(analyze_volumes,tender_path,paths,asset_dir,f"/api/smart/asset/{job_id}",names)
        result["tender_file"]=tender_file.filename
        (folder/"smart_report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        (folder/"smart_report.html").write_text(render_html(result),encoding="utf-8")
        write_state(job_id,{"job_id":job_id,"status":"completed","progress":100,
            "message":"智能比对完成","overall_status":result["status"],
            "summary":result["summary"],"critical":result["summary"]["critical"],
            "manual_review":result["summary"]["manual_review"],
            "tender_file":tender_file.filename,
            "bid_file":"、".join(names),"bid_files":names,"created_at":time.time(),"finished_at":time.time()})
        return {"job_id":job_id,"status":result["status"],"result":result,
                "report_url":f"/api/smart/report/{job_id}",
                "html_url":f"/api/smart/report/{job_id}/html"}
    except HTTPException:
        shutil.rmtree(folder,ignore_errors=True)
        raise
    except ValueError as e:
        write_state(job_id,{"job_id":job_id,"status":"failed","progress":100,
            "message":"智能比对失败","error":str(e),"finished_at":time.time()})
        raise HTTPException(400,str(e))
    except Exception as e:
        write_state(job_id,{"job_id":job_id,"status":"failed","progress":100,
            "message":"智能比对失败","error":str(e),"finished_at":time.time()})
        raise HTTPException(500,f"智能比对失败：{e}")


@app.post("/api/smart/excel-detect")
async def smart_excel_detect(tender_file:UploadFile=File(...), bid_file:UploadFile=File(...)):
    if Path(tender_file.filename or "").suffix.lower() != ".xlsx":
        raise HTTPException(400,"招标模板必须为 XLSX")
    if Path(bid_file.filename or "").suffix.lower() != ".xlsx":
        raise HTTPException(400,"我方投标文件必须为 XLSX")
    job_id=uuid.uuid4().hex[:12]
    folder=JOBS/job_id
    folder.mkdir(parents=True,exist_ok=False)
    try:
        tender_path=folder/"tender.xlsx"
        bid_path=folder/"bid.xlsx"
        await save_upload(tender_file,tender_path)
        await save_upload(bid_file,bid_path)
        write_state(job_id,{"job_id":job_id,"status":"running","progress":20,
            "message":"正在逐个工作表比对单元格、公式、格式与图片","files":2,
            "tender_file":tender_file.filename,"bid_file":bid_file.filename,
            "created_at":time.time()})
        sys.path.insert(0,str(ROOT))
        from smart_excel_compare import analyze_excel_pair, render_html as render_excel_html
        asset_dir=folder/"align_assets"
        result=await run_in_threadpool(analyze_excel_pair,tender_path,bid_path,asset_dir,f"/api/smart/asset/{job_id}")
        (folder/"smart_report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        (folder/"smart_report.html").write_text(render_excel_html(result),encoding="utf-8")
        write_state(job_id,{"job_id":job_id,"status":"completed","progress":100,
            "message":"智能比对完成","overall_status":result["status"],
            "summary":result["summary"],"critical":result["summary"]["critical"],
            "manual_review":result["summary"]["manual_review"],
            "tender_file":tender_file.filename,
            "bid_file":bid_file.filename,"created_at":time.time(),"finished_at":time.time()})
        return {"job_id":job_id,"status":result["status"],"result":result,
                "report_url":f"/api/smart/report/{job_id}",
                "html_url":f"/api/smart/report/{job_id}/html"}
    except HTTPException:
        shutil.rmtree(folder,ignore_errors=True)
        raise
    except ValueError as e:
        write_state(job_id,{"job_id":job_id,"status":"failed","progress":100,
            "message":"智能比对失败","error":str(e),"finished_at":time.time()})
        raise HTTPException(400,str(e))
    except Exception as e:
        write_state(job_id,{"job_id":job_id,"status":"failed","progress":100,
            "message":"智能比对失败","error":str(e),"finished_at":time.time()})
        raise HTTPException(500,f"智能比对失败：{e}")


@app.get("/api/smart/asset/{job_id}/{which}/{filename}")
def get_smart_asset(job_id:str,which:str,filename:str):
    validate_smart_job_id(job_id)
    if which not in ("tender","bid") or not re.fullmatch(r"[A-Za-z0-9_.-]+",filename):
        raise HTTPException(400,"资源参数无效")
    base=(JOBS/job_id/"align_assets"/which).resolve()
    p=(base/filename).resolve()
    if base not in p.parents or not p.is_file():
        raise HTTPException(404,"图片资源不存在")
    media=mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    return FileResponse(p,media_type=media)


@app.get("/api/smart/report/{job_id}")
def get_smart_report(job_id:str):
    validate_smart_job_id(job_id)
    p=JOBS/job_id/"smart_report.json"
    if not p.exists(): raise HTTPException(404,"智能比对报告不存在")
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/api/smart/report/{job_id}/html")
def get_smart_report_html(job_id:str):
    validate_smart_job_id(job_id)
    p=JOBS/job_id/"smart_report.html"
    if not p.exists(): raise HTTPException(404,"智能比对报告不存在")
    return FileResponse(p,media_type="text/html",filename=f"{job_id}-smart-report.html")
