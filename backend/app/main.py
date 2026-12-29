from pathlib import Path
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from typing import List
import json, uuid, shutil, sys, time, re, mimetypes

ROOT=Path(__file__).resolve().parents[2]
STORAGE=ROOT/"backend"/"storage"
JOBS=STORAGE/"jobs"
JOBS.mkdir(parents=True,exist_ok=True)
app=FastAPI(title="Tender Integrity Workbench",version="13.0.0")
app.add_middleware(CORSMiddleware,allow_origins=["http://localhost:5173","http://127.0.0.1:5173"],allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
MAX_FILE=300*1024*1024
ALLOWED={".docx",".xlsx"}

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

@app.get("/api/health")
def health():
    return {"status":"ok","service":"tender-integrity-workbench","version":"13.0.0"}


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
