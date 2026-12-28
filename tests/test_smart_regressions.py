import json
import sys
import tempfile
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from docx import Document
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import smart_excel_compare as excel
import smart_word_compare as word


class RegressionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def workbooks(self, configure):
        paths = [self.root / name for name in ('template.xlsx', 'candidate.xlsx')]
        for i, path in enumerate(paths):
            book = Workbook()
            configure(book.active, i)
            book.save(path)
        result = excel.analyze_excel_pair(*paths)
        json.dumps(result)
        excel.render_html(result)
        return result

    def test_fixed_values(self):
        pairs = [
            ('=SUM(B1:B2)', 'SUM(B1:B2)'),
            ('="A B"', '="AB"'),
            ('="A"', '="a"'),
            (100000000, 100000000.01),
            (1, True),
            (datetime(2026, 1, 1), datetime(2026, 1, 2)),
        ]

        def configure(sheet, side):
            for row, pair in enumerate(pairs, 1):
                sheet.cell(row, 1, pair[side])
            sheet['B1'] = '=1+2'
            if side:
                sheet['B1'].data_type = 's'
        result = self.workbooks(configure)
        self.assertEqual({f['location'] for f in result['findings'] if f['severity'] == 'critical'},
                         {'A1', 'A2', 'A3', 'A4', 'A5', 'A6', 'B1'})

    def test_removed_layout_and_hidden_dimensions(self):
        def configure(sheet, side):
            sheet['A1'] = '固定'
            sheet['C2'] = '备注'
            if side:
                sheet.row_dimensions[2].hidden = True
                sheet.column_dimensions.group('B', 'C', hidden=True)
            else:
                sheet.row_dimensions[1].height = 50
                sheet.column_dimensions['A'].width = 60
                sheet['B1'].number_format = '0.00'
        rules = {f['rule_id'] for f in self.workbooks(configure)['findings']}
        self.assertTrue({'ROW_VISIBILITY_CHANGED', 'COLUMN_VISIBILITY_CHANGED',
                         'CELL_STYLE_CHANGED', 'ROW_HEIGHT_CHANGED', 'COLUMN_WIDTH_CHANGED'} <= rules)

    def test_merged_cell_coordinates(self):
        def configure(sheet, side):
            sheet.merge_cells('A1:B2')
            sheet['A1'] = '类别'
            sheet['C2'] = '项目'
        result = self.workbooks(configure)
        self.assertFalse(result['findings'])
        for row in result['sections'][0]['rows']:
            for key in ('t_cells', 'b_cells'):
                self.assertEqual([(c['col'], c['span']) for c in row[key]], [(1, 2), (3, 1)])

    def test_fixed_word_cells(self):
        for old, new in [('1', '10'), ('投标人资质', '不投标人资质'),
                         ('金额【元】元', '不金额5元'), ('金额____元', '金额5元整')]:
            self.assertEqual(word._classify_table_cell(old, new, 1, 1)[0], 'bad')
        for old, new in [('金额____元', '金额5元'), ('公司【名称】', '公司甲'), ('备注：', '备注：无')]:
            self.assertEqual(word._classify_table_cell(old, new, 1, 1)[0], 'fill')
        self.assertTrue(word.analyze_paragraph_match('接受条款', '不接受条款')['has_extra'])

    def test_examples_and_merges(self):
        template = {'rows': [['姓名', '单位'], ['示例', '某公司'], ['1', '']]}
        actual = {'rows': [['姓名', '单位'], ['1', '甲公司']]}
        self.assertFalse(word.compare_table_rows(template, actual)[0])
        actual['rows'][0][0] = '改动'
        self.assertTrue(word.compare_table_rows(template, actual)[0])
        before = {'rows': [['姓名', '', '']], 'spans': [[1, 1, 1]]}
        after = dict(before, spans=[[1, 2, 0]])
        self.assertEqual(word.compare_table_rows(before, after)[0][0]['rule_id'], 'TABLE_STRUCTURE_CHANGED')

    def test_repartitioned_word_grid(self):
        template = {'rows': [['单位', '', '', '传真', '']], 'spans': [[1, 2, 0, 1, 1]]}
        bid = {'rows': [['单位', '甲公司', '传真', '123']], 'spans': [[1, 1, 1, 1]]}
        findings, fills, rows = word.compare_table_rows(template, bid, with_rows=True)
        self.assertFalse(findings)
        self.assertEqual(fills, 2)
        self.assertEqual([c['kind'] for c in rows[0]['b_cells']], ['fixed', 'fill', 'fixed', 'fill'])
        bid['rows'][0][2] = '修改传真'
        self.assertEqual(word.compare_table_rows(template, bid)[0][0]['severity'], 'critical')

    def test_label_fill_and_vertical_merge_require_review(self):
        label = word._classify_table_cell('姓名', '姓 名：某人', 1, 1)
        self.assertEqual(label[3]['severity'], 'manual_review')
        before = {'rows': [['姓名', '']], 'vertical': [(None, None)]}
        after = dict(before, vertical=[(None, 'restart')])
        self.assertEqual(word.compare_table_rows(before, after)[0][0]['severity'], 'manual_review')

    def test_volumes(self):
        template, first, second = [self.root / n for n in ('模板.docx', '商务.docx', '技术.docx')]
        for path, indices in [(template, [0, 1]), (first, [0]), (second, [1])]:
            doc = Document()
            if path == template:
                doc.add_paragraph('第六章 投标文件格式')
            for i in indices:
                doc.add_paragraph(['一、商务投标函', '二、技术响应书'][i])
                doc.add_paragraph('我方确认并遵守招标文件中的全部要求，承担相应责任，接受所有规定。')
            doc.save(path)
        self.assertEqual(word.analyze_pair(template, first)['summary']['missing_sections'], 1)
        result = word.analyze_volumes(template, [second, first])
        self.assertEqual(result['summary']['matched_sections'], 2)
        self.assertEqual(result['summary']['missing_sections'], 0)
        self.assertEqual([sec['source_file'] for sec in result['sections']], [first.name, second.name])
        self.assertIn(first.name, word.render_html(result))
        duplicate = word.analyze_volumes(template, [first, first])
        self.assertEqual(duplicate['summary']['missing_sections'], 1)
        self.assertEqual(duplicate['summary']['extra_sections'], 1)


