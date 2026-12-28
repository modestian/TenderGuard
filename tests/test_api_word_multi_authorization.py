from pathlib import Path
import sys, importlib, unittest, tempfile, time, copy
from docx import Document
from docx.oxml.ns import qn
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"));sys.path.insert(0,str(ROOT))
class MultiAuthorization(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  sys.modules.pop("app.main",None);sys.modules.pop("app",None)
  cls.mod=importlib.import_module("app.main")
  from fastapi.testclient import TestClient
  cls.client=TestClient(cls.mod.app)
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.dir=Path(self.tmp.name)
  self.source=self.dir/"source.docx"
  doc=Document(ROOT/"材料/word/tests/base_table.docx")
  # Clone the source table to create a second independently anchored table.
  cloned=copy.deepcopy(doc.tables[0]._tbl)
  cells=cloned.xpath('.//w:tr[1]/w:tc')
  new_headers=["附件编号","附件要求","提交材料"]
  for tc,new in zip(cells,new_headers):
   texts=tc.xpath('.//w:t')
   if texts:texts[0].text=new
  body=doc._element.body
  body.insert(body.index(doc.tables[0]._tbl)+1,cloned)
  doc.save(self.source)
  a=self.client.post("/api/templates/analyze",files={"file":("source.docx",self.source.read_bytes(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
  self.assertEqual(a.status_code,200,a.text);self.t=a.json()
 def tearDown(self):self.tmp.cleanup()
 def compile(self,slots=None,tables=None):
  payload={"confirmed":True,"source_sha256":self.t["analysis"]["sha256"],
   "boundary":{"start_regex":"^授权委托书$","end_regex":"^七、其他资料$"},
   "editable_paragraphs":[{"source_relative_index":1,"slots":slots or [
    {"text":"（姓名）","candidate_regex":".{1,30}?"},
    {"text":"（投标人名称）","candidate_regex":".{1,100}?"},
    {"text":"（代理人姓名）","candidate_regex":".{1,30}?"}]}],
   "tables":tables or [
    {"anchor_regex":"条款编号\\s*\\|\\s*招标要求\\s*\\|\\s*投标应答","business_key_column":0,"protected_columns":[0,1],"editable_columns":[2]},
    {"anchor_regex":"附件编号\\s*\\|\\s*附件要求\\s*\\|\\s*提交材料","business_key_column":0,"protected_columns":[0,1],"editable_columns":[2]}]}
  return self.client.post(f"/api/templates/{self.t['template_id']}/compile-word",json=payload)
 def detect(self,path):
  r=self.client.post(f"/api/templates/{self.t['template_id']}/detect-word",files={"candidate":("candidate.docx",path.read_bytes(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
  self.assertEqual(r.status_code,200,r.text);jid=r.json()["job_id"]
  for _ in range(80):
   st=self.client.get(f"/api/jobs/{jid}").json()
   if st["status"] in ("completed","failed"):break
   time.sleep(.1)
  self.assertEqual(st["status"],"completed",st)
  return self.client.get(f"/api/jobs/{jid}/report").json()
 def test_multiple_placeholders_in_one_paragraph(self):
  self.assertEqual(self.compile().status_code,200)
  d=Document(self.source)
  for para in d.paragraphs:
   para.text=para.text.replace("（姓名）","张三").replace("（投标人名称）","甲方科技有限公司").replace("（代理人姓名）","李四")
  candidate=self.dir/"candidate.docx";d.save(candidate)
  report=self.detect(candidate)
  self.assertFalse(any(x["rule_id"]=="PROTECTED_CONTENT_CHANGED" for x in report["findings"]),report["findings"])
 def test_multiple_tables_compile_and_detect(self):
  self.assertEqual(self.compile().status_code,200)
  report=self.detect(self.source)
  self.assertFalse([x for x in report["findings"] if x["severity"]=="critical"],report["findings"])
 def test_duplicate_table_rule_rejected(self):
  rules=[{"anchor_regex":"条款编号\\s*\\|\\s*招标要求\\s*\\|\\s*投标应答","business_key_column":0,"protected_columns":[0,1],"editable_columns":[2]}]*2
  r=self.compile(tables=rules)
  self.assertEqual(r.status_code,400,r.text)
if __name__=="__main__":unittest.main(verbosity=2)
