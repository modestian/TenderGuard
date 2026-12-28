from pathlib import Path
import sys, importlib, unittest, tempfile, shutil, time
from docx import Document
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"));sys.path.insert(0,str(ROOT))
class WordFlow(unittest.TestCase):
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
  self.assertEqual(a.status_code,200,a.text);self.template=a.json()
  payload={"confirmed":True,"source_sha256":self.template["analysis"]["sha256"],
   "boundary":{"start_regex":"^授权委托书$","end_regex":"^七、其他资料$"},
   "editable_paragraphs":[{"source_relative_index":1,"slots":[{"text":"（姓名）","candidate_regex":".{1,30}?"}]}],
   "tables":[],"protected_parts":{"header":True,"footer":True,"images":True}}
  c=self.client.post(f"/api/templates/{self.template['template_id']}/compile-word",json=payload)
  self.assertEqual(c.status_code,200,c.text)
 def tearDown(self):self.tmp.cleanup()
 def run_candidate(self,path):
  d=self.template["template_id"]
  r=self.client.post(f"/api/templates/{d}/detect-word",files={"candidate":("candidate.docx",path.read_bytes(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
  self.assertEqual(r.status_code,200,r.text);jid=r.json()["job_id"]
  for _ in range(80):
   st=self.client.get(f"/api/jobs/{jid}").json()
   if st["status"] in ("completed","failed"):break
   time.sleep(.1)
  self.assertEqual(st["status"],"completed",st)
  return self.client.get(f"/api/jobs/{jid}/report").json()
 def test_identical_word_candidate(self):
  r=self.run_candidate(self.source)
  self.assertEqual(r["status"],"no_configured_rule_violation",r["findings"])
 def test_authorized_placeholder_replacement(self):
  d=Document(self.source)
  for p in d.paragraphs:
   if "（姓名）" in p.text:
    p.text=p.text.replace("（姓名）","张三")
  out=self.dir/"allowed.docx";d.save(out)
  r=self.run_candidate(out)
  self.assertFalse(any(x["rule_id"]=="PROTECTED_CONTENT_CHANGED" for x in r["findings"]),r["findings"])
 def test_fixed_label_tampering(self):
  d=Document(self.source)
  for p in d.paragraphs:
   if "本人（姓名）" in p.text:
    p.text=p.text.replace("本人（姓名）","代理人（姓名）")
  out=self.dir/"tamper.docx";d.save(out)
  r=self.run_candidate(out)
  self.assertEqual(r["status"],"critical",r["findings"])
  self.assertTrue(any(x["rule_id"]=="PROTECTED_CONTENT_CHANGED" for x in r["findings"]))
if __name__=="__main__":unittest.main(verbosity=2)