class VolumeApiTests(unittest.TestCase):
    def test_single_and_multi_upload(self):
        from fastapi.testclient import TestClient
        from PIL import Image
        from backend.app import main

        def document(name, indices, color=None):
            doc = Document()
            if color is None:
                doc.add_paragraph('第六章 投标文件格式')
            for i in indices:
                doc.add_paragraph(['一、商务投标函', '二、技术响应书'][i])
                doc.add_paragraph('我方确认并遵守招标文件中的全部要求，承担相应责任，接受所有规定。')
                if color:
                    img = BytesIO()
                    Image.new('RGB', (12, 12), color).save(img, 'PNG')
                    doc.add_picture(img)
            out = BytesIO()
            doc.save(out)
            return ('bid_file' if color else 'tender_file', (name, out.getvalue()))

        template = document('模板.docx', [0, 1])
        first = document('商务.docx', [0], 'red')
        second = document('技术.docx', [1], 'blue')
        endpoint = '/api/smart/word-detect'
        with tempfile.TemporaryDirectory() as tmp, patch.object(main, 'JOBS', Path(tmp)), TestClient(main.app) as client:
            self.assertEqual(client.post(endpoint, files=[template, first, first]).status_code, 400)
            single = client.post(endpoint, files=[template, first])
            self.assertEqual(single.status_code, 200, single.text[:250])
            self.assertEqual(single.json()['result']['summary']['missing_sections'], 1)
            response = client.post(endpoint, files=[template, first, second])
            self.assertEqual(response.status_code, 200, response.text[:250])
            data = response.json()
            result = client.get(data['report_url']).json()
            self.assertEqual(result['summary']['matched_sections'], 2)
            self.assertIn('技术.docx', client.get(data['html_url']).text)
            urls = {url for sec in result['sections'] for row in sec['rows']
                    for url in row.get('b_images', [])}
            self.assertEqual(len(urls), 2)
            self.assertEqual(len({client.get(url).content for url in urls}), 2)


if __name__ == '__main__':
    unittest.main()
