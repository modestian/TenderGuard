from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, BackgroundTasks, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from typing import List
from pydantic import BaseModel
import contextlib, json, uuid, shutil, sys, time, re, mimetypes, os, hashlib, threading
from . import auth
from .libreoffice import LibreOfficeError, libreoffice_status, render_pdf

ROOT=Path(__file__).resolve().parents[2]
STORAGE=Path(os.getenv("TENDER_STORAGE_DIR") or (ROOT/"temp"))
JOBS=STORAGE/"jobs"
JOBS.mkdir(parents=True,exist_ok=True)
AUTH_DB=STORAGE/"auth.sqlite3"
SESSION_COOKIE_SECURE=os.getenv("TENDER_COOKIE_SECURE")=="1"
MAX_JOBS=10
app=FastAPI(title="Tender Integrity Workbench",version="13.0.0")
app.add_middleware(CORSMiddleware,allow_origins=["http://localhost:5173","http://127.0.0.1:5173"],allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
MAX_FILE=300*1024*1024
ALLOWED={".docx",".xlsx"}
ACTIVE_JOBS=set()
CANCELLED=set()
JOBS_LOCK=threading.RLock()
_LOCK_LOCAL=threading.local()
DETECT_SEMAPHORE=threading.BoundedSemaphore(max(1,int(os.getenv("MAX_CONCURRENT_DETECTIONS","2"))))

class JobCancelled(Exception):
    pass


def _pid_alive(pid):
    try:
        pid=int(pid)
    except (TypeError,ValueError):
        return False
    if pid<=0:
        return False
    if pid==os.getpid():
        return True
    if sys.platform=="win32":
        import ctypes
        STILL_ACTIVE=259
        PROCESS_QUERY_LIMITED_INFORMATION=0x1000
        SYNCHRONIZE=0x00100000
        kernel32=ctypes.windll.kernel32
        handle=kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE,False,pid)
        if not handle:
            return False
        try:
            code=ctypes.c_ulong()
            return bool(kernel32.GetExitCodeProcess(handle,ctypes.byref(code))) and code.value==STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid,0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@contextlib.contextmanager
