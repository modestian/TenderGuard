from pathlib import Path
from tempfile import TemporaryDirectory
from openpyxl import load_workbook
import json, shutil, sys, unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"材料/excel"))
import engine

class AccuracyRegression(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.base=Path(self.tmp.name)
        self.source=self.base/"source.xlsx"
        self.manifest=self.base/"manifest.json"
        shutil.copy2(ROOT/"材料/excel/original_template.xlsx",self.source)
        shutil.copy2(ROOT/"材料/excel/manifest.json",self.manifest)
    def tearDown(self): self.tmp.cleanup()
    def candidate_copy(self,name="candidate.xlsx"):
        p=self.base/name;shutil.copy2(self.source,p);return p
    def evaluate(self,candidate):
        return engine.evaluate(self.source,candidate,self.manifest)
    def mutate(self,cell,value,name):
        p=self.candidate_copy(name);w=load_workbook(p);w["报价表"][cell]=value;w.save(p);return p
    def test_identical_source_has_no_blocking_findings(self):
        r=self.evaluate(self.source)
        self.assertEqual(r["status"],"no_configured_rule_violation",r["findings"])
        self.assertFalse([f for f in r["findings"] if f["severity"] in ("critical","review","manual_review")])
    def test_fixed_label_tampering_is_critical(self):
        w=load_workbook(self.source);old=w["报价表"]["A5"].value
        self.assertIn("投标人：",old)
        new=old.replace("投标人：","投标代理人：",1)
        p=self.mutate("A5",new,"label_tamper.xlsx")
        r=self.evaluate(p)
        self.assertEqual(r["status"],"critical")
        self.assertTrue(any(f["rule_id"]=="A5_FIXED_TEXT_OR_VALUE_INVALID" for f in r["findings"]))
    def test_formula_tampering_is_critical(self):
        p=self.mutate("H3","=E3*G3","formula_tamper.xlsx")
        r=self.evaluate(p)
        self.assertEqual(r["status"],"critical")
        self.assertTrue(any(f["rule_id"] in ("FORMULA_CHANGED","PROTECTED_FORMULA_MISMATCH") for f in r["findings"]))
    def test_protected_style_tampering_is_critical(self):
        p=self.candidate_copy("style_tamper.xlsx")
        w=load_workbook(p);c=w["报价表"]["A1"];c.font=c.font.copy(bold=not bool(c.font.bold));w.save(p)
        r=self.evaluate(p)
        self.assertEqual(r["status"],"critical")
        self.assertTrue(any(f["rule_id"]=="CELL_STYLE_CHANGED" for f in r["findings"]))
    def test_authorized_value_can_change_without_style_permission(self):
        p=self.mutate("F3","测试品牌 / 测试型号","authorized_value.xlsx")
        r=self.evaluate(p)
        self.assertFalse(any(f["rule_id"]=="PROTECTED_CELL_VALUE_CHANGED" and f["location"]=="F3" for f in r["findings"]))
        self.assertFalse(any(f["rule_id"]=="EDITABLE_TEXT_INVALID" and f["location"]=="F3" for f in r["findings"]))
if __name__=="__main__":unittest.main(verbosity=2)
