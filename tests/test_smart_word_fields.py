import json
import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

import smart_word_compare as word


FILLS = [
    ('在（应答有效期为    天）内不撤销。', '在（应答有效期为 90 天）内不撤销。'),
    ('人民币（大写 ）（￥ ）。', '人民币（大写陆仟元整）（￥6000.00）。'),
    ('姓名： 性别： 年龄： 职务：', '姓名：甲 性别：女 年龄：40 职务：经理'),
    ('委托期限： 。', '委托期限：2026年1月1日至2026年2月1日。'),
    ('根据 XXX 项目采购（采购项目编号： ）', '根据 示例工程 项目采购（采购项目编号：A-01）'),
    ('本人XX [法定代表人姓名]系 XX公司[应答人名称]的代表。', '本人甲某 系 测试有限公司的代表。'),
]


class WordFieldTests(unittest.TestCase):
    def report(self, pairs, *, spacing=False):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for side in (0, 1):
                doc = Document()
                if not side:
                    doc.add_paragraph('第六章 投标文件格式')
                doc.add_paragraph('一、商务应答函')
                for pair in pairs:
                    p = doc.add_paragraph()
                    if callable(pair[side]):
                        pair[side](p)
                    else:
                        p.add_run(pair[side])
                    if side and spacing:
                        p.paragraph_format.line_spacing = 1.5
                doc.add_paragraph('二、其他说明')
                doc.add_paragraph('我方确认遵守本项目约定的全部条款，按期交付合同约定的全部产品并提供相关服务。')
                paths.append(Path(tmp) / f'{side}.docx')
                doc.save(paths[-1])
            return json.loads(json.dumps(word.analyze_pair(*paths)))

    def test_normal_fields_are_aligned_and_only_values_highlighted(self):
        result = self.report(FILLS)
        rows = result['sections'][0]['rows']
        self.assertEqual([(r['type'], r['status']) for r in rows], [('pair', 'filled')] * len(FILLS))
        self.assertEqual(result['summary']['fill_count'], len(FILLS))
        self.assertEqual(result['findings'], [])
        for row in rows:
            for side in ('t', 'b'):
                self.assertEqual(''.join(p['text'] for p in row[side + '_parts']), row[side])
        for index, values in [(0, ['90']), (1, ['陆仟元整', '6000.00']), (2, ['甲', '女', '40', '经理']),
                              (4, ['示例工程', 'A-01'])]:
            self.assertEqual([p['text'] for p in rows[index]['b_parts'] if p['kind'] == 'fill'], values)

    def test_variants_in_paragraphs_and_tables(self):
        for before, after in FILLS + [
            ('姓名：性别：年龄：职务：', FILLS[2][1]),
            ('委托期限：。', FILLS[3][1]),
            ('服务期为\t个月，税率为　%。', '服务期为12个月，税率为13%。'),
            ('人民币（大写    ）（¥    ）。', '人民币（大写叁仟元整）（¥3,000.00元）。'),
            ('根据 XXX 项目采购(采购项目编号： )的公告。', '根据示例项目采购项目采购(采购项目编号：A-1)的公告。'),
        ]:
            with self.subTest(template=before):
                parsed = word.analyze_paragraph_match(before, after)
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed['status'], 'filled')
                self.assertEqual(word._classify_table_cell(before, after, 1, 1)[0], 'fill')

    def test_preserve_fixed_literals_and_field_boundaries(self):
        for before, after in [
            ('服务期 12 个月', '服务期 120 个月'),
            ('我方承诺 遵守约定。', '我方承诺 不遵守约定。'),
            ('服务期为 90 天。', '服务期为 900 天。'),
            ('服务期为  天。', '服务期为 12 个月。'),
            ('人民币（大写 ）（￥ ）。', '美元（大写陆仟元整）（￥6000.00）。'),
            ('金额（￥100元）', '金额（￥1000元）'),
            ('姓名：性别：年龄：职务：', '姓名：甲 年龄：40 性别：女 职务：经理'),
            ('姓名：性别：年龄：职务：', '姓名：甲 年龄：40 职务：经理'),
            ('委托期限： 。', '委托期限：2026年1月1日'),
            ('设备型号AXXX1', '设备型号A1231'),
            ('交货期：收到通知后十天。', '交货期：另行协商。'),
            ('根据 XXX 项目采购（采购项目编号： ）', '根据测试项目采购（合同编号：A）'),
        ]:
            with self.subTest(template=before):
                self.assertIsNone(word.analyze_paragraph_match(before, after))
                self.assertEqual(word._classify_table_cell(before, after, 1, 1)[0], 'bad')

    def test_mixed_changes_keep_fill_and_locate_negation(self):
        t = '根据 XXX 项目采购（采购项目编号： ），我方愿意承担全部责任。'
        b = '根据 测试工程 项目采购（采购项目编号：A-01），我方不愿意承担全部责任。'
        r = self.report([(t, b)])
        self.assertEqual(r['summary']['critical'], 1)
        row = r['sections'][0]['rows'][0]
        self.assertEqual(row['status'], 'changed')
        self.assertEqual([p['text'] for p in row['b_parts'] if p['kind'] == 'bad'], ['不'])
        self.assertEqual([p['text'] for p in row['b_parts'] if p['kind'] == 'fill'], ['测试工程', 'A-01'])
        self.assertEqual(''.join(p['text'] for p in row['b_parts']), b)
        self.assertEqual(r['findings'][0]['row_index'], 0)
        self.assertIn("class='seg-bad'>不</span>", word.render_html(r))

    def test_ambiguous_fill_gets_review_not_automatic_acceptance(self):
        r = self.report([('服务期为  天。', '服务期为另行约定天。')])
        self.assertEqual(r['summary']['critical'], 0)
        self.assertEqual(r['summary']['manual_review'], 1)
        self.assertEqual(r['summary']['fill_count'], 0)
        self.assertEqual(r['findings'][0]['rule_id'], 'FIELD_VALUE_REVIEW')
        self.assertEqual(r['sections'][0]['rows'][0]['status'], 'review')

    def test_underlined_blank_is_local_and_control_text_is_preserved(self):
        def field(p):
            p.add_run('我方指定')
            p.add_run('   ').underline = True
            p.add_run('为项目联系人。')
        def controlled(p):
            p.add_run('我方承诺')
            control = OxmlElement('w:sdt')
            content = OxmlElement('w:sdtContent')
            run = OxmlElement('w:r')
            text = OxmlElement('w:t')
            text.text = '全部'
            run.append(text)
            content.append(run)
            control.append(content)
            p._p.append(control)
            p.add_run('履行。')
        r = self.report([(field, '我方指定甲某为项目联系人。'), (controlled, '我方承诺部分履行。')])
        rows = r['sections'][0]['rows']
        self.assertEqual([row['status'] for row in rows], ['filled', 'changed'])
        self.assertIn('全部', rows[1]['t'])
        self.assertEqual(r['summary']['critical'], 1)

    def test_checkbox_selection_and_removed_box_are_fills(self):
        for t, b in [('□是          □否          □不涉及', '☑是          □否          □不涉及'),
                     ('□是          □否          □不涉及', '□是          ☑否          □不涉及'),
                     ('□非木质包装材料；', '非木质包装材料；')]:
            parsed = word.analyze_paragraph_match(t, b)
            self.assertIsNotNone(parsed, t)
            self.assertEqual(parsed['status'], 'filled', t)
            self.assertEqual(''.join(p['text'] for p in parsed['b_parts']), b)
        self.assertIsNone(word.analyze_paragraph_match('□是 必须遵守', '☑是 可以偏离'))

    def test_date_blanks_and_sentence_tail_are_fills(self):
        for t, b in [
            ('日期：_     __ 年_     __月_    _ _日', '日期：_ 2026_ 年_ 12__月_ 18 _日'),
            ('成立时间：年月日', '成立时间：2006年5月31日'),
            ('_______年_______月_______日', '日期： 2026 年 12 月 14_日'),
            ('其他补充说明（如有）： ____________________', '其他补充说明（如有）：无。_'),
        ]:
            parsed = word.analyze_paragraph_match(t, b)
            self.assertIsNotNone(parsed, t)
            self.assertEqual(parsed['status'], 'filled', t)
            self.assertEqual(''.join(p['text'] for p in parsed['b_parts']), b)

    def test_format_details_and_escaping(self):
        r = self.report([('甲方承诺<示例>。', '甲方承诺<示例>。'), ('服务期 12 个月。', '服务期 120 个月。')], spacing=True)
        fmt = next(f for f in r['findings'] if f['rule_id'] == 'FORMAT_OR_LAYOUT_CHANGED')
        self.assertEqual([c['row_index'] for c in fmt['detail']['changes']], [0, 1])
        self.assertNotIn('line_spacing', fmt['message'])
        self.assertEqual(r['summary']['critical'], 1)
        report = word.render_html(r)
        self.assertNotIn('<示例>', report)
        self.assertIn('行距', report)

    def test_negation_beside_field_and_replaced_unit_are_visible(self):
        pairs = [('我方（姓名）承担责任。', '我方甲不承担责任。'),
                 ('服务期为____天。', '服务期为90个月。')]
        report = self.report(pairs)
        self.assertEqual(report['summary']['critical'], 2)
        for row, (fill, bad) in zip(report['sections'][0]['rows'], [('甲', '不'), ('90', '个月')]):
            parts = row['b_parts']
            self.assertEqual([p['text'] for p in parts if p['kind'] == 'fill'], [fill])
            self.assertEqual([p['text'] for p in parts if p['kind'] == 'bad'], [bad])

    def test_ambiguous_boundaries_and_partially_empty_labels(self):
        for source, value in [
            ('根据XX项目[项目名称]XX采购包[采购包名称]的公告。', '根据示例项目示例包的公告。'),
            ('姓名：性别：年龄：职务：', '姓名：甲 性别： 年龄：40 职务：经理'),
        ]:
            parsed = word.analyze_paragraph_match(source, value)
            self.assertEqual(parsed['status'], 'review')
            self.assertEqual(word._classify_table_cell(source, value, 2, 3)[0], 'review')

    def test_content_control_and_underlined_cell_after_example(self):
        def field(p):
            p.add_run('我方指定')
            control = OxmlElement('w:sdt')
            props = OxmlElement('w:sdtPr')
            props.append(OxmlElement('w:showingPlcHdr'))
            control.append(props)
            content = OxmlElement('w:sdtContent')
            run = OxmlElement('w:r')
            text = OxmlElement('w:t')
            text.text = '点击输入'
            run.append(text)
            content.append(run)
            control.append(content)
            p._p.append(control)
            p.add_run('为项目联系人。')
        report = self.report([(field, '我方指定乙为项目联系人。')])
        self.assertEqual(report['summary']['fill_count'], 1)
        doc = Document()
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = '示例'
        table.cell(1, 0).text = '授权'
        p = table.cell(1, 1).paragraphs[0]
        p.add_run('我方指定')
        p.add_run('  ').underline = True
        p.add_run('为项目联系人。')
        template = word.extract_blocks(doc)[0]
        findings, fills, rows = word.compare_table_rows(
            template, {'rows': [['授权', '我方指定甲为项目联系人。']]}, True)
        self.assertFalse(findings)
        self.assertEqual(fills, 1)
        self.assertEqual(rows[0]['t_row'], 2)
        self.assertEqual(rows[0]['b_cells'][1]['kind'], 'fill')
