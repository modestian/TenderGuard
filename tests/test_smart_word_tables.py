from pathlib import Path
import sys, tempfile, unittest
from docx import Document

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import smart_word_compare as sw


def build_doc(path, fill=False, tamper=None, cleared=False, merged=False):
    doc = Document()
    doc.add_paragraph('第三章 投标文件格式')
    doc.add_paragraph('一、评标索引表')
    t = doc.add_table(rows=3, cols=4)
    vals = [
        ['序号', '审查因素', '响应页码', '备注'],
        ['1', '投标人资质', '', ''],
        ['2', '投标有效期', '/', '见投标函'],
    ]
    if fill:
        vals[1][2] = '详见第9~11页'
        vals[1][3] = '上海某通信技术股份有限公司'
    for i, row in enumerate(vals):
        for j, v in enumerate(row):
            t.cell(i, j).text = v
    if merged:
        t.cell(0, 2).merge(t.cell(0, 3))
    if tamper:
        r, c, v = tamper
        t.cell(r, c).text = v
    if cleared:
        t.cell(2, 2).text = ''
    doc.add_paragraph('二、投标函')
    doc.add_paragraph('致：招标人')
    doc.save(path)


class SmartWordTableTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.tpl = self.dir / 'template.docx'
        build_doc(self.tpl)

    def tearDown(self):
        self.tmp.cleanup()

    def analyze(self, bid):
        return sw.analyze_pair(str(self.tpl), str(bid))

    def table_rows(self, result):
        return [r for r in result['sections'][0]['rows'] if r.get('type') == 'table_row']

    def test_blank_template_cells_filled_are_fill_not_critical(self):
        bid = self.dir / 'filled.docx'
        build_doc(bid, fill=True)
        r = self.analyze(bid)
        self.assertEqual(r['status'], 'no_configured_rule_violation', r['findings'])
        self.assertEqual(r['summary']['fill_count'], 2)
        rows = self.table_rows(r)
        self.assertEqual(len(rows), 3)
        row2 = rows[1]
        self.assertEqual(row2['status'], 'filled')
        self.assertEqual(len(row2['t_cells']), 4)
        self.assertEqual(len(row2['b_cells']), 4)
        self.assertEqual(row2['t_cells'][2]['kind'], 'fill')
        self.assertEqual(row2['b_cells'][2]['kind'], 'fill')
        self.assertEqual(row2['b_cells'][2]['value'], '详见第9~11页')

    def test_only_changed_fixed_cell_is_flagged_critical(self):
        bid = self.dir / 'tampered.docx'
        build_doc(bid, fill=True, tamper=(2, 2, '被改动的固定内容'))
        r = self.analyze(bid)
        self.assertEqual(r['status'], 'critical')
        ids = [f['rule_id'] for f in r['findings']]
        self.assertEqual(ids.count('TABLE_FIXED_CELL_CHANGED'), 1)
        self.assertTrue(any(f.get('row') == 3 and 'col:3' in str(f.get('location')) for f in r['findings']))
        rows = self.table_rows(r)
        bad_row = rows[2]
        self.assertEqual(bad_row['status'], 'critical')
        kinds = [c['kind'] for c in bad_row['b_cells']]
        self.assertEqual(kinds, ['fixed', 'fixed', 'bad', 'fixed'])

    def test_cleared_fixed_cell_is_critical(self):
        bid = self.dir / 'cleared.docx'
        build_doc(bid, cleared=True)
        r = self.analyze(bid)
        self.assertEqual(r['status'], 'critical')
        self.assertIn('TABLE_FIXED_CELL_CLEARED', [f['rule_id'] for f in r['findings']])

    def test_merged_cell_span_preserved(self):
        tpl = self.dir / 'merged_tpl.docx'
        bid = self.dir / 'merged_bid.docx'
        build_doc(tpl, merged=True)
        build_doc(bid, merged=True)
        r = sw.analyze_pair(str(tpl), str(bid))
        rows = [row for row in r['sections'][0]['rows'] if row.get('type') == 'table_row']
        spans = [(c['col'], c['span']) for c in rows[0]['t_cells']]
        self.assertEqual(spans, [(1, 1), (2, 1), (3, 2)])
        self.assertTrue(rows[0]['col_weights'])

    def test_filled_merged_cells_and_extra_rows_still_match_table(self):
        tpl = self.dir / 'merged_fill_tpl.docx'
        bid = self.dir / 'merged_fill_bid.docx'

        def make(path, candidate):
            doc = Document()
            doc.add_paragraph('第三章 投标文件格式')
            doc.add_paragraph('一、投标人控股情况申报表')
            t = doc.add_table(rows=4, cols=5)
            first = '应答人名称' if candidate else '投标人名称'
            label = '对应应答人出资/控股的企业名称' if candidate else '对应投标人出资/控股的企业名称'
            t.cell(0, 0).text = first
            merged0 = t.cell(0, 1).merge(t.cell(0, 4))
            t.cell(1, 0).text = label
            merged1 = t.cell(1, 1).merge(t.cell(1, 2))
            t.cell(1, 3).text = '出资比例（%）'
            t.cell(2, 0).text = label
            t.cell(2, 1).text = '企业名称B'
            t.cell(2, 3).text = '出资比例（%）'
            t.cell(3, 0).text = '备注：'
            merged3 = t.cell(3, 0).merge(t.cell(3, 4))
            if candidate:
                merged0.text = '上海某通信技术股份有限公司'
                merged1.text = '上海某通信技术股份有限公司'
                t.cell(1, 4).text = '100%'
                t.cell(2, 2).text = '第二家企业'
                t.cell(2, 4).text = '50%'
                merged3.text = '备注：无'
            else:
                merged0.text = ''
                merged1.text = ''
                merged3.text = '备注：'
            doc.add_paragraph('二、投标函')
            doc.add_paragraph('致：招标人')
            doc.save(path)

        make(tpl, False)
        make(bid, True)
        r = sw.analyze_pair(str(tpl), str(bid))
        sec = r['sections'][0]
        types = {row.get('type') for row in sec['rows']}
        self.assertEqual(types, {'table_row'}, sec['rows'])
        self.assertFalse(any(f['rule_id'] == 'TABLE_FIXED_CELL_CHANGED' for f in sec['findings']), sec['findings'])
        row0 = next(row for row in sec['rows'] if row['row'] == 1 and row['t_cells'])
        self.assertEqual(row0['t_cells'][0]['kind'], 'fixed')
        self.assertEqual(row0['b_cells'][0]['kind'], 'fixed')
        self.assertEqual(row0['b_cells'][1]['kind'], 'fill')
        self.assertEqual(row0['b_cells'][1]['value'], '上海某通信技术股份有限公司')


if __name__ == '__main__':
    unittest.main(verbosity=2)
