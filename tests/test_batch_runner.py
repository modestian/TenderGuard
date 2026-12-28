from pathlib import Path
import json, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from batch_runner import validate_package

manifest=ROOT/"package_manifest.json"
fixtures=ROOT/"tests"/"fixtures"
# Valid batch manifest and hash verification.
m,docs,workers,base=validate_package(manifest)
assert len(docs)==3 and workers==3
print("PASS validates a three-document package")
# Reject duplicate document IDs and path traversal.
for name in ("duplicate_document_id.json","path_escape.json"):
    try:
        validate_package(fixtures/name)
    except (ValueError,FileNotFoundError):
        print("PASS rejects invalid package:",name)
    else:
        raise AssertionError("invalid package unexpectedly accepted: "+name)
# Run batch with parallel workers.
with tempfile.TemporaryDirectory() as td:
    out=Path(td)/"regression_batch_report.json"
    html=Path(td)/"regression_batch_report.html"
    cp=subprocess.run([sys.executable,str(ROOT/"batch_runner.py"),"--manifest",str(manifest),
                       "--json",str(out),"--html",str(html)],capture_output=True,text=True)
    assert cp.returncode==0,(cp.stdout,cp.stderr)
    r=json.loads(out.read_text(encoding="utf-8"))
    assert r["summary"]["documents"]==3
    by={d["document_id"]:d for d in r["documents"]}
    assert by["word-baseline"]["status"]=="no_configured_rule_violation"
    assert by["quotation-filled"]["status"]=="critical"
    tamper_rules={x["rule_id"] for x in by["quotation-tamper-test"]["findings"]}
    assert "CELL_STYLE_CHANGED" in tamper_rules
    assert "FORMULA_CACHED_RESULT_MISMATCH" in tamper_rules
    assert r["overall_status"]=="critical"
    assert html.is_file() and "<html" in html.read_text(encoding="utf-8")
print("PASS batch detects independent file-level risks")
print("PASS HTML report generated")
print("ALL BATCH TESTS PASSED")
