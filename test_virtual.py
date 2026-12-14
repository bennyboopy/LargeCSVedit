import unittest, tempfile, csv, time
from pathlib import Path
from unittest.mock import patch
from csv_matrix_editor import CsvEditorApp, ROW_HEIGHT, HEADER_HEIGHT

class VirtualGridTest(unittest.TestCase):
    def test_million_rows_and_menus(self):
        app=CsvEditorApp()
        try:
            app.geometry('1100x700'); app.update()
            app.db.import_matrix_rows(((i, i*2, '=A%d*2'%(i+1)) for i in range(1_100_001)),['Time','Torque','Formula'])
            app.active_row=0; app.sel_anchor=app.sel_end=(0,0)
            app.refresh_page(); app.update()
            self.assertTrue(app.virtual_mode)
            self.assertLess(len(app.page_rows),100)
            app.goto_cell(1_100_000,1); app.update()
            self.assertEqual(app.page_rows[-1][3],1_100_000)
            self.assertEqual(app.raw_cell_by_position(1_100_000,1),'2200000')
            self.assertLess(len(app.grid.canvas.find_all()),1500)
            app.grid.on_yscroll('moveto','0.5'); time.sleep(.04); app.update()
            self.assertEqual(app.page_offset,550000)
            app.goto_cell(0,2); app.select_entire_column()
            self.assertEqual(app.selection_cell_count(),1_100_001)
            with patch('csv_matrix_editor.messagebox.askyesno',return_value=True):
                app.fill_down()
            self.assertEqual(app.raw_cell_by_position(1_100_000,2),'=A1100001*2')
            app.page_size_combo.set('100'); app.change_page_size(); app.update()
            self.assertFalse(app.virtual_mode); self.assertEqual(len(app.page_rows),100)
            app.page_size_combo.set('All rows'); app.change_page_size(); app.update()
            self.assertTrue(app.virtual_mode); self.assertLess(len(app.page_rows),100)
            app.set_frozen_rows(3); app.goto_cell(1_100_000,1); app.update()
            self.assertEqual([item[3] for item in app.page_rows[:3]],[0,1,2])
            self.assertEqual(app.page_rows[-1][3],1_100_000)
            self.assertLess(len(app.page_rows),100)
            app.set_frozen_rows(0)
            app.filter_spec={'col':0,'op':'equals','value':'1100000','case':False}
            app.page_offset=0; app.refresh_page(); app.update()
            self.assertEqual(len(app.page_rows),1); self.assertEqual(app.page_rows[0][3],1_100_000)
            app.clear_filter(quiet=True)
            app.goto_cell(1_100_000,1)
            app.replace_rect(1_100_000,1,[['42']]); self.assertEqual(app.raw_cell_by_position(1_100_000,1),'42')
            app.undo(); self.assertEqual(app.raw_cell_by_position(1_100_000,1),'2200000')
            menu=app.nametowidget(app.cget('menu'))
            self.assertEqual(menu.entrycget(1,'label'),'File')
            app.db.import_matrix_rows(([i]*100 for i in range(60)),[f'C{i}' for i in range(100)])
            app.col_widths=[]; app.page_offset=0; app.active_row=0; app.active_col=0; app.sel_anchor=app.sel_end=(0,0); app.refresh_page(); app.update()
            self.assertLess(len(app.grid.visible_columns()),20)
            app.goto_cell(59,99); app.update(); self.assertIn(99,app.grid.visible_columns())
            app.db.insert_row_after_display_index(0); self.assertFalse(app.db.dense_keys); self.assertEqual(app.db.get_row_by_display_index(2)[2][0],'1')
        finally:
            app.db.close(); app.destroy()

if __name__=='__main__': unittest.main()
