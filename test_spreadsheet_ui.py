import unittest,tempfile
from pathlib import Path
from csv_matrix_editor import CsvEditorApp

class SpreadsheetUITests(unittest.TestCase):
    def test_filters_styles_and_workbook(self):
        a=CsvEditorApp();a.update()
        try:
            a.db.import_matrix_rows([['1.1234','A','=A1*2'],['2.4567','B','=A2*2'],['3.1','A','=A3*2']],['Torque','Gear','Formula']);a.refresh_page();a.goto_cell(0,0)
            a.apply_criteria([dict(col=0,op='>=',value='2'),dict(col=1,op='selected',values=['A'])]);self.assertEqual(a.view_row_count(),1);self.assertEqual(a.active_row,2)
            a.apply_criteria([dict(col=0,op='>',value='10')]);self.assertEqual(a.view_row_count(),0);self.assertIsNone(a.active_row)
            a.apply_criteria([]);self.assertEqual(a.view_row_count(),3)
            a.set_column_style(0,dict(mode='fixed',precision=2,op='>',value='2',color='yellow'));a.set_column_style(2,dict(mode='fixed',precision=1));a.freeze_cols=1;a.refresh_page()
            self.assertEqual(a.raw_cell_by_position(0,0),'1.1234');self.assertEqual(a.cell_presentation('2.4567',0),('2.46','#fff2c6'))
            self.assertEqual(a.display_value('=A1*2',0,2),'2.2468');self.assertEqual(a.cell_presentation(a.display_value('=A1*2',0,2),2),('2.2','white'))
            fills=[a.grid.canvas.itemcget(i,'fill') for i in a.grid.canvas.find_all() if a.grid.canvas.type(i)=='rectangle'];self.assertIn('#fff2c6',fills)
            with tempfile.TemporaryDirectory() as d:
                a.workbook_path=str(Path(d)/'format.lcwb');self.assertTrue(a.save_workbook());self.assertTrue(a.load_workbook(a.workbook_path,confirm=False));self.assertEqual(a.cell_presentation('2.4567',0),('2.46','#fff2c6'))
                a.duplicate_sheet();self.assertEqual(a.cell_presentation('2.4567',0),('2.46','#fff2c6'));a.clear_formats();self.assertEqual(a.cell_presentation('2.4567',0),('2.4567','white'))
                a.notebook.select(a.notebook.tabs()[0]);a.switch_sheet();self.assertEqual(a.cell_presentation('2.4567',0),('2.46','#fff2c6'))
        finally:
            a.store_tab()
            for state in a._tabs.values():state['db'].close()
            a.destroy()
    def test_series_undo_and_formula(self):
        a=CsvEditorApp();a.update()
        try:
            a.db.import_matrix_rows([['0.1','1','2','',''],['0.2','','','',''],['','','','',''],['','','','','']],['A','B','C','D','E']);a.refresh_page();a.goto_cell(0,0)
            a.fill_pattern((0,0,1,0),(0,0,3,0));self.assertEqual(a.raw_cell_by_position(3,0),'0.4');a.undo();self.assertEqual(a.raw_cell_by_position(3,0),'')
            a.fill_pattern((0,1,0,2),(0,1,0,4));self.assertEqual(a.raw_cell_by_position(0,4),'4');a.undo()
            a.replace_rect(0,1,[['=A1*2']]);a.fill_pattern((0,1,0,1),(0,1,3,1));self.assertEqual(a.raw_cell_by_position(3,1),'=A4*2')
        finally:
            a.store_tab()
            for state in a._tabs.values():state['db'].close()
            a.destroy()
if __name__=='__main__':unittest.main()
