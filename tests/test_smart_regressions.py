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

    def test_fixed_parenthetical_clauses(self):
        for old, new in [
            ('（投标有效期为180天）', '（投标有效期为90天）'),
            ('(服务期不少于 12 个月)', '(服务期不少于 6 个月)'),
            ('（税率为13%）', '（税率为9%）'),
            ('（￥100元）', '（￥200元）'),
            ('（2026年1月1日）', '（2026年1月2日）'),
            ('（无需填写）', '（必须填写）'),
        ]:
            with self.subTest(old=old):
                same = word.analyze_paragraph_match(old, old)
                for side in ('t_parts', 'b_parts'):
                    self.assertTrue(all(p['kind'] == 'fixed' for p in same[side]))
                self.assertIsNone(word.analyze_paragraph_match(old, new))
                self.assertEqual(word._classify_table_cell(old, new, 1, 1)[0], 'bad')

    def test_parenthetical_fields_and_partial_slots(self):
        for field in ['（）', '(投标人名称)', '（请填写项目编号）', '（投标有效期）', '（联系人姓名）']:
            self.assertEqual(word.fixed_segments(field), [])
            self.assertEqual(word._classify_table_cell(field, '甲', 1, 1)[0], 'fill')
        for slot in ['____', 'XX', '【天数】']:
            template = f'（投标有效期为{slot}天）'
            actual = '（投标有效期为180天）'
            parsed = word.analyze_paragraph_match(template, actual)
            self.assertEqual([p['text'] for p in parsed['t_parts'] if p['kind'] == 'fill'], [slot])
            self.assertEqual(word._classify_table_cell(template, actual, 1, 1)[0], 'fill')
            self.assertEqual(word._classify_table_cell(template, actual.replace('天', '月'), 1, 1)[0], 'bad')

    def test_form_fields_keep_their_rows(self):
        pairs = [
            ('致：XX公司[采购人名称]：', '致：示例集团有限公司[采购人名称]：'),
            ('系XX公司[应答方单位名称]的法定代表人。', '系测试有限公司的法定代表人。'),
            ('（应答人名称）（以下称“我方”）已研究（询比采购项目名称）采购包（采购项目编号：）全部内容。',
             '（测试有限公司）（以下称“我方”）已研究（示例采购）采购包（采购项目编号：A-01）全部内容。'),
            ('本人XX [法定代表人姓名]系 XX公司[应答人名称]的代表。', '本人甲某 系 测试有限公司的代表。'),
            ('应答人名称：（盖单位公章）', '应答人名称：测试有限公司（盖单位公章）'),
            ('日期：XX年XX月XX日', '日期：2025年1月23日'),
        ]
        def create(name, values):
            doc = Document()
            doc.add_paragraph('第六章 投标文件格式')
            doc.add_paragraph('一、应答函')
            for text in values:
                doc.add_paragraph(text)
            path = self.root/name
            doc.save(path)
            return path

        template = create('t.docx',[t for t,b in pairs])
        bid = create('b.docx',[b for t,b in pairs])
        report = word.analyze_pair(template,bid)
        rows = report["sections"][0]["rows"]
        self.assertEqual([(r["type"],r["status"]) for r in rows],[("pair","filled")]*len(pairs))
        self.assertEqual(report["summary"]["critical"],0)
        for (t,b), row in zip(pairs,rows):
            for key, raw in [('t_parts',t),('b_parts',b)]:
                self.assertEqual(''.join(p['text'] for p in row[key]),raw)
        changed = create('changed.docx',[b.replace('全部内容','部分内容') for t,b in pairs])
        altered = word.analyze_pair(template,changed)
        self.assertGreater(altered['summary']['critical'],0)
        self.assertIsNone(word.analyze_paragraph_match('日期：2025年1月1日','日期：2025年2月2日'))
        self.assertIsNone(word.analyze_paragraph_match(pairs[1][0],pairs[1][1].replace('法定代表人','代理人')))

    def test_missing_date_cannot_consume_later_date(self):
        label = '日期：XX年XX月XX日'
        paths = []
        for n, dates in enumerate(([label], [])):
            doc = Document()
            doc.add_paragraph('第六章 投标文件格式')
            doc.add_paragraph('一、商务应答函')
            for text in dates+['我方承诺履行本项目采购文件中约定的全部责任和义务，保证所有文件真实、完整，并严格遵守各项规定。',label if not n else '日期：2025年1月2日']:
                doc.add_paragraph(text)
            paths.append(self.root/f'{n}.docx')
            doc.save(paths[-1])
        rows = word.analyze_pair(*paths)['sections'][0]['rows']
        self.assertEqual([r['status'] for r in rows],['missing','same','filled'])

    def test_validity_clause_in_report(self):
        template, bid = self.root / 'template.docx', self.root / 'bid.docx'
        for path, days in [(template, 180), (bid, 90)]:
            doc = Document()
            if path == template:
                doc.add_paragraph('第六章 投标文件格式')
            doc.add_paragraph(f'一、商务投标函（投标有效期为{days}天）')
            name = '（投标人名称）' if path == template else '甲公司'
            doc.add_paragraph(f'我方{name}确认以下条款（投标有效期为{days}天）。')
            doc.add_paragraph('二、技术响应书')
            doc.add_paragraph('我方确认并遵守招标文件中的全部技术要求。')
            doc.save(path)
        result = word.analyze_pair(template, bid)
        self.assertEqual(result['summary']['fill_count'], 0)
        self.assertEqual([r['status'] for r in result['sections'][0]['rows']], ['review', 'changed'])
        self.assertIn('FIXED_TEXT_CHANGED', {f['rule_id'] for f in result['findings']})
        json.dumps(result)
        self.assertIn('投标有效期为180天', word.render_html(result))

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

    def test_numbered_standalone_template(self):
        def create(name, template=False, changed=False):
            doc = Document()
            for index, title in enumerate(["商务应答文件封面", "商务承诺书", "服务要求"], 1):
                if template:
                    doc.add_paragraph(f"{index}.{title}", style="Title")
                else:
                    doc.add_heading(title, level=1)
                if index == 1:
                    doc.add_paragraph("项目名称：【项目名称】" if template else "项目名称：测试项目")
                if index == 2:
                    doc.add_heading("1.内部条款", level=1 if template else 2)
                    doc.add_paragraph("2.7服务范围", style="Title" if template else "Heading 2")
                    doc.add_paragraph("服务有效期为九十天。" if changed else "服务有效期为三十天。")
                doc.add_paragraph("我方接受本项目全部要求并承担相应责任。")
            path = self.root/name
            doc.save(path)
            return path

        template = create("template.docx", template=True)
        report = word.analyze_pair(template,create("bid.docx"))
        self.assertEqual(report["summary"]["template_sections"],3)
        self.assertEqual(report["summary"]["matched_sections"],3)
        self.assertGreater(report["summary"]["fill_count"],0)
        self.assertEqual(report["summary"]["critical"],0)
        altered = word.analyze_pair(template, create("changed.docx",changed=True))
        self.assertGreater(altered["summary"]["critical"],0)

    def test_unrelated_numbered_headings_not_a_template(self):
        doc = Document()
        for title in ("1.会议记录", "2.工作计划"):
            doc.add_paragraph(title,style="Title")
            doc.add_paragraph("普通文件")
        self.assertIsNone(word.find_format_chapter(word.extract_blocks(doc)))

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
