import unittest
from unittest.mock import patch
from csv_matrix_editor import CsvEditorApp
from disk_history import DiskHistory

class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.app=CsvEditorApp(); self.app.update()
        self.app.db.import_matrix_rows(([str(i),f'=A{i+1}'] for i in range(10)),['Torque','Formula'])
        self.app.active_row=0; self.app.sel_anchor=self.app.sel_end=(0,0); self.app.refresh_page()
    def tearDown(self):
        self.app.db.close(); self.app.destroy()
    def test_structure_and_branch(self):
        a=self.app; d=a.db
        original=d.get_rect(0,0,9,1)
        a.goto_cell(3,0); a.add_row(); self.assertEqual(d.row_count(),11); self.assertTrue(d.dense_keys)
        a.undo(); self.assertEqual(d.get_rect(0,0,9,1),original); self.assertTrue(d.dense_keys)
        a.redo(); self.assertEqual(d.row_count(),11); self.assertTrue(d.dense_keys)
        a.undo(); a.goto_cell(2,0); a.delete_row(); self.assertEqual(d.row_count(),9); self.assertTrue(d.dense_keys)
        a.undo(); self.assertEqual(d.get_rect(0,0,9,1),original)
        with patch('csv_matrix_editor.messagebox.askyesno',return_value=True): a.delete_column()
        self.assertEqual(d.headers,['Formula']); a.undo(); self.assertEqual(d.headers,['Torque','Formula']); self.assertEqual(d.get_rect(0,0,9,1),original)
        a.replace_rect(12,3,[['new']]); self.assertEqual(d.row_count(),13); self.assertEqual(len(d.headers),4)
        a.undo(); self.assertEqual(d.row_count(),10); self.assertEqual(len(d.headers),2)
        a.redo(); self.assertEqual(d.get_rect(12,3,12,3),[['new']]); a.undo()
        a.replace_rect(0,0,[['99']]); a.redo(); self.assertEqual(d.row_count(),10); self.assertEqual(d.get_rect(0,0,0,0),[['99']])
        with patch('csv_matrix_editor.messagebox.askyesno',return_value=True): a.sort_active_column(True)
        self.assertTrue(d.dense_keys); a.undo(); self.assertEqual(d.get_rect(0,0,0,0),[['99']])
    def test_bulk_and_clipboard(self):
        a=self.app; d=a.db
        d.import_matrix_rows(([str(i), '=A1*2' if i==0 else 'old'] for i in range(120001)),['Torque','Formula'])
        a.goto_cell(0,1); a.select_entire_column()
        with patch('csv_matrix_editor.messagebox.askyesno',return_value=True): a.fill_down()
        self.assertEqual(d.get_rect(120000,1,120000,1),[['=A120001*2']]); a.undo(); self.assertEqual(d.get_rect(120000,1,120000,1),[['old']]); a.redo(); self.assertEqual(d.get_rect(120000,1,120000,1),[['=A120001*2']])
        a.goto_cell(0,0); a.select_entire_column(); self.assertTrue(a.copy_selection()); a.goto_cell(0,1); a.paste_selection(); self.assertEqual(d.get_rect(120000,1,120000,1),[['120000']]); a.undo(); self.assertEqual(d.get_rect(120000,1,120000,1),[['=A120001*2']])
    def test_rollback(self):
        d=self.app.db; h=DiskHistory(d)
        def fail():
            d.set_rect(0,0,[['bad']]); d.ensure_dimensions(20,5); raise ValueError('test')
        with self.assertRaises(ValueError): h.run('failure',fail)
        self.assertEqual(d.row_count(),10); self.assertEqual(d.headers,['Torque','Formula']); self.assertEqual(d.get_rect(0,0,0,0),[['0']]); self.assertIsNone(h.step())

if __name__=='__main__': unittest.main()
