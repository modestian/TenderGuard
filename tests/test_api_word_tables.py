from pathlib import Path
import sys, importlib, unittest, tempfile, time
from docx import Document
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"));sys.path.insert(0,str(ROOT))
class WordTableAuthorization(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  sys.modules.pop("app.main",None);sys.modules.pop("app",None)
  cls.mod=importlib.import_module("app.main")
  from fastapi.testclient import TestClient
  cls.client=TestClient(cls.mod.app)
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.dir=Path(self.tmp.name)
  self.source=ROOT/"材料/word/tests/base_table.docx"
  a=self.client.post("/api/templates/analyze",files={"file":("source.docx",self.source.read_bytes(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
  self.assertEqual(a.status_code,200,a.text);self.t=a.json()
  payload={"confirmed":True,"source_sha256":self.t["analysis"]["sha256"],
   "boundary":{"start_regex":"^授权委托书$","end_regex":"^七、其他资料$"},
   "editable_paragraphs":[{"source_relative_index":1,"slots":[{"text":"（姓名）","candidate_regex":".{1,30}?"}]}],
   "tables":[{"anchor_regex":"条款编号\\s*\\\\|\\s*招标要求\\s*\\\\|\\s*投标应答","business_key_column":0,"protected_columns":[0,1],"editable_columns":[2]}],
   "protected_parts":{"header":True,"footer":True,"images":True}}
  c=self.client.post(f"/api/templates/{self.t['template_id']}/compile-word",json=payload)
  self.assertEqual(c.status_code,200,c.text)
 def tearDown(self):self.tmp.cleanup()
 def run_candidate(self,path):
  r=self.client.post(f"/api/templates/{self.t['template_id']}/detect-word",files={"candidate":("candidate.docx",path.read_bytes(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
  self.assertEqual(r.status_code,200,r.text);jid=r.json()["job_id"]
  for _ in range(80):
   st=self.client.get(f"/api/jobs/{jid}").json()
   if st["status"] in ("completed","failed"):break
   time.sleep(.1)
  self.assertEqual(st["status"],"completed",st)
  return self.client.get(f"/api/jobs/{jid}/report").json()
 def mutated(self,cell_index,value,name):
  d=Document(self.source);d.tables[0].cell(1,cell_index).text=value
  p=self.dir/name;d.save(p);return p
 def test_protected_requirement_column_change_is_critical(self):
  r=self.run_candidate(self.mutated(1,"投标人可不提供合同证明材料。","protected.docx"))
  self.assertEqual(r["status"],"critical",r["findings"])
  self.assertTrue(any("TABLE" in x["rule_id"] and x["severity"]=="critical" for x in r["findings"]),r["findings"])
 def test_editable_response_column_change_is_allowed(self):
  r=self.run_candidate(self.mutated(2,"我方提供完整合同证明材料。","response.docx"))
  self.assertFalse(any(x.get("location",{}).get("column")==3 and x["severity"]=="critical" for x in r["findings"]),r["findings"])
 def test_invalid_overlapping_columns_rejected(self):
  # Direct API rejects a column configured as both protected and editable.
  payload={"confirmed":True,"source_sha256":self.t["analysis"]["sha256"],
   "boundary":{"start_regex":"^授权委托书$","end_regex":"^七、其他资料$"},
   "editable_paragraphs":[],"tables":[{"anchor_regex":"条款编号\\s*\\\\|\\s*招标要求\\s*\\\\|\\s*投标应答","business_key_column":0,"protected_columns":[0,1],"editable_columns":[1,2]}]}
  r=self.client.post(f"/api/templates/{self.t['template_id']}/compile-word",json=payload)
  self.assertEqual(r.status_code,400)
if __name__=="__main__":unittest.main(verbosity=2)
