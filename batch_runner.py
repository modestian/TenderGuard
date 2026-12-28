from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse, hashlib, json, subprocess, sys, html, uuid

ROOT=Path(__file__).resolve().parent
RANK={"critical":3,"review_required":2,"warning":1,"no_configured_rule_violation":0}

def sha(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def safe_path(base, value):
    p=(base/value).resolve()
    try: p.relative_to(base.resolve())
    except ValueError: raise ValueError(f"文件路径超出工程目录：{value}")
    if not p.is_file(): raise FileNotFoundError(str(p))
    return p

def validate_package(manifest_path):
    manifest_path=Path(manifest_path).resolve()
    base=manifest_path.parent
    m=json.loads(manifest_path.read_text(encoding="utf-8"))
    if m.get("schema_version")!="1.2": raise ValueError("package_manifest schema_version 必须为1.2")
    policy=m.get("policy",{})
    required={
      "default_action":"protect",
      "editable_scope":"explicit_allowlist_only",
      "editable_value_does_not_authorize_style_change":True,
      "unclassified_change":"critical",
      "human_review_never_auto_pass":True,
      "source_hash_required":True
    }
    for k,v in required.items():
        if policy.get(k)!=v: raise ValueError(f"安全策略不符合要求：{k} 必须为 {v}")
    docs=m.get("documents",[])
    if not docs: raise ValueError("documents 不能为空")
    ids=set(); validated=[]
    for d in docs:
        did=d.get("document_id")
        if not did or did in ids: raise ValueError(f"document_id 缺失或重复：{did}")
        ids.add(did)
        fmt=d.get("format")
        if fmt not in ("docx","xlsx"): raise ValueError(f"{did}: 不支持格式 {fmt}")
        source=safe_path(base,d["source"])
        candidate=safe_path(base,d["candidate"])
        native=safe_path(base,d["native_manifest"])
        if source==candidate: raise ValueError(f"{did}: 原始文件与候选文件不能是同一路径")
        nm=json.loads(native.read_text(encoding="utf-8"))
        if sha(source)!=nm.get("source_sha256"):
            raise ValueError(f"{did}: 原始模板 SHA-256 不匹配")
        if fmt=="docx":
            if not all(k in nm for k in ("boundary","editable_paragraphs","source_sha256")):
                raise ValueError(f"{did}: Word Manifest 缺少必要字段")
        else:
            if not all(k in nm for k in ("editable_cells","protected_formulas","source_sha256")):
                raise ValueError(f"{did}: Excel Manifest 缺少必要字段")
        validated.append({
          "document_id":did,"engine":fmt,"source":str(source),
          "candidate":str(candidate),"manifest":str(native),
          "role":d.get("role","")
        })
    workers=m.get("execution",{}).get("max_workers",1)
    workers=max(1,min(int(workers),8,len(validated)))
    return m,validated,workers,base

def run_one(doc, base, index):
    job={"schema_version":"1.0","job_id":doc["document_id"],"documents":[{
      "document_id":doc["document_id"],"engine":doc["engine"],
      "source":doc["source"],"candidate":doc["candidate"],"manifest":doc["manifest"]
    }]}
    job_path=base/f".batch_job_{index}.json"
    report_path=base/f".batch_result_{index}.json"
    job_path.write_text(json.dumps(job,ensure_ascii=False),encoding="utf-8")
    cmd=[sys.executable,str(ROOT/"unified_engine.py"),"--job",str(job_path),"--output",str(report_path)]
    cp=subprocess.run(cmd,capture_output=True,text=True)
    try:
        if cp.returncode!=0: raise RuntimeError(cp.stderr[-2000:] or cp.stdout[-2000:])
        data=json.loads(report_path.read_text(encoding="utf-8"))
        result=data["documents"][0]
        result["role"]=doc["role"]
        return result
    finally:
        job_path.unlink(missing_ok=True)
        report_path.unlink(missing_ok=True)

def build_html(report, output):
    rows=[]
    for d in report["documents"]:
        rows.append(f"<tr><td>{html.escape(d['document_id'])}</td><td>{html.escape(d.get('role',''))}</td><td>{html.escape(d['engine'])}</td><td class='{d['status']}'>{html.escape(d['status'])}</td><td>{d['counts']['critical']}</td><td>{d['counts']['manual_review']}</td></tr>")
    details=[]
    for d in report["documents"]:
        items=[]
        for f in d.get("findings",[]):
            loc=f.get("location")
            items.append("<li><b>"+html.escape(str(f.get("severity")))+"</b> · "+html.escape(str(f.get("rule_id")))+" · "+html.escape(str(loc))+"<br>"+html.escape(str(f.get("message") or ""))+"</li>")
        details.append("<section><h2>"+html.escape(d["document_id"])+"</h2><p>"+html.escape(d["candidate_file"])+" — "+html.escape(d["status"])+"</p><ul>"+"".join(items)+"</ul></section>")
    page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>投标文件完整性检测报告</title>
<style>body{font:15px system-ui,'Microsoft YaHei',sans-serif;max-width:1100px;margin:36px auto;padding:0 20px;color:#20242a}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:9px;text-align:left}.critical{color:#b42318;font-weight:700}.review_required{color:#9a6700;font-weight:700}section{border-top:1px solid #ddd;padding:12px 0}li{margin:9px 0;overflow-wrap:anywhere}.meta{color:#666}</style>
<h1>投标文件完整性检测报告</h1><p class="meta">任务："""+html.escape(report["package_id"])+""" · 生成时间："""+html.escape(report["generated_at"])+"""</p>
<h2>总体结论：<span class='"""+report["overall_status"]+"""'>"""+html.escape(report["overall_status"])+"""</span></h2>
<p>文件数："""+str(report["summary"]["documents"])+"""；严重风险："""+str(report["summary"]["critical"])+"""；人工复核："""+str(report["summary"]["manual_review"])+"""</p>
<table><thead><tr><th>文件ID</th><th>文件角色</th><th>格式</th><th>状态</th><th>严重风险</th><th>人工复核</th></tr></thead><tbody>"""+ "".join(rows)+"""</tbody></table>
<h2>详细问题</h2>"""+ "".join(details)+"""
<p class="meta">说明：未发现已配置规则违规不代表文件整体合规；严重风险和人工复核均不得自动放行。</p></html>"""
    Path(output).write_text(page,encoding="utf-8")

def run_batch(manifest_path, json_output, html_output):
    m,docs,workers,base=validate_package(manifest_path)
    results=[None]*len(docs)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(run_one,d,base,i):i for i,d in enumerate(docs)}
        for fut in as_completed(futures):
            i=futures[fut]
            try: results[i]=fut.result()
            except Exception as e:
                d=docs[i]
                results[i]={"document_id":d["document_id"],"role":d["role"],
                  "engine":d["engine"],"source_file":Path(d["source"]).name,
                  "candidate_file":Path(d["candidate"]).name,"status":"critical",
                  "counts":{"critical":1,"manual_review":0,"warning":0},
                  "findings":[{"rule_id":"ENGINE_EXECUTION_FAILED","severity":"critical",
                    "engine":d["engine"],"message":str(e)}]}
    overall=max((d["status"] for d in results),key=lambda x:RANK.get(x,3))
    report={"report_schema_version":"1.1","package_id":m["package_id"],
      "overall_status":overall,
      "generated_at":__import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
      "summary":{"documents":len(results),
        "critical":sum(d["counts"]["critical"] for d in results),
        "manual_review":sum(d["counts"]["manual_review"] for d in results),
        "warning":sum(d["counts"]["warning"] for d in results)},
      "documents":results,
      "decision_policy":{"critical":"禁止自动放行","review_required":"必须人工复核",
        "no_configured_rule_violation":"仅表示已配置规则覆盖范围内未发现违规"}}
    Path(json_output).write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    if html_output: build_html(report,html_output)
    return report

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--manifest",required=True);ap.add_argument("--json",required=True)
    ap.add_argument("--html",required=True)
    a=ap.parse_args()
    r=run_batch(a.manifest,a.json,a.html)
    print(json.dumps({"package_id":r["package_id"],"overall_status":r["overall_status"],
      "summary":r["summary"],"json":a.json,"html":a.html},ensure_ascii=False,indent=2))
