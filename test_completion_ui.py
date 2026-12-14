import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from csv_matrix_editor import CsvEditorApp, HEADER_HEIGHT, ROW_HEIGHT, ROW_HEADER_WIDTH
from validation_tools import audit, accepts, normalize_rule

class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.a=CsvEditorApp();self.a.geometry('1000x650');self.a.update();self.a.db.import_matrix_rows(([i,'1'] for i in range(200)),['Torque','Gear']);self.a.refresh_page();self.a.update()
    def tearDown(self):
        self.a.store_tab()
        for state in self.a._tabs.values():state['db'].close()
        self.a.destroy()
    def test_frozen_rows_and_navigation(self):
        a=self.a;a.set_frozen_rows(3);a.freeze_cols=1;a.goto_cell(150,1);a.update()
        self.assertEqual([x[3] for x in a.page_rows[:3]],[0,1,2]);self.assertIn(150,[x[3] for x in a.page_rows]);self.assertLess(len(a.page_rows),50)
        offset=a.page_offset;a.goto_cell(1,0);self.assertEqual(a.page_offset,offset)
        self.assertEqual(a.grid.coords_to_cell(SimpleNamespace(x=ROW_HEADER_WIDTH+4,y=HEADER_HEIGHT+ROW_HEIGHT+4)),(1,0))
        a.grid.queue_offset(99);a.grid.after_cancel(a.grid._scroll_job);a.grid.flush_offset();self.assertEqual(a.page_rows[3][3],99)
        a.replace_rect(1,0,[['555']]);self.assertEqual(a.page_rows[1][2][0],'555');a.undo();self.assertEqual(a.raw_cell_by_position(1,0),'1')
        a.apply_criteria([{'col':0,'op':'>','value':'195'}]);self.assertEqual(a.effective_frozen_rows(),0);self.assertEqual([x[3] for x in a.page_rows],[196,197,198,199]);a.apply_criteria([]);self.assertEqual(a.effective_frozen_rows(),3)
        a.page_size_combo.set('100');a.change_page_size();self.assertEqual(a.effective_frozen_rows(),0);a.page_size_combo.set('All rows');a.change_page_size();self.assertEqual(a.effective_frozen_rows(),3)
    def test_validation_rollback_audit_and_history(self):
        a=self.a;a.set_validation_rule(1,{'mode':'integer','low':1,'high':6,'allow_blank':False});a.replace_rect(0,1,[['3']]);self.assertEqual(a.raw_cell_by_position(0,1),'3')
        with patch('tkinter.messagebox.showerror') as error:
            a.replace_rect(0,1,[['4'],['7']]);error.assert_called_once();self.assertEqual(a.raw_cell_by_position(0,1),'3');self.assertEqual(a.raw_cell_by_position(1,1),'1')
        with patch('tkinter.messagebox.showerror') as error:
            a.replace_rect(0,1,[['=2+2']]);error.assert_called_once()
        a.undo();self.assertEqual(a.raw_cell_by_position(0,1),'1');a.redo();self.assertEqual(a.raw_cell_by_position(0,1),'3')
        a.set_validation_rule(0,{'mode':'number','low':10,'high':199});self.assertEqual(audit(a.db)[0],10)
        with patch('tkinter.messagebox.showinfo'):
            self.assertFalse(a.structural_edit_allowed())
        with tempfile.TemporaryDirectory() as d:
            a.set_frozen_rows(2);a.workbook_path=str(Path(d)/'test.lcwb');self.assertTrue(a.save_workbook());self.assertTrue(a.load_workbook(a.workbook_path,confirm=False));self.assertEqual(a.db.frozen_rows,2);self.assertEqual(audit(a.db)[0],10)
            a.duplicate_sheet();self.assertEqual(a.db.frozen_rows,2);self.assertEqual(audit(a.db)[0],10)
            with patch('tkinter.messagebox.showerror') as error:
                a.replace_rect(12,0,[['9']]);error.assert_called_once();self.assertEqual(a.raw_cell_by_position(12,0),'12')
    def test_persist_filters_and_freeze_panes(self):
        a=self.a;a.goto_cell(2,1);a.freeze_at_active();self.assertEqual(a.freeze_cols,1);self.assertEqual(a.db.frozen_rows,2)
        a.apply_criteria([{'col':0,'op':'>','value':'195'}]);self.assertEqual(a.effective_frozen_rows(),0)
        with tempfile.TemporaryDirectory() as d:
            a.workbook_path=str(Path(d)/'filter.lcwb');self.assertTrue(a.save_workbook());self.assertTrue(a.load_workbook(a.workbook_path,confirm=False));self.assertEqual(a.view_row_count(),4);self.assertEqual(a.active_row,196);self.assertEqual(a.db.frozen_rows,2);a.apply_criteria([]);self.assertEqual(a.effective_frozen_rows(),2);a.unfreeze_panes();self.assertEqual(a.freeze_cols,0);self.assertEqual(a.db.frozen_rows,0)
    def test_rule_types(self):
        self.assertTrue(accepts('D',normalize_rule({'mode':'list','choices':['D','R']})))
        self.assertFalse(accepts('NaN',normalize_rule({'mode':'number','low':0,'high':1})))
        self.assertFalse(accepts('1.5',normalize_rule({'mode':'integer','low':0,'high':2})))
        self.assertFalse(accepts('1.00000000000000000001',normalize_rule({'mode':'integer','low':0,'high':2})))
        self.assertFalse(accepts('',normalize_rule({'mode':'integer','low':0,'high':2,'allow_blank':False})))
        self.assertTrue(accepts('abc',normalize_rule({'mode':'text length','low':1,'high':3})))

if __name__=='__main__':unittest.main()
