import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from csv_matrix_editor import CsvEditorApp, FormulaError, shift_formula_refs

class RefTests(unittest.TestCase):
    def setUp(self):
        self.a=CsvEditorApp();self.a.update();self.a.db.import_matrix_rows([['2','3'],['4','5']],['X','Y']);self.a.refresh_page();self.a.sheet_names[self.a._tab]='Run 1';self.first=self.a._tab
    def tearDown(self):
        self.a.store_tab()
        for x in self.a._tabs.values():x['db'].close()
        self.a.destroy()
    def second(self):
        self.a.new_sheet();self.a.sheet_names[self.a._tab]='Results';self.a.db.import_matrix_rows([['7','8'],['9','10']],['X','Y']);self.a.refresh_page()
    def test_refs_names_and_persistence(self):
        a=self.a;a.define_name('Torque',(0,0,1,0));self.second()
        self.assertEqual(a.evaluate_formula("=SUM('Run 1'!A1:B2)+SUM(@Torque)+A1"),27)
        self.assertEqual(a.evaluate_formula("='Run 1'!$A$1+1e-3"),2.001)
        self.assertEqual(shift_formula_refs("='Run 1'!$A1+SUM(@Torque)+A1:B$2",1,1),"='Run 1'!$A2+SUM(@Torque)+B2:C$2")
        a.replace_rect(0,1,[["=SUM(@Torque)"]]);self.assertEqual(a.evaluate_formula(a.raw_cell_by_position(0,1)),6)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.lcwb';a.workbook_path=str(p);self.assertTrue(a.save_workbook());self.assertTrue(a.load_workbook(p,confirm=False));t=a.notebook.tabs()[1];a.notebook.select(t);a.switch_sheet();self.assertEqual(a.evaluate_formula(a.raw_cell_by_position(0,1)),6)
    def test_cycle_and_guard(self):
        a=self.a;self.second();a.replace_rect(0,0,[["='Run 1'!A1"]]);a.notebook.select(self.first);a.switch_sheet();a.replace_rect(0,0,[["=Results!A1"]]);
        with self.assertRaises(FormulaError):a.evaluate_formula(a.raw_cell_by_position(0,0),{(0,0)})
        with self.assertRaises(FormulaError):a.evaluate_formula('=Missing!A1')
        with patch('tkinter.messagebox.showinfo'):
            a.edit_structure_span('row',0,1,'delete');self.assertEqual(a.db.row_count(),2)
        a.undo();self.assertEqual(a.raw_cell_by_position(0,0),'2')
    def test_negative_reference_and_bounds(self):
        a=self.a;a.replace_rect(0,0,[['-2']]);self.assertEqual(a.evaluate_formula('=A1**2'),4)
        with self.assertRaises(FormulaError):a.evaluate_formula("='Run 1'!A999")
        with self.assertRaises(FormulaError):a.evaluate_formula('=SUM(A1:A100001)')
