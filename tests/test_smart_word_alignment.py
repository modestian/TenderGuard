import json
import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

import smart_word_compare as word


HEADER = ['序号', '姓名', '证件号码', '职务']
ROLES = [['1', '', '', '主要负责人（最高行政负责人）'],
         ['2', '', '', '......'], ['3', '', '', '……'], ['4', '', '', '']]


class WordAlignmentTests(unittest.TestCase):
    def report(self, template, bid):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, items in [('template', template), ('bid', bid)]:
                doc = Document()
                if name == 'template':
                    doc.add_paragraph('第六章 投标文件格式')
                doc.add_paragraph('一、商务应答函')
                for item in items:
                    if isinstance(item, str):
                        doc.add_paragraph(item)
                    else:
                        table = doc.add_table(rows=len(item), cols=len(item[0]))
                        for row, values in zip(table.rows, item):
                            for cell, value in zip(row.cells, values):
                                cell.text = value
                doc.add_paragraph('二、其他说明')
                doc.add_paragraph('我方确认遵守本项目约定的全部条款，按期交付合同约定的全部产品并提供相关服务。')
                paths.append(Path(tmp) / (name + '.docx'))
                doc.save(paths[-1])
            return json.loads(json.dumps(word.analyze_pair(*paths)))

    def test_signature_changes_are_paired_and_checked(self):
        before = ['下列各项均应按要求填写。', '应答人名称： （盖单位公章）',
                  '法定代表人/负责人或其委托代理人： （签字或签章）', '____年____月____日']
        after = [before[0], '应答人： 测试技术服务股份有限公司 （公章）',
                 '法定代表人或授权代表： （签字或签章）', '日期： 2026 年 1 月 2 日']
        report = self.report(before, after)
        rows = report['sections'][0]['rows']
        self.assertEqual([(r.get('t'), r.get('b')) for r in rows], list(zip(before, after)))
        self.assertEqual([r['status'] for r in rows], ['same', 'changed', 'changed', 'filled'])
        self.assertEqual([f['rule_id'] for f in report['findings']], ['FIXED_TEXT_CHANGED'] * 2)
        for row in rows:
            for side in ('t', 'b'):
                self.assertEqual(''.join(p['text'] for p in row[side + '_parts']), row[side])

    def test_distinguish_labels_with_long_values_and_extra_fields(self):
        before = ['项目名称：____', '联系人姓名：____', '联系方式：____']
        after = ['项目：' + '测试工程'*10, '单位名称：合成单位', '联系人：甲', '联系方式：123']
        rows = self.report(before, after)['sections'][0]['rows']
        self.assertEqual([r['status'] for r in rows], ['changed', 'added', 'changed', 'filled'])
        self.assertEqual(rows[2]['b'], after[2])

    def test_spaces_and_literal_comparisons_do_not_open_slots_or_hide_clauses(self):
        self.assertIsNone(word.analyze_paragraph_match('服务期 12 个月', '服务期 120 个月'))
        self.assertIsNone(word.analyze_paragraph_match('要求 0 < A < 5 且 B > 0', '要求 0 < A < 9 且 B > 0'))
        for tpl, bid in [('联系人：____', '联系人： 甲'), ('签署日期： 年 月 日', '签署日期：2026年1月2日')]:
            self.assertFalse(word.analyze_paragraph_match(tpl, bid)['has_extra'])
        before = ['注：填写说明', '服务承诺：必须满足。']
        report = self.report(before, [before[0], '服务承诺：另议。'])
        self.assertEqual(report['summary']['critical'], 1)

    def test_sparse_numbered_rows_do_not_steal_fixed_row(self):
        for value, expected in [('无', 'critical'), (ROLES[0][-1], 'filled')]:
            bid = [HEADER, ['1', '无', '无', value]]
            report = self.report([[HEADER, *ROLES]], [bid])
            rows = report['sections'][0]['rows']
            self.assertEqual([(r['t_row'], r['b_row']) for r in rows],
                             [(1, 1), (2, 2), (3, None), (4, None), (5, None)])
            self.assertEqual(rows[1]['status'], expected)
            errors = [f for f in report['findings'] if f['severity'] == 'critical']
            self.assertEqual(len(errors), int(expected == 'critical'))
            if errors:
                self.assertEqual((errors[0]['location'], errors[0]['row_index']), ('table_row:2,col:4', 1))
                self.assertEqual([c['kind'] for c in rows[1]['b_cells']], ['fixed', 'fill', 'fill', 'bad'])
            change = next(f for f in report['findings'] if f['rule_id'] == 'TABLE_STRUCTURE_CHANGED')
            self.assertEqual(change['row_index'], 2)

    def test_extra_missing_and_retained_serials_preserve_source_coordinates(self):
        template = [HEADER, ['示例', '', '', ''], *ROLES]
        bid = [HEADER, ['10', '', '', '新增'], ['1', '', '', '修改'], ['4', '甲', '', '成员']]
        report = self.report(['前置说明文字', template], ['前置说明文字', bid])
        rows = report['sections'][0]['rows']
        self.assertEqual([(r['t_row'], r['b_row']) for r in rows[1:]],
                         [(1, 1), (None, 2), (3, 3), (4, None), (5, None), (6, 4)])
        self.assertEqual(rows[-1]['b_cells'][0]['coord'], 'R4C1')
        self.assertIn('行 6', word.render_html(report))
        errors = [f for f in report['findings'] if f['severity'] == 'critical']
        self.assertEqual([(f['row_index'], f['location']) for f in errors], [(3, 'table_row:3,col:4')])

    def test_insertion_renumbering_and_repeated_labels(self):
        left = [['1', '甲项'], ['2', '乙项'], ['3', '丙项']]
        right = [['1', '甲项'], ['2', '增补'], ['3', '乙项'], ['4', '丙项']]
        self.assertEqual(word._align_table_rows({'rows': left}, {'rows': right}),
                         [('pair', 0, 0), ('b', 1), ('pair', 1, 2), ('pair', 2, 3)])
        repeated = [[str(i), '相同条件'] for i in range(1, 5)]
        self.assertEqual(word._align_table_rows({'rows': repeated}, {'rows': repeated[::2]}),
                         [('pair', 0, 0), ('t', 1), ('pair', 2, 1), ('t', 3)])

    def test_empty_and_placeholder_rows_cannot_hide_fixed_changes(self):
        for blank in [['', ''], ['……', '']]:
            template = {'rows': [['项目', '要求'], blank, ['交付', '十天']]}
            bid = {'rows': [['项目', '要求'], ['交付', '三天']]}
            findings, _, rows = word.compare_table_rows(template, bid, True)
            self.assertEqual([f['location'] for f in findings], ['table_row:3,col:2'])
            self.assertEqual(rows[-1]['b_cells'][1]['kind'], 'bad')
        self.assertTrue(word.compare_table_rows({'rows': [['……', '强制条款']]}, {'rows': []})[0])

    def test_changed_numbers_and_unpaired_rows_cannot_disappear(self):
        for label in ('序号', '金额'):
            original = [[label, '说明'], ['1', ''], ['2', '']]
            altered = [[label, '说明'], ['10', ''], ['2', '']]
            report = self.report([original], [altered])
            self.assertEqual([f['location'] for f in report['findings']], ['table_row:2,col:1'])
            self.assertEqual(report['summary']['critical'], 1)
            report = self.report([original], [altered[::2]])
            self.assertEqual(report['summary']['critical'], int(label == '金额'))
        before = [['序号', '说明'], ['1', ''], ['2', '']]
        after = [['序号', '说明'], ['10', ''], ['20', '']]
        report = self.report([before], [after])
        self.assertEqual([f['rule_id'] for f in report['findings']], ['TABLE_STRUCTURE_CHANGED'])
        self.assertEqual(report['summary']['manual_review'], 1)

    def test_row_key_beats_repeated_value_and_sparse_header_stays_paired(self):
        left = [['项目', '期限'], ['交货期', '七天'], ['收货期', '十五天']]
        right = [['项目', '期限'], ['收货期', '七天']]
        self.assertEqual(word._align_table_rows({'rows': left}, {'rows': right}),
                         [('pair', 0, 0), ('t', 1), ('pair', 2, 1)])
        left.extend([[f'审查条件{i}', f'必备材料{i}'] for i in range(15)])
        report = self.report([left], [right])
        self.assertTrue(all(row['type'] == 'table_row' for row in report['sections'][0]['rows']))

    def test_missing_inserted_and_edited_rows_keep_order(self):
        template = [['序号', '条款', '填写']] + [[str(i), '固定条款', ''] for i in range(1, 11)]
        for removed in range(1, 10):
            for inserted in (1, 5, 10):
                actual = [row[:] for i, row in enumerate(template) if i != removed]
                actual[-1][1] = '已修改'
                actual.insert(inserted, ['99', '新增项', ''])
                ops = word._align_table_rows({'rows': template}, {'rows': actual})
                self.assertEqual([op[1] for op in ops if op[0] != 'b'], list(range(len(template))))
                self.assertEqual([op[-1] for op in ops if op[0] != 't'], list(range(len(actual))))
                for op in ops:
                    if op[0] == 'pair':
                        self.assertEqual(template[op[1]][0], actual[op[2]][0])

    def test_merged_bid_cell_keeps_strongest_highlight(self):
        template = {'rows': [['序号', '', '固定要求']], 'spans': [[1, 1, 1]]}
        bid = {'rows': [['序号', '填入', '填入']], 'spans': [[1, 2, 0]]}
        findings, _, rows = word.compare_table_rows(template, bid, True)
        self.assertEqual(findings[-1]['location'], 'table_row:1,col:3')
        self.assertEqual(rows[0]['b_cells'][1]['kind'], 'bad')

    def test_omitted_grid_columns_do_not_shift_visible_text(self):
        doc = Document()
        table = doc.add_table(rows=2, cols=3)
        row = table.rows[1]
        row.cells[1].text = '固定要求'
        row._tr.remove(row._tr.tc_lst[0])
        before = OxmlElement('w:gridBefore')
        before.set(qn('w:val'), '1')
        row._tr.get_or_add_trPr().append(before)
        block = word.extract_blocks(doc)[0]
        findings, _, rows = word.compare_table_rows(block, block, True)
        self.assertFalse(findings)
        cell = next(c for c in rows[1]['t_cells'] if c['value'])
        self.assertEqual(cell['coord'], 'R2C2')


