from pathlib import Path
import importlib.util, sys, unittest
ROOT=Path(__file__).resolve().parents[1]
class WorkbenchSmokeTests(unittest.TestCase):
    def test_backend_import_and_health(self):
        spec=importlib.util.spec_from_file_location("workbench_test_app",ROOT/"backend/app/main.py")
        module=importlib.util.module_from_spec(spec);sys.modules["workbench_test_app"]=module;spec.loader.exec_module(module)
        from fastapi.testclient import TestClient
        response=TestClient(module.app).get("/api/health")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["status"],"ok")
    def test_batch_manifest_validation(self):
        sys.path.insert(0,str(ROOT))
        from batch_runner import validate_package
        m,docs,workers,base=validate_package(ROOT/"package_manifest.json")
        self.assertEqual(len(docs),3)
        self.assertGreaterEqual(workers,1)
        self.assertEqual(m["schema_version"],"1.2")
if __name__=="__main__": unittest.main()
