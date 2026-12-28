from pathlib import Path
import sys, importlib, unittest, shutil, time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"));sys.path.insert(0,str(ROOT))
class ExcelEndToEndApiTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  sys.modules.pop("app.main",None);sys.modules.pop("app",None)
  cls.mod=importlib.import_module("app.main")
  from fastapi.testclient import TestClient
  cls.client=TestClient(cls.mod.app)
 def test_full_excel_flow_to_report(self):
  source=ROOT/"材料/excel/original_template.xlsx"
  a=self.client.post("/api/templates/analyze",files={"file":("source.xlsx",source.read_bytes(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
  self.assertEqual(a.status_code,200,a.text)
  d=a.json(); sheets=[]
  for sh in d["analysis"]["sheets"]:
   cells={}
   for c in sh["cells"]:
    if not c["is_formula"]:
     cells[c["coordinate"]]={"type":"text","required":False,"max_length":500};break
   sheets.append({"name":sh["name"],"cells":cells})
  c=self.client.post(f"/api/templates/{d['template_id']}/compile",json={"confirmed":True,"source_sha256":d["analysis"]["sha256"],"sheets":sheets})
  self.assertEqual(c.status_code,200,c.text)
  det=self.client.post(f"/api/templates/{d['template_id']}/detect",files={"candidate":("candidate.xlsx",source.read_bytes(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
  self.assertEqual(det.status_code,200,det.text)
  job=det.json()["job_id"]
  state={}
  for _ in range(80):
   state=self.client.get(f"/api/jobs/{job}").json()
   if state["status"] in ("completed","failed"):break
   time.sleep(.15)
  self.assertEqual(state["status"],"completed",state)
  report=self.client.get(f"/api/jobs/{job}/report")
  self.assertEqual(report.status_code,200,report.text)
  self.assertEqual(report.json()["summary"]["documents"],len(sheets))
 def test_detect_requires_compilation(self):
  source=ROOT/"材料/excel/original_template.xlsx"
  a=self.client.post("/api/templates/analyze",files={"file":("source.xlsx",source.read_bytes(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
  tid=a.json()["template_id"]
  r=self.client.post(f"/api/templates/{tid}/detect",files={"candidate":("candidate.xlsx",source.read_bytes(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
  self.assertEqual(r.status_code,409)
if __name__=="__main__":unittest.main()
