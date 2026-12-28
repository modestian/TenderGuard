from pathlib import Path
import sys, importlib, json, shutil, unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"));sys.path.insert(0,str(ROOT))
class ExcelCompileApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.modules.pop("app.main",None)
        cls.mod=importlib.import_module("app.main")
        from fastapi.testclient import TestClient
        cls.client=TestClient(cls.mod.app)
    def test_health(self):
        r=self.client.get("/api/health")
        self.assertEqual(r.status_code,200)
    def test_excel_analyze_and_compile_via_api(self):
        src=ROOT/"材料/excel/original_template.xlsx"
        r=self.client.post("/api/templates/analyze",files={"file":("source.xlsx",src.read_bytes(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        self.assertEqual(r.status_code,200,r.text)
        data=r.json();analysis=data["analysis"];sheets=[]
        for sh in analysis["sheets"]:
            cells={}
            for c in sh["cells"]:
                if not c["is_formula"]:
                    cells[c["coordinate"]]={"type":"text","required":True,"max_length":100}
                    break
            sheets.append({"name":sh["name"],"cells":cells})
        compiled=self.client.post(f"/api/templates/{data['template_id']}/compile",
            json={"confirmed":True,"source_sha256":analysis["sha256"],"sheets":sheets})
        self.assertEqual(compiled.status_code,200,compiled.text)
        self.assertEqual(compiled.json()["status"],"COMPILED_REQUIRES_REVIEW")
        dl=self.client.get(compiled.json()["download_url"])
        self.assertEqual(dl.status_code,200)
        idx=dl.json()
        self.assertEqual(len(idx["sheet_manifests"]),len(analysis["sheets"]))
    def test_reject_unconfirmed(self):
        src=ROOT/"材料/excel/original_template.xlsx"
        r=self.client.post("/api/templates/analyze",files={"file":("source.xlsx",src.read_bytes(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        d=r.json()
        bad=self.client.post(f"/api/templates/{d['template_id']}/compile",
            json={"confirmed":False,"source_sha256":d["analysis"]["sha256"],"sheets":[{"name":d["analysis"]["sheets"][0]["name"],"cells":{}}]})
        self.assertEqual(bad.status_code,400)
    def test_reject_bad_template_id(self):
        r=self.client.get("/api/templates/../../etc/manifest-draft")
        self.assertIn(r.status_code,(400,404,405))
if __name__=="__main__": unittest.main()
