import unittest
from types import SimpleNamespace
from unittest.mock import patch
from csv_matrix_editor import CsvEditorApp, HEADER_HEIGHT, ROW_HEIGHT, ROW_HEADER_WIDTH

class ContextMenuTest(unittest.TestCase):
    def test_context_targets_and_structural_history(self):
        app = CsvEditorApp()
        try:
            app.geometry("1000x700")
            app.update()
            app.db.import_matrix_rows([["10","=A1*2"],["20","=A2*2"]], ["Torque","Formula"])
            app.active_row = 0
            app.active_col = 0
            app.sel_anchor = app.sel_end = (0,0)
            app.refresh_page()
            app.update()
            menus = []
            class FakeMenu:
                def __init__(self,*a,**kw): self.commands = {}; menus.append(self)
                def add_command(self,label,command,state="normal"): self.commands[label]=(command,state)
                def add_separator(self): pass
                def tk_popup(self,*a): pass
                def grab_release(self): pass
                def destroy(self): pass
            def click(x,y):
                with patch("csv_matrix_editor.tk.Menu",FakeMenu):
                    app.grid.on_context_menu(SimpleNamespace(x=x,y=y,x_root=x,y_root=y))
                return menus[-1].commands
            row = click(10,HEADER_HEIGHT+ROW_HEIGHT+5)
            self.assertEqual(app.active_row,1)
            self.assertNotIn("Delete column A",row)
            row["Insert row above 2"][0]()
            self.assertEqual(app.db.row_count(),3)
            self.assertEqual(app.raw_cell_by_position(2,1),"=A3*2")
            app.undo()
            self.assertEqual(app.raw_cell_by_position(1,1),"=A2*2")
            col = click(ROW_HEADER_WIDTH+5,5)
            self.assertNotIn("Delete row 1",col)
            with patch("csv_matrix_editor.simpledialog.askstring",return_value="New"):
                col["Insert column left of A"][0]()
            self.assertEqual(app.db.headers,["New","Torque","Formula"])
            self.assertEqual(app.raw_cell_by_position(0,2),"=B1*2")
            app.undo()
            self.assertEqual(app.db.headers,["Torque","Formula"])
            cell = click(ROW_HEADER_WIDTH+5,HEADER_HEIGHT+5)
            self.assertIn("Delete row 1",cell)
            self.assertIn("Delete column A",cell)
            cell["Delete row 1"][0]()
            self.assertEqual(app.db.row_count(),1)
            app.undo()
            self.assertEqual(app.db.row_count(),2)
            app.filter_spec={"col":0,"op":"equals","value":"20","case":False}
            app.page_offset=0
            app.refresh_page()
            filtered=click(10,HEADER_HEIGHT+5)
            self.assertEqual(app.active_row,1)
            self.assertEqual(filtered["Delete row 2"][1],"disabled")
        finally:
            app.db.close()
            app.destroy()

if __name__ == "__main__":
    unittest.main()