class ImageOnlySectionTests(unittest.TestCase):
    def test_image_only_bid_section_is_review_not_missing_text(self):
        from io import BytesIO
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for side in (0, 1):
                doc = Document()
                if not side:
                    doc.add_paragraph('第六章 投标文件格式')
                doc.add_paragraph('一、商务应答函')
                if not side:
                    doc.add_paragraph('应答人名称：（盖单位公章）')
                    doc.add_paragraph('我方承诺遵守招标文件的全部要求，并按期提交完整应答文件。')
                else:
                    img = BytesIO()
                    Image.new('RGB', (12, 12), 'white').save(img, 'PNG')
                    doc.add_picture(img)
                doc.add_paragraph('二、其他说明')
                doc.add_paragraph('我方确认遵守本项目约定的全部条款，按期交付合同约定的全部产品并提供相关服务。')
                path = Path(tmp) / f'{side}.docx'
                doc.save(path)
                paths.append(path)
            result = json.loads(json.dumps(word.analyze_pair(*paths)))
            sec = result['sections'][0]
            self.assertEqual(sec['status'], 'review')
            self.assertEqual([f['rule_id'] for f in sec['findings'] if f['severity'] == 'critical'], [])
            self.assertIn('BID_SECTION_IMAGE_ONLY', [f['rule_id'] for f in sec['findings']])