def jobs_guard():
    with JOBS_LOCK:
        depth=getattr(_LOCK_LOCAL,"depth",0)
        if depth:
            _LOCK_LOCAL.depth=depth+1
            try:
                yield
            finally:
                _LOCK_LOCAL.depth=depth
            return
        lock_path=JOBS.parent/".jobs.lock"
        lock_path.parent.mkdir(parents=True,exist_ok=True)
        handle=open(lock_path,"a+b")
        try:
            handle.seek(0,os.SEEK_END)
            if handle.tell()==0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if sys.platform=="win32":
                import msvcrt
                while True:
                    try:
                        msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                        break
                    except OSError:
                        time.sleep(0.02)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX)
            _LOCK_LOCAL.depth=1
            try:
                yield
            finally:
                _LOCK_LOCAL.depth=0
                try:
                    if sys.platform=="win32":
                        import msvcrt
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(handle.fileno(),fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            handle.close()


def is_job_active(tenant_id,job_id,state=None):
    if job_key(tenant_id,job_id) in ACTIVE_JOBS:
        return True
    if state is None:
        try:
            state=read_state(tenant_id,job_id)
        except Exception:
            return False
    if state.get("status") not in ("pending","running","queued"):
        return False
    return _pid_alive(state.get("owner_pid"))

class AuthPayload(BaseModel):
    username:str
    password:str

class RenamePayload(BaseModel):
    name:str=""

def current_user(request:Request):
    user=auth.get_session_user(AUTH_DB,request.cookies.get(auth.COOKIE_NAME))
    if not user:
        raise HTTPException(401,"请先登录")
    return user

def _set_session_cookie(response:Response,token:str):
    response.set_cookie(auth.COOKIE_NAME,token,max_age=auth.SESSION_TTL,httponly=True,
                        samesite="lax",secure=SESSION_COOKIE_SECURE,path="/")

def job_key(tenant_id,job_id):
    return (tenant_id,job_id)

def job_dir(tenant_id,job_id):
    return JOBS/tenant_id/job_id

def tenant_jobs_root(tenant_id):
    path=JOBS/tenant_id
    path.mkdir(parents=True,exist_ok=True)
    return path

def check_cancelled(tenant_id,job_id):
    if job_key(tenant_id,job_id) in CANCELLED:
        raise JobCancelled()
    try:
        state=json.loads((job_dir(tenant_id,job_id)/"state.json").read_text(encoding="utf-8"))
    except Exception:
        return
    if state.get("cancel_requested"):
        raise JobCancelled()

def read_state(tenant_id,job_id):
    p=job_dir(tenant_id,job_id)/"state.json"
    if not p.exists(): raise HTTPException(404,"任务不存在")
    return json.loads(p.read_text(encoding="utf-8"))

def write_state(tenant_id,job_id,state):
    with jobs_guard():
        p=job_dir(tenant_id,job_id)/"state.json"
        if "name" not in state and p.is_file():
            try:
                previous=json.loads(p.read_text(encoding="utf-8"))
                if previous.get("name"):
                    state={**state,"name":previous.get("name")}
            except Exception:
                pass
        tmp=p.with_name(f"state.json.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding="utf-8")
        tmp.replace(p)


def write_completed_state(tenant_id,job_id,state):
    with jobs_guard():
        try:
            current=read_state(tenant_id,job_id)
        except Exception:
            current={}
        if current.get("cancel_requested") or job_key(tenant_id,job_id) in CANCELLED:
            raise JobCancelled()
        write_state(tenant_id,job_id,state)


def report_progress(tenant_id,job_id,progress,message,stage):
    try:
        with jobs_guard():
            state=read_state(tenant_id,job_id)
            if state.get("cancel_requested") or job_key(tenant_id,job_id) in CANCELLED:
                return
            state.update(status="running",stage=stage,progress=max(0,min(99,int(round(progress)))),
                         message=message,updated_at=time.time())
            write_state(tenant_id,job_id,state)
    except Exception:
        pass


def _cleanup_partial_outputs(folder):
    for name in ("smart_report.json","smart_report.html"):
        try:
            (folder/name).unlink()
        except OSError:
            pass
    for name in ("align_assets","trial"):
        shutil.rmtree(folder/name,ignore_errors=True)


def finalize_cancelled_job(tenant_id,job_id):
    key=job_key(tenant_id,job_id)
    with jobs_guard():
        CANCELLED.discard(key)
        folder=job_dir(tenant_id,job_id)
        if not folder.is_dir():
            return
        try:
            state=read_state(tenant_id,job_id)
        except Exception:
            state={}
        if not state.get("sources_ready"):
            shutil.rmtree(folder,ignore_errors=True)
            return
        _cleanup_partial_outputs(folder)
        finished=time.time()
        state.pop("error",None)
        state.update(status="cancelled",stage="cancelled",progress=0,message="已停止检测",
                     cancel_requested=True,updated_at=finished,finished_at=finished)
        write_state(tenant_id,job_id,state)


async def _save_pending_cancelled_job(tenant_id,job_id,tender_upload,bid_uploads,folder,paths,names,trial=False):
    now=time.time()
    write_state(tenant_id,job_id,{
        "job_id":job_id,"status":"cancelled","stage":"cancelled","progress":0,
        "message":"已停止检测","files":1+len(paths),
        "tender_file":tender_upload.filename,"bid_file":"、".join(names),"bid_files":names,
        "started_at":now,"updated_at":now,"created_at":now,"finished_at":now,
        "cancel_requested":True,"sources_ready":True,"trial":bool(trial)})
    try:
        await save_upload(tender_upload,paths[0])
        for upload,path in zip(bid_uploads,paths[1:]):
            await save_upload(upload,path)
    except Exception:
        shutil.rmtree(folder,ignore_errors=True)
        raise HTTPException(409,"检测已停止")

async def save_upload(upload, destination):
    suffix=Path(upload.filename or "").suffix.lower()
    if suffix not in ALLOWED: raise HTTPException(400,f"不支持的文件类型：{suffix}")
    destination.parent.mkdir(parents=True,exist_ok=True)
    size=0
    digest=hashlib.sha256()
    with destination.open("wb") as out:
        while True:
            chunk=await upload.read(1024*1024)
            if not chunk: break
            size+=len(chunk)
            if size>MAX_FILE:
                out.close(); destination.unlink(missing_ok=True)
                raise HTTPException(413,"单个文件不能超过300MB")
            digest.update(chunk)
            out.write(chunk)
    if size==0:
        destination.unlink(missing_ok=True)
        raise HTTPException(400,"不能上传空文件")
    return size, digest.hexdigest()

@app.get("/api/health")
def health():
    return {"status":"ok","service":"tender-integrity-workbench","version":"13.0.0"}


@app.get("/api/auth/me")
def auth_me(request:Request):
    user=auth.get_session_user(AUTH_DB,request.cookies.get(auth.COOKIE_NAME))
    return {"authenticated":bool(user),"user":user}


@app.post("/api/auth/register")
def auth_register(payload:AuthPayload,response:Response):
    try:
        user=auth.register_user(AUTH_DB,payload.username,payload.password)
    except auth.UsernameTaken as exc:
        raise HTTPException(409,str(exc))
    except auth.AuthError as exc:
        raise HTTPException(400,str(exc))
    token=auth.create_session(AUTH_DB,user["id"])
    _set_session_cookie(response,token)
    return {"authenticated":True,"user":user}


@app.post("/api/auth/login")
def auth_login(payload:AuthPayload,response:Response):
    user=auth.authenticate_user(AUTH_DB,payload.username,payload.password)
    if not user:
        raise HTTPException(401,"账号或密码错误")
    token=auth.create_session(AUTH_DB,user["id"])
    _set_session_cookie(response,token)
    return {"authenticated":True,"user":user}


@app.post("/api/auth/logout")
def auth_logout(request:Request,response:Response):
    auth.delete_session(AUTH_DB,request.cookies.get(auth.COOKIE_NAME))
    response.delete_cookie(auth.COOKIE_NAME,path="/")
    return {"ok":True}


def validate_job_id(job_id:str):
    if not re.fullmatch(r"[a-f0-9]{12}",job_id):
        raise HTTPException(400,"任务 ID 格式无效")


@app.post("/api/smart/jobs")
def create_smart_job(user:dict=Depends(current_user)):
    tenant_id=user["id"]
    with jobs_guard():
        root=tenant_jobs_root(tenant_id)
        job_id=uuid.uuid4().hex[:12]
        while (root/job_id).exists():
            job_id=uuid.uuid4().hex[:12]
        now=time.time()
        (root/job_id).mkdir(parents=True,exist_ok=False)
        write_state(tenant_id,job_id,{
            "job_id":job_id,"status":"pending","stage":"pending","progress":0,
            "message":"等待上传文件…","owner_pid":os.getpid(),
            "created_at":now,"updated_at":now})
    return {"job_id": job_id}


def _job_activity(state,folder):
    timestamps=[]
    for key in ("finished_at","last_used_at","updated_at","created_at"):
        value=state.get(key)
        if value is None:
            continue
        try:
            timestamps.append(float(value))
        except (TypeError,ValueError):
            pass
    if timestamps:
        return max(timestamps)
    for path in (folder/"state.json",folder):
        try:
            return path.stat().st_mtime
        except OSError:
            continue
    return 0.0


def cleanup_extra_jobs(tenant_id):
    with jobs_guard():
        removed=[]
        root=JOBS/tenant_id
        if not root.exists():
            return removed
        now=time.time()
        completed=[]
        active_present=False
        for folder in root.iterdir():
            if not folder.is_dir():
                continue
            state={}
            state_path=folder/"state.json"
            if state_path.is_file():
                try:
                    state=json.loads(state_path.read_text(encoding="utf-8"))
                except Exception:
                    state={}
            status=state.get("status")
            if status=="pending":
                age=now-float(state.get("created_at") or state.get("updated_at") or 0)
                if age>3600 or not _pid_alive(state.get("owner_pid")):
                    shutil.rmtree(folder,ignore_errors=True)
                    CANCELLED.discard(job_key(tenant_id,folder.name))
                    removed.append(folder.name)
                continue
            if is_job_active(tenant_id,folder.name,state):
                active_present=True
                continue
            if status not in ("completed","cancelled"):
                shutil.rmtree(folder,ignore_errors=True)
                CANCELLED.discard(job_key(tenant_id,folder.name))
                removed.append(folder.name)
                continue
            completed.append((_job_activity(state,folder),folder.name,folder))
        completed.sort(key=lambda item:(item[0],item[1]),reverse=True)
        if active_present:
            return removed
        for _activity,name,folder in completed[MAX_JOBS:]:
            shutil.rmtree(folder,ignore_errors=True)
            CANCELLED.discard(job_key(tenant_id,name))
            removed.append(name)
        return removed


@app.on_event("startup")
def on_startup():
    try:
        auth.init_db(AUTH_DB)
        for tenant_id in auth.list_user_ids(AUTH_DB):
            cleanup_extra_jobs(tenant_id)
    except Exception:
        pass

@app.get("/api/smart/recent-jobs")
def get_recent_jobs(limit:int=10,user:dict=Depends(current_user)):
    tenant_id=user["id"]
    limit=max(1,min(50,limit))
    try:
        cleanup_extra_jobs(tenant_id)
    except Exception:
        pass
    running_items=[]
    completed_items=[]
    root=tenant_jobs_root(tenant_id)
    for folder in root.iterdir():
        if not folder.is_dir(): continue
        state_path=folder/"state.json"
        if not state_path.is_file(): continue
        try:
            state=json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        status=state.get("status")
        if status in ("running","queued"):
            if not is_job_active(tenant_id,folder.name,state): continue
            activity=_job_activity(state,folder)
            started=state.get("started_at") or state.get("created_at") or state.get("updated_at") or state_path.stat().st_mtime
            bid_files=state.get("bid_files") or ([state.get("bid_file")] if state.get("bid_file") else [])
            ext=Path(state.get("tender_file") or "").suffix.lower()
            running_items.append((activity,{
                "job_id": state.get("job_id") or folder.name,
                "name": state.get("name") or "",
                "tender_file": state.get("tender_file") or "",
                "bid_file": state.get("bid_file") or "、".join(bid_files),
                "bid_files": bid_files,
                "status": "running",
                "summary": {},
                "progress": state.get("progress",0),
                "message": state.get("message") or "",
                "started_at": float(started),
                "finished_at": 0,
                "has_trial": (folder/"trial"/"smart_report.json").is_file(),
                "kind": "excel" if ext==".xlsx" else "docx",
            }))
            continue
        if status=="cancelled":
            if is_job_active(tenant_id,folder.name,state): continue
            finished=state.get("finished_at") or state.get("updated_at") or state_path.stat().st_mtime
            activity=_job_activity(state,folder)
            bid_files=state.get("bid_files") or ([state.get("bid_file")] if state.get("bid_file") else [])
            ext=Path(state.get("tender_file") or "").suffix.lower()
            completed_items.append((activity,{
                "job_id": state.get("job_id") or folder.name,
                "name": state.get("name") or "",
                "tender_file": state.get("tender_file") or "",
                "bid_file": state.get("bid_file") or "、".join(bid_files),
                "bid_files": bid_files,
                "status": "cancelled",
                "summary": {},
                "message": state.get("message") or "已停止检测",
                "started_at": float(state.get("started_at") or finished),
                "finished_at": float(finished),
                "last_used_at": 0,
                "has_trial": False,
                "trial": bool(state.get("trial")),
                "kind": "excel" if ext==".xlsx" else "docx",
            }))
            continue
        if status!="completed" or not (folder/"smart_report.json").is_file():
            continue
        finished=state.get("finished_at") or state.get("updated_at") or state_path.stat().st_mtime
        activity=_job_activity(state,folder)
        bid_files=state.get("bid_files") or ([state.get("bid_file")] if state.get("bid_file") else [])
        ext=Path(state.get("tender_file") or "").suffix.lower()
        completed_items.append((activity,{
            "job_id": state.get("job_id") or folder.name,
            "name": state.get("name") or "",
            "tender_file": state.get("tender_file") or "",
            "bid_file": state.get("bid_file") or "、".join(bid_files),
            "bid_files": bid_files,
            "status": state.get("overall_status") or "",
            "summary": state.get("summary") or {},
            "started_at": float(state.get("started_at") or finished),
            "finished_at": float(finished),
            "last_used_at": float(state.get("last_used_at") or 0),
            "has_trial": (folder/"trial"/"smart_report.json").is_file(),
            "trial": bool(state.get("trial")),
            "kind": "excel" if ext==".xlsx" else "docx",
        }))
    running_items.sort(key=lambda item:(item[0],item[1]["job_id"]), reverse=True)
    completed_items.sort(key=lambda item:(item[0],item[1]["job_id"]), reverse=True)
    items=[]
    seen=set()
    for item in [item for _activity,item in running_items]+[item for _activity,item in completed_items[:limit]]:
        if item["job_id"] in seen:
            continue
        seen.add(item["job_id"])
        items.append(item)
    return {"items": items}


@app.post("/api/smart/jobs/{job_id}/rename")
def rename_smart_job(job_id:str,payload:RenamePayload,user:dict=Depends(current_user)):
    tenant_id=user["id"]
    validate_job_id(job_id)
    clean=re.sub(r"\s+"," ",payload.name or "").strip()
    if len(clean)>80:
        raise HTTPException(400,"任务名称不能超过 80 个字符")
    folder=job_dir(tenant_id,job_id)
    with jobs_guard():
        if not folder.is_dir():
            raise HTTPException(404,"任务不存在")
        state_path=folder/"state.json"
        if not state_path.is_file():
            raise HTTPException(404,"任务状态不存在")
        try:
            state=json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            raise HTTPException(404,"任务状态无法读取")
        state["name"]=clean
        write_state(tenant_id,job_id,state)
    return {"ok":True,"job_id":job_id,"name":clean}


@app.delete("/api/smart/jobs/{job_id}")
def delete_smart_job(job_id:str,user:dict=Depends(current_user)):
    tenant_id=user["id"]
    validate_job_id(job_id)
    folder=job_dir(tenant_id,job_id)
    with jobs_guard():
        if not folder.is_dir():
            raise HTTPException(404,"任务不存在")
        key=job_key(tenant_id,job_id)
        state={}
        state_path=folder/"state.json"
        if state_path.is_file():
            try:
                state=json.loads(state_path.read_text(encoding="utf-8"))
            except Exception:
                state={}
        if is_job_active(tenant_id,job_id,state):
            raise HTTPException(409,"任务正在检测，请先停止检测")
        CANCELLED.discard(key)
        shutil.rmtree(folder,ignore_errors=True)
    return {"ok":True}


@app.post("/api/smart/jobs/{job_id}/cancel")
def cancel_smart_job(job_id:str,user:dict=Depends(current_user)):
    tenant_id=user["id"]
    validate_job_id(job_id)
    key=job_key(tenant_id,job_id)
    folder=job_dir(tenant_id,job_id)
    with jobs_guard():
        if not folder.is_dir():
            raise HTTPException(404,"任务不存在")
        state_path=folder/"state.json"
        if state_path.is_file():
            try:
                state=json.loads(state_path.read_text(encoding="utf-8"))
            except Exception:
                state={}
            status=state.get("status")
            if status in ("completed","failed"):
                return {"ok":False,"status":status}
            if status=="cancelled":
                return {"ok":True,"status":"cancelled"}
            pending=status=="pending"
            state.update(cancel_requested=True,
                         message="等待上传完成后停止…" if pending else "正在停止检测…",
                         updated_at=time.time())
            write_state(tenant_id,job_id,state)
            CANCELLED.add(key)
            return {"ok":True,**({"pending":True} if pending else {})}
        CANCELLED.add(key)
    return {"ok":True}

@app.get("/api/smart/jobs/{job_id}")
def get_smart_job(job_id:str,user:dict=Depends(current_user)):
    tenant_id=user["id"]
    validate_job_id(job_id)
    state=read_state(tenant_id,job_id)
    started=state.get("started_at") or state.get("created_at") or time.time()
    finished=state.get("finished_at")
    end=finished if finished and state.get("status") in ("completed","failed","cancelled") else time.time()
    return {
        "job_id": state.get("job_id",job_id),
        "status": state.get("status","running"),
        "stage": state.get("stage",""),
        "progress": state.get("progress",0),
        "message": state.get("message",""),
        "elapsed_seconds": round(max(0.0,end-started),1),
        "updated_at": state.get("updated_at") or state.get("created_at"),
        "error": state.get("error"),
    }


@app.get("/api/tools/libreoffice/status")
def get_libreoffice_status():
    status = libreoffice_status()
    if status["available"]:
        try:
            from . import page_compare
        except ImportError:
            return {"available": False, "message": "页面对照需要 PyMuPDF，请按 backend/requirements.txt 更新后端依赖"}
    return {**status, "page_compare":True}


def save_report(folder, result, render):
    (folder/"smart_report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    (folder/"smart_report.html").write_text(render(result),encoding="utf-8")


def render_report_document(result):
    if "error" in result:
        from html import escape
        return '<meta charset="utf-8"><p>结构检测未完成：' + escape(result["error"]) + '</p>'
    if str(ROOT) not in sys.path:
        sys.path.insert(0,str(ROOT))
    if str(result.get("tender_file", "")).lower().endswith(".xlsx"):
        from smart_excel_compare import render_html
    else:
        from smart_word_compare import render_html
    return render_html(result)


def compare_documents(tenant_id, job_id, sources, filenames, trial):
    folder = job_dir(tenant_id, job_id)
    check_cancelled(tenant_id, job_id)
    word = sources[0].suffix == ".docx"
    if word:
        from smart_word_compare import analyze_volumes, render_html
    else:
        from smart_excel_compare import analyze_excel_pair, render_html

    assets = (folder/"align_assets", f"/api/smart/asset/{job_id}")
    structure_start, structure_end = 10, (28 if trial else 98)

    def structure_progress(fraction, message):
        check_cancelled(tenant_id, job_id)
        fraction = max(0.0, min(1.0, fraction))
        report_progress(tenant_id, job_id, structure_start + (structure_end-structure_start)*fraction, message, "structure")

    report_progress(tenant_id, job_id, structure_start, "正在解析并比对原始文件…", "structure")
    try:
        if word:
            original = analyze_volumes(sources[0], sources[1:], *assets, filenames[1:], progress=structure_progress)
        else:
            original = analyze_excel_pair(*sources, *assets, progress=structure_progress)
            original["bid_file"] = filenames[1]
        original["tender_file"] = filenames[0]
        check_cancelled(tenant_id, job_id)
    except ValueError as exc:
        if not trial or not word:
            raise
        # 无可识别章节时仍可逐页查看，绝不将结构检测标为通过。
        original = {"status":"unavailable", "error":str(exc), "summary":{"critical":None, "manual_review":None}}

    visual = None
    if trial:
        target = folder/"trial"
        try:
            from . import page_compare
            check_cancelled(tenant_id, job_id)
            paths = []
            total = len(sources)
            for index, (source, name) in enumerate(zip(sources, filenames), 1):
                check_cancelled(tenant_id, job_id)
                report_progress(tenant_id, job_id, 28 + 40*(index-1)/total,
                                f"正在调用 LibreOffice 渲染第 {index}/{total} 份文件：{name}（大文件可能较慢，请保持页面和后端运行）", "render")
                try:
                    paths.append(render_pdf(source, target, cancel_check=lambda: check_cancelled(tenant_id, job_id)))
                except LibreOfficeError as exc:
                    raise ValueError(f"{name} 渲染失败：{exc}") from exc
                check_cancelled(tenant_id, job_id)
                report_progress(tenant_id, job_id, 28 + 40*index/total,
                                f"已完成 LibreOffice 渲染（{index}/{total}）", "render")

            def page_progress(fraction, message):
                check_cancelled(tenant_id, job_id)
                fraction = max(0.0, min(1.0, fraction))
                report_progress(tenant_id, job_id, 68 + 30*fraction, message, "compare")

            if word:
                from . import word_preview
                report = word_preview.build_preview(paths, filenames, f"/api/smart/page/{job_id}", original, page_progress)
                save_report(target, report, word_preview.render_html)
            else:
                report_progress(tenant_id, job_id, 68, "开始页面配对与差异标注…", "compare")
                report = page_compare.compare_pages(paths, filenames, f"/api/smart/page/{job_id}", progress=page_progress)
                save_report(target, report, page_compare.render_html)
            visual = report
            original["trial"] = {"mode":"visual", "summary":report["summary"]}
        except JobCancelled:
            raise
        except Exception as exc:
            if "error" in original:
                raise ValueError(f"结构检测失败：{original['error']}。页面对照失败：{exc}") from exc
            original["trial"] = {"mode":"visual", "error":str(exc) or "页面对照失败"}
    check_cancelled(tenant_id, job_id)
    report_progress(tenant_id, job_id, 98, "正在生成检测报告…", "report")
    if "error" in original:
        from html import escape
        def render_unavailable(result):
            return '<meta charset="utf-8"><p>结构检测未完成：' + escape(result["error"]) + '</p>'
        save_report(folder, original, render_unavailable)
    else:
        save_report(folder, original, render_html)
    return original, visual


def _run_compare_with_limit(tenant_id,job_id,sources,filenames,trial):
    report_progress(tenant_id,job_id,8,"正在等待空闲检测资源…","queued")
    while not DETECT_SEMAPHORE.acquire(timeout=0.5):
        check_cancelled(tenant_id,job_id)
    try:
        check_cancelled(tenant_id,job_id)
        return compare_documents(tenant_id,job_id,sources,filenames,trial)
    finally:
        DETECT_SEMAPHORE.release()


def resolve_job_sources(folder, state):
    tender_name=state.get("tender_file") or ""
    ext=Path(tender_name).suffix.lower()
    if ext==".xlsx":
        bid_names=[state.get("bid_file") or ""]
        paths=[folder/"tender.xlsx",folder/"bid.xlsx"]
    elif ext==".docx":
        bid_names=list(state.get("bid_files") or [])
        if not bid_names and state.get("bid_file"):
            bid_names=[str(state["bid_file"])]
        paths=[folder/"tender.docx"]+[folder/("bid.docx" if i==0 else f"bid_{i+1}.docx") for i in range(len(bid_names))]
    else:
        raise HTTPException(400,"任务文件类型无效，无法重新检测")
    names=[tender_name,*bid_names]
    if not tender_name or any(not name for name in names) or any(not path.is_file() for path in paths):
        raise HTTPException(404,"原始文件不存在，无法重新检测")
    return paths,names


def _file_sha256(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024*1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_meta(pairs):
    meta=[]
    for role,name,digest in pairs:
        clean=Path(str(name or "").replace("\\","/")).name
        meta.append({"role":role,"name":clean,"sha256":digest})
    return meta


def _job_kind(state):
    return "xlsx" if Path(state.get("tender_file") or "").suffix.lower()==".xlsx" else "docx"


def _job_trial(state,folder):
    if "trial" in state:
        return bool(state.get("trial"))
    return (folder/"trial"/"smart_report.json").is_file()


def _job_files_meta(folder,state):
    meta=state.get("files_meta")
    if isinstance(meta,list) and meta:
        return meta
    paths,names=resolve_job_sources(folder,state)
    meta=_source_meta([("tender" if index==0 else "bid",name,_file_sha256(path))
                       for index,(path,name) in enumerate(zip(paths,names))])
    state["files_meta"]=meta
    write_state(folder.parent.name,folder.name,state)
    return meta


def find_reusable_job(tenant_id,kind,trial,meta):
    if not meta:
        return None
    root=JOBS/tenant_id
    if not root.exists():
        return None
    best=None
    for folder in root.iterdir():
        if not folder.is_dir():
            continue
        state_path=folder/"state.json"
        if not state_path.is_file():
            continue
        try:
            state=json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if is_job_active(tenant_id,folder.name,state):
            continue
        if state.get("status")!="completed" or not (folder/"smart_report.json").is_file():
            continue
        if _job_kind(state)!=kind:
            continue
        if _job_trial(state,folder)!=bool(trial):
            continue
        if trial and not (folder/"trial"/"smart_report.json").is_file():
            continue
        try:
            existing=_job_files_meta(folder,state)
        except Exception:
            continue
        if existing!=meta:
            continue
        activity=_job_activity(state,folder)
        if best is None or activity>best[0]:
            best=(activity,folder.name,state,folder)
    return best


def reuse_existing_job(tenant_id,kind,trial,meta):
    with jobs_guard():
        found=find_reusable_job(tenant_id,kind,trial,meta)
        if not found:
            return None
        _activity,job_id,state,folder=found
        result=json.loads((folder/"smart_report.json").read_text(encoding="utf-8"))
        visual=None
        if trial:
            visual=json.loads((folder/"trial"/"smart_report.json").read_text(encoding="utf-8"))
        state["last_used_at"]=time.time()
        state["reuse_count"]=int(state.get("reuse_count") or 0)+1
        write_state(tenant_id,job_id,state)
    return {"job_id":job_id,"result":result,"visual":visual}


def reuse_payload(reuse):
    job_id=reuse["job_id"]
    result=reuse["result"]
    payload={"job_id":job_id,"status":result.get("status") or "review_required","result":result,"reused":True,
             "report_url":f"/api/smart/report/{job_id}","html_url":f"/api/smart/report/{job_id}/html"}
    if reuse["visual"] is not None:
        payload["trial_result"]=reuse["visual"]
    return payload


def run_redetect_job(tenant_id, job_id, source_paths, filenames, trial):
    folder=job_dir(tenant_id,job_id)
    key=job_key(tenant_id,job_id)
    try:
        check_cancelled(tenant_id,job_id)
        paths=[]
        for source in source_paths:
            destination=folder/Path(source).name
            if Path(source).resolve()!=destination.resolve():
                shutil.copy2(source,destination)
            paths.append(destination)
        check_cancelled(tenant_id,job_id)
        initial=read_state(tenant_id,job_id)
        initial["sources_ready"]=True
        write_state(tenant_id,job_id,initial)
        report_progress(tenant_id,job_id,2,"已载入原有文件，正在准备比对…","structure")
        if str(ROOT) not in sys.path:
            sys.path.insert(0,str(ROOT))
        result, visual=_run_compare_with_limit(tenant_id,job_id,paths,filenames,trial)
        check_cancelled(tenant_id,job_id)
        finished=time.time()
        summary=result["summary"]
        initial=read_state(tenant_id,job_id)
        write_completed_state(tenant_id,job_id,{
            "job_id":job_id,"status":"completed","stage":"done","progress":100,
            "message":"智能比对完成","overall_status":result["status"],
            "summary":summary,"critical":summary["critical"],"manual_review":summary["manual_review"],
            "tender_file":filenames[0],"bid_file":"、".join(filenames[1:]),"bid_files":filenames[1:],
            "started_at":initial.get("started_at",finished),"updated_at":finished,
            "created_at":initial.get("created_at",finished),"finished_at":finished,
            "redetect_of":initial.get("redetect_of",""),"trial":bool(trial)})
    except JobCancelled:
        finalize_cancelled_job(tenant_id,job_id)
    except Exception as exc:
        finished=time.time()
        try: initial=read_state(tenant_id,job_id)
        except Exception: initial={}
        write_state(tenant_id,job_id,{
            "job_id":job_id,"status":"failed","stage":"failed","progress":100,
            "message":"智能比对失败","error":str(exc) or "重新检测失败",
            "tender_file":filenames[0],"bid_file":"、".join(filenames[1:]),"bid_files":filenames[1:],
            "started_at":initial.get("started_at",finished),"updated_at":finished,"finished_at":finished,
            "redetect_of":initial.get("redetect_of",""),"trial":bool(trial)})
    finally:
        CANCELLED.discard(key)
        ACTIVE_JOBS.discard(key)


@app.post("/api/smart/jobs/{job_id}/redetect")
async def redetect_smart_job(job_id:str, background_tasks:BackgroundTasks, trial:bool=False, user:dict=Depends(current_user)):
    tenant_id=user["id"]
    validate_job_id(job_id)
    folder=job_dir(tenant_id,job_id)
    with jobs_guard():
        if not folder.is_dir():
            raise HTTPException(404,"任务不存在")
        state_path=folder/"state.json"
        if not state_path.is_file():
            raise HTTPException(404,"任务状态不存在")
        try:
            state=json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            raise HTTPException(404,"任务状态无法读取")
        if is_job_active(tenant_id,job_id,state):
            raise HTTPException(409,"任务正在检测，请等待完成或停止后再重新检测")
        if state.get("status") not in ("completed","cancelled"):
            raise HTTPException(409,"仅已完成或已停止的检测记录可以重新检测")
        paths,names=resolve_job_sources(folder,state)
        if trial:
            status=libreoffice_status()
            if not status.get("available"):
                raise HTTPException(400,status.get("message") or "LibreOffice 不可用")
        root=tenant_jobs_root(tenant_id)
        new_id=uuid.uuid4().hex[:12]
        while (root/new_id).exists():
            new_id=uuid.uuid4().hex[:12]
        new_folder=root/new_id
        new_folder.mkdir(parents=True,exist_ok=False)
        started=time.time()
        write_state(tenant_id,new_id,{
            "job_id":new_id,"status":"running","stage":"queued","progress":1,
            "message":"正在准备重新检测…","files":len(paths),
            "tender_file":names[0],"bid_file":"、".join(names[1:]),"bid_files":names[1:],
            "owner_pid":os.getpid(),
            "started_at":started,"updated_at":started,"created_at":started,
            "redetect_of":job_id,"trial":bool(trial)})
        ACTIVE_JOBS.add(job_key(tenant_id,new_id))
    background_tasks.add_task(run_redetect_job,tenant_id,new_id,paths,names,bool(trial))
    return {"job_id":new_id,"status":"running"}


@app.post("/api/smart/jobs/{job_id}/continue")
async def continue_smart_job(job_id:str, background_tasks:BackgroundTasks, trial:bool|None=None, user:dict=Depends(current_user)):
    tenant_id=user["id"]
    validate_job_id(job_id)
    folder=job_dir(tenant_id,job_id)
    key=job_key(tenant_id,job_id)
    with jobs_guard():
        if not folder.is_dir():
            raise HTTPException(404,"任务不存在")
        state_path=folder/"state.json"
        if not state_path.is_file():
            raise HTTPException(404,"任务状态不存在")
        try:
            state=json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            raise HTTPException(404,"任务状态无法读取")
        if is_job_active(tenant_id,job_id,state):
            raise HTTPException(409,"任务正在检测，请等待完成或停止后再继续")
        if state.get("status")!="cancelled":
            raise HTTPException(409,"仅已停止的检测记录可以继续检测")
        paths,names=resolve_job_sources(folder,state)
        use_trial=bool(state.get("trial")) if trial is None else bool(trial)
        if use_trial:
            status=libreoffice_status()
            if not status.get("available"):
                raise HTTPException(400,status.get("message") or "LibreOffice 不可用")
        started=time.time()
        state.update(status="running",stage="queued",progress=1,message="正在继续检测…",
                     updated_at=started,cancel_requested=False,trial=use_trial,owner_pid=os.getpid())
        state.pop("error",None)
        state.pop("finished_at",None)
        CANCELLED.discard(key)
        ACTIVE_JOBS.add(key)
        write_state(tenant_id,job_id,state)
    background_tasks.add_task(run_redetect_job,tenant_id,job_id,paths,names,use_trial)
    return {"job_id":job_id,"status":"running","trial":use_trial}


@app.get("/api/smart/page/{job_id}/{document}/{number}.png")
def get_page(job_id:str, document:int, number:int, user:dict=Depends(current_user)):
    tenant_id=user["id"]
    validate_job_id(job_id)
    if document < 0 or number < 1:
        raise HTTPException(404,"页面不存在")
    stem = "tender" if document == 0 else "bid" if document == 1 else f"bid_{document}"
    path = job_dir(tenant_id,job_id)/"trial"/f"{stem}.pdf"
    if not path.is_file():
        raise HTTPException(404,"页面不存在")
    from .page_compare import page_png
    try:
        return Response(page_png(path, number), media_type="image/png",
                        headers={"Cache-Control":"private, max-age=600"})
    except (IndexError, OverflowError):
        raise HTTPException(404,"页面不存在")


def prepare_job_upload(tenant_id,job_id,initial_state):
    key=job_key(tenant_id,job_id)
    folder=job_dir(tenant_id,job_id)
    with jobs_guard():
        cancelled_pending=False
        if folder.exists():
            state_path=folder/"state.json"
            if not state_path.is_file():
                raise HTTPException(409,"任务 ID 已存在，请重试")
            try:
                state=json.loads(state_path.read_text(encoding="utf-8"))
            except Exception:
                raise HTTPException(409,"任务 ID 已存在，请重试")
            if state.get("status")!="pending":
                raise HTTPException(409,"任务 ID 已存在，请重试")
            cancelled_pending=bool(state.get("cancel_requested"))
            created_at=state.get("created_at") or initial_state["started_at"]
        else:
            folder.mkdir(parents=True,exist_ok=False)
            created_at=initial_state["started_at"]
        CANCELLED.discard(key)
        ACTIVE_JOBS.add(key)
        if not cancelled_pending:
            state=dict(initial_state)
            state["created_at"]=created_at
            state["owner_pid"]=os.getpid()
            write_state(tenant_id,job_id,state)
        return folder,cancelled_pending


@app.post("/api/smart/word-detect")
async def smart_word_detect(tender_file:UploadFile=File(...), bid_file:List[UploadFile]=File(...), trial:bool=Form(False), job_id:str=Form(""), user:dict=Depends(current_user)):
    tenant_id=user["id"]
    if Path(tender_file.filename or "").suffix.lower() != ".docx":
        raise HTTPException(400,"招标文件必须为 DOCX")
    if not bid_file or any(Path(f.filename or "").suffix.lower() != ".docx" for f in bid_file):
        raise HTTPException(400,"我方投标文件必须为 DOCX")
    names=[Path(f.filename.replace("\\","/")).name for f in bid_file]
    if len(set(names))!=len(names):
        raise HTTPException(400,"投标分册存在同名文件，请重命名后再上传")
    job_id=job_id.strip() or uuid.uuid4().hex[:12]
    validate_job_id(job_id)
    key=job_key(tenant_id,job_id)
    started=time.time()
    probe=job_dir(tenant_id,job_id)
    tender_path=probe/"tender.docx"
    paths=[probe/("bid.docx" if i==0 else f"bid_{i+1}.docx") for i in range(len(names))]
    initial={"job_id":job_id,"status":"running","stage":"uploading","progress":1,
        "message":"正在上传文件…","files":1+len(paths),
        "tender_file":tender_file.filename,"bid_file":"、".join(names),"bid_files":names,
        "trial":bool(trial),
        "started_at":started,"updated_at":started}
    folder,cancelled_pending=prepare_job_upload(tenant_id,job_id,initial)
    if cancelled_pending:
        try:
            await _save_pending_cancelled_job(tenant_id,job_id,tender_file,bid_file,folder,[tender_path,*paths],names,bool(trial))
        finally:
            CANCELLED.discard(key)
            ACTIVE_JOBS.discard(key)
        raise HTTPException(409,"检测已停止")
    try:
        _,tender_digest=await save_upload(tender_file,tender_path)
        bid_digests=[]
        for index,(upload,path) in enumerate(zip(bid_file,paths),1):
            report_progress(tenant_id,job_id,4+6*index/len(paths),f"正在上传投标分册（{index}/{len(paths)}）…","uploading")
            _,bid_digest=await save_upload(upload,path)
            bid_digests.append(bid_digest)
        with jobs_guard():
            state=read_state(tenant_id,job_id)
            state["sources_ready"]=True
            write_state(tenant_id,job_id,state)
        check_cancelled(tenant_id,job_id)
        meta=_source_meta([("tender",tender_file.filename,tender_digest),*[("bid",name,digest) for name,digest in zip(names,bid_digests)]])
        reuse=reuse_existing_job(tenant_id,"docx",bool(trial),meta)
        if reuse:
            shutil.rmtree(folder,ignore_errors=True)
            return reuse_payload(reuse)
        sys.path.insert(0,str(ROOT))
        result, visual = await run_in_threadpool(_run_compare_with_limit, tenant_id, job_id, [tender_path, *paths], [tender_file.filename, *names], trial)
        check_cancelled(tenant_id,job_id)
        finished=time.time()
        write_completed_state(tenant_id,job_id,{"job_id":job_id,"status":"completed","stage":"done","progress":100,
            "message":"智能比对完成","overall_status":result["status"],
            "summary":result["summary"],"critical":result["summary"]["critical"],
            "manual_review":result["summary"]["manual_review"],
            "tender_file":tender_file.filename,
            "bid_file":"、".join(names),"bid_files":names,
            "files_meta":meta,"trial":bool(trial),
            "started_at":started,"updated_at":finished,"created_at":started,"finished_at":finished})
        return {"job_id":job_id,"status":result["status"],"result":result, **({"trial_result": visual} if visual else {}),
                "report_url":f"/api/smart/report/{job_id}",
                "html_url":f"/api/smart/report/{job_id}/html"}
    except JobCancelled:
        finalize_cancelled_job(tenant_id,job_id)
        raise HTTPException(409,"检测已停止")
    except HTTPException:
        shutil.rmtree(folder,ignore_errors=True)
        raise
    except ValueError as e:
        finished=time.time()
        write_state(tenant_id,job_id,{"job_id":job_id,"status":"failed","stage":"failed","progress":100,
            "message":"智能比对失败","error":str(e),"started_at":started,
            "updated_at":finished,"finished_at":finished})
        raise HTTPException(400,str(e))
    except Exception as e:
        finished=time.time()
        write_state(tenant_id,job_id,{"job_id":job_id,"status":"failed","stage":"failed","progress":100,
            "message":"智能比对失败","error":str(e),"started_at":started,
            "updated_at":finished,"finished_at":finished})
        raise HTTPException(500,f"智能比对失败：{e}")
    finally:
        CANCELLED.discard(key)
        ACTIVE_JOBS.discard(key)


@app.post("/api/smart/excel-detect")
async def smart_excel_detect(tender_file:UploadFile=File(...), bid_file:UploadFile=File(...), trial:bool=Form(False), job_id:str=Form(""), user:dict=Depends(current_user)):
    tenant_id=user["id"]
    if Path(tender_file.filename or "").suffix.lower() != ".xlsx":
        raise HTTPException(400,"招标模板必须为 XLSX")
    if Path(bid_file.filename or "").suffix.lower() != ".xlsx":
        raise HTTPException(400,"我方投标文件必须为 XLSX")
    job_id=job_id.strip() or uuid.uuid4().hex[:12]
    validate_job_id(job_id)
    key=job_key(tenant_id,job_id)
    started=time.time()
    probe=job_dir(tenant_id,job_id)
    tender_path=probe/"tender.xlsx"
    bid_path=probe/"bid.xlsx"
    initial={"job_id":job_id,"status":"running","stage":"uploading","progress":1,
        "message":"正在上传文件…","files":2,
        "tender_file":tender_file.filename,"bid_file":bid_file.filename,
        "trial":bool(trial),
        "started_at":started,"updated_at":started}
    folder,cancelled_pending=prepare_job_upload(tenant_id,job_id,initial)
    if cancelled_pending:
        try:
            await _save_pending_cancelled_job(tenant_id,job_id,tender_file,[bid_file],folder,[tender_path,bid_path],[bid_file.filename],bool(trial))
        finally:
            CANCELLED.discard(key)
            ACTIVE_JOBS.discard(key)
        raise HTTPException(409,"检测已停止")
    try:
        _,tender_digest=await save_upload(tender_file,tender_path)
        report_progress(tenant_id,job_id,5,"正在上传投标工作簿…","uploading")
        _,bid_digest=await save_upload(bid_file,bid_path)
        with jobs_guard():
            state=read_state(tenant_id,job_id)
            state["sources_ready"]=True
            write_state(tenant_id,job_id,state)
        check_cancelled(tenant_id,job_id)
        meta=_source_meta([("tender",tender_file.filename,tender_digest),("bid",bid_file.filename,bid_digest)])
        reuse=reuse_existing_job(tenant_id,"xlsx",bool(trial),meta)
        if reuse:
            shutil.rmtree(folder,ignore_errors=True)
            return reuse_payload(reuse)
        sys.path.insert(0,str(ROOT))
        result, visual = await run_in_threadpool(_run_compare_with_limit, tenant_id, job_id, [tender_path, bid_path], [tender_file.filename, bid_file.filename], trial)
        check_cancelled(tenant_id,job_id)
        finished=time.time()
        write_completed_state(tenant_id,job_id,{"job_id":job_id,"status":"completed","stage":"done","progress":100,
            "message":"智能比对完成","overall_status":result["status"],
            "summary":result["summary"],"critical":result["summary"]["critical"],
            "manual_review":result["summary"]["manual_review"],
            "tender_file":tender_file.filename,
            "bid_file":bid_file.filename,"files_meta":meta,"trial":bool(trial),
            "started_at":started,"updated_at":finished,
            "created_at":started,"finished_at":finished})
        return {"job_id":job_id,"status":result["status"],"result":result, **({"trial_result": visual} if visual else {}),
                "report_url":f"/api/smart/report/{job_id}",
                "html_url":f"/api/smart/report/{job_id}/html"}
    except JobCancelled:
        finalize_cancelled_job(tenant_id,job_id)
        raise HTTPException(409,"检测已停止")
    except HTTPException:
        shutil.rmtree(folder,ignore_errors=True)
        raise
    except ValueError as e:
        finished=time.time()
        write_state(tenant_id,job_id,{"job_id":job_id,"status":"failed","stage":"failed","progress":100,
            "message":"智能比对失败","error":str(e),"started_at":started,
            "updated_at":finished,"finished_at":finished})
        raise HTTPException(400,str(e))
    except Exception as e:
        finished=time.time()
        write_state(tenant_id,job_id,{"job_id":job_id,"status":"failed","stage":"failed","progress":100,
            "message":"智能比对失败","error":str(e),"started_at":started,
            "updated_at":finished,"finished_at":finished})
        raise HTTPException(500,f"智能比对失败：{e}")
    finally:
        CANCELLED.discard(key)
        ACTIVE_JOBS.discard(key)


@app.get("/api/smart/asset/{job_id}/{which}/{filename}")
def get_smart_asset(job_id:str,which:str,filename:str,user:dict=Depends(current_user)):
    return asset_response(job_id, which, filename, job_dir(user["id"],job_id))


@app.get("/api/smart/trial/asset/{job_id}/{which}/{filename}")
def get_trial_asset(job_id:str,which:str,filename:str,user:dict=Depends(current_user)):
    return asset_response(job_id, which, filename, job_dir(user["id"],job_id)/"trial")


def asset_response(job_id, which, filename, folder):
    validate_job_id(job_id)
    if which not in ("tender","bid") or not re.fullmatch(r"[A-Za-z0-9_.-]+",filename):
        raise HTTPException(400,"资源参数无效")
    base=(folder/"align_assets"/which).resolve()
    p=(base/filename).resolve()
    if base not in p.parents or not p.is_file():
        raise HTTPException(404,"图片资源不存在")
    media=mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    return FileResponse(p,media_type=media)


@app.get("/api/smart/report/{job_id}")
def get_smart_report(job_id:str, trial:bool=False, user:dict=Depends(current_user)):
    validate_job_id(job_id)
    p=job_dir(user["id"],job_id)/("trial" if trial else ".")/"smart_report.json"
    if not p.exists(): raise HTTPException(404,"智能比对报告不存在")
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/api/smart/report/{job_id}/html")
def get_smart_report_html(job_id:str, trial:bool=False, user:dict=Depends(current_user)):
    validate_job_id(job_id)
    base=job_dir(user["id"],job_id)/("trial" if trial else ".")
    report_path=base/"smart_report.json"
    html_path=base/"smart_report.html"
    if not report_path.exists() or not html_path.exists(): raise HTTPException(404,"智能比对报告不存在")
    result=json.loads(report_path.read_text(encoding="utf-8"))
    if trial:
        if result.get("mode")=="word_preview":
            from .word_preview import render_html
        else:
            from .page_compare import render_html
        body=render_html(result)
    else:
        body=render_report_document(result)
    return Response(content=body,media_type="text/html",headers={
        "Content-Security-Policy":"default-src 'none'; img-src 'self'; style-src 'unsafe-inline'",
        "Cache-Control":"no-store"})
