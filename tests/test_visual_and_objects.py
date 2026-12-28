from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
from docx import Document
from docx.shared import Inches
from zipfile import ZipFile
import sys, shutil, unittest, json
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'材料/word'));sys.path.insert(0,str(ROOT/'材料/excel'))
import render_compare
import engine as xengine

class VisualAndObjectsTests(unittest.TestCase):
 def test_docx_render_identical_is_zero_diff(self):
  src=ROOT/'材料/word/tests/base_table.docx'
  result=render_compare.compare_docx_render(src,src)
  self.assertEqual(result['source_pages'],result['candidate_pages'])
  self.assertFalse(result['findings'],result['findings'])
 def test_docx_render_layout_change_detected(self):
  with TemporaryDirectory() as td:
   td=Path(td); src=td/'s.docx'; cand=td/'c.docx'
   d=Document();d.add_heading('投标文件',0);d.add_paragraph('固定内容。')
   d.save(src)
   d=Document(src)
   for _ in range(80): d.add_paragraph('新增内容用于改变分页。')
   d.save(cand)
   result=render_compare.compare_docx_render(src,cand)
   self.assertTrue(result['findings'],result)
   self.assertTrue(any(x['rule_id']=='WORD_RENDER_PAGE_COUNT_CHANGED' for x in result['findings']))
 def test_excel_non_cell_feature_inventory(self):
  src=ROOT/'材料/excel/original_template.xlsx'
  inv=xengine.package_feature_inventory(src)
  self.assertIn('comments',inv['counts'])
  self.assertIn('charts',inv['counts'])
 def test_word_image_anchor_change_detected(self):
  with TemporaryDirectory() as td:
   td=Path(td); img=td/'x.png'; Image.new('RGB',(80,40),'white').save(img)
   a=Document();a.add_paragraph('授权委托书');a.add_paragraph('本人（姓名）');a.add_picture(str(img),width=Inches(1));a.add_paragraph('七、其他资料')
   src=td/'s.docx';a.save(src)
   b=Document(src); b.save(td/'c.docx')
   from manifest_docx_engine import _image_placements
   import zipfile, tempfile
   candidate=td/'c.docx'; rewritten=td/'moved.docx'
   with ZipFile(candidate) as zin, ZipFile(rewritten,'w',zipfile.ZIP_DEFLATED) as zout:
    for item in zin.infolist():
     data=zin.read(item.filename)
     if item.filename=='word/document.xml':
      from lxml import etree
      root=etree.fromstring(data)
      ns={'wp':'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing'}
      pos=root.find('.//wp:extent',ns)
      if pos is not None: pos.set('cx',str(int(pos.get('cx','914400'))+914400))
      data=etree.tostring(root,xml_declaration=True,encoding='UTF-8',standalone=True)
     zout.writestr(item,data)
   with ZipFile(src) as z1, ZipFile(rewritten) as z2:
    self.assertNotEqual(_image_placements(z1),_image_placements(z2))
if __name__=='__main__': unittest.main(verbosity=2)
