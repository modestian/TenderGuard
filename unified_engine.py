from pathlib import Path
import argparse, importlib.util, json, hashlib, sys
from datetime import datetime, timezone

SEVERITY_RANK={"critical":3,"manual_review":2,"review":2,"review_required":2,"warning":1,"info":0}

def load_module(path,name):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
    return module

def file_hash(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def normalize_findings(engine, findings):
    normalized=[]
    for f in findings or []:
        x=dict(f)
        sev=x.get("severity","review")
        x["severity_original"]=sev
        x["severity"]= "manual_review" if sev in ("review","review_required","manual_review") else sev
        x["engine"]=engine
        normalized.append(x)
    return normalized

def run_job(job_path, output_path):
    job_path=Path(job_path).resolve()
    base=job_path.parent
    job=json.loads(job_path.read_text(encoding="utf-8"))
    if job.get("schema_version")!="1.0":
        raise ValueError("不支持的统一任务 schema_version")
    documents=[]
    for item in job.get("documents",[]):
        engine=item["engine"]
        if engine not in ("docx","xlsx"):
            raise ValueError(f"不支持的引擎: {engine}")
        source=(base/item["source"]).resolve()
        candidate=(base/item["candidate"]).resolve()
        manifest=(base/item["manifest"]).resolve()
        for p in (source,candidate,manifest):
            if not p.is_file(): raise FileNotFoundError(str(p))
        if engine=="docx":
            mod=load_module(Path(__file__).resolve().parent/"材料/word/manifest_docx_engine.py","unified_word_engine")
            result=mod.evaluate(source,candidate,manifest)
            findings=normalize_findings("docx",result.get("findings",[]))
            # v17's older status field uses no_configured_rule_violation for clean results.
        else:
            mod=load_module(Path(__file__).resolve().parent/"材料/excel/engine.py","unified_excel_engine")
            result=mod.evaluate(source,candidate,manifest)
            findings=normalize_findings("xlsx",result.get("findings",[]))
        rank=max([SEVERITY_RANK.get(x["severity"],1) for x in findings] or [0])
        status={3:"critical",2:"review_required",1:"warning",0:"no_configured_rule_violation"}[rank]
        documents.append({
            "document_id":item.get("document_id",candidate.stem),
            "engine":engine,
            "source_file":source.name,
            "candidate_file":candidate.name,
            "source_sha256":file_hash(source),
            "candidate_sha256":file_hash(candidate),
            "status":status,
            "counts":{
                "critical":sum(x["severity"]=="critical" for x in findings),
                "manual_review":sum(x["severity"]=="manual_review" for x in findings),
                "warning":sum(x["severity"]=="warning" for x in findings)
            },
            "findings":findings,
            "engine_result":result
        })
    if not documents: raise ValueError("任务中 documents 不能为空")
    rank=max(SEVERITY_RANK.get(d["status"],0) for d in documents)
    overall={3:"critical",2:"review_required",1:"warning",0:"no_configured_rule_violation"}[rank]
    report={
      "report_schema_version":"1.0",
      "job_id":job.get("job_id","unnamed-job"),
      "generated_at":datetime.now(timezone.utc).isoformat(),
      "overall_status":overall,
      "summary":{
        "documents":len(documents),
        "critical":sum(d["counts"]["critical"] for d in documents),
        "manual_review":sum(d["counts"]["manual_review"] for d in documents),
        "warning":sum(d["counts"]["warning"] for d in documents)
      },
      "documents":documents,
      "decision_policy":{
        "critical":"禁止自动放行，必须修复或由有权限人员作出有记录的处置。",
        "review_required":"不得自动判定安全，必须人工复核。",
        "no_configured_rule_violation":"仅表示已配置规则覆盖范围内未发现违规，不代表投标合规或保证不废标。"
      }
    }
    Path(output_path).write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser(description="Word/Excel 统一完整性检测入口")
    p.add_argument("--job",required=True);p.add_argument("--output",required=True)
    a=p.parse_args()
    r=run_job(a.job,a.output)
    print(json.dumps({"job_id":r["job_id"],"overall_status":r["overall_status"],
                      "summary":r["summary"],"output":str(Path(a.output).resolve())},
                     ensure_ascii=False,indent=2))
