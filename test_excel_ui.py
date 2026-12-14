import unittest
from types import SimpleNamespace
from unittest.mock import patch
from csv_matrix_editor import CsvEditorApp, ROW_HEADER_WIDTH as RH, HEADER_HEIGHT as HH, ROW_HEIGHT as H

class ExcelUITests(unittest.TestCase):
    def setUp(self):
        self.a=CsvEditorApp(); self.a.geometry('1100x700'); self.a.update()
        self.a.db.import_matrix_rows([[str(i+1),f'=A{i+1}*2','',str(i)] for i in range(50)],['Torque','Formula','Target','RPM'])
        self.a.goto_cell(0,0); self.a.refresh_page(); self.a.update()
    def tearDown(self):
        self.a.store_tab()
        for state in self.a._tabs.values(): state['db'].close()
        self.a.destroy()
    def event(self,x,y,state=0): return SimpleNamespace(x=x,y=y,state=state,x_root=x,y_root=y)
    def test_headers_resize_drag(self):
        a=self.a; g=a.grid
        g.on_click(self.event(RH+10,5)); self.assertEqual(a.normalized_selection(),(0,0,49,0))
        g.on_click(self.event(RH+a.column_width(0)+10,5,1)); self.assertEqual(a.normalized_selection(),(0,0,49,1))
        g.on_click(self.event(10,HH+2)); g.on_drag(self.event(10,HH+H*3+5)); g.release_drag(self.event(10,HH+H*3+5)); self.assertEqual(a.normalized_selection(),(0,0,3,3))
        edge=RH+a.column_width(0); old=a.column_width(0); g.on_click(self.event(edge,5)); g.on_drag(self.event(edge+45,5)); g.release_drag(self.event(edge+45,5)); self.assertEqual(a.column_width(0),old+45)
        g.on_double_click(self.event(RH+a.column_width(0),5)); self.assertLess(a.column_width(0),old+45)
        g.on_click(self.event(5,5)); self.assertEqual(a.selection_cell_count(),200)
    def test_fill_pattern_and_paste(self):
        a=self.a; a.fill_pattern((0,1,0,1),(0,1,5,1)); self.assertEqual(a.raw_cell_by_position(5,1),'=A6*2'); a.undo()
        a.goto_cell(0,1); a.copy_selection(); a.replace_rect(0,0,[['123']]); a.goto_cell(0,2); a.paste_special('values'); self.assertEqual(float(a.raw_cell_by_position(0,2)),2)
        a.goto_cell(0,0); a.sel_end=(1,1); a.copy_selection(); a.goto_cell(3,2); a.paste_special('all',True)
        self.assertEqual(a.raw_cell_by_position(3,2),'123'); self.assertEqual(a.raw_cell_by_position(4,2),'=B5*2')
        a.goto_cell(0,0); a.sel_end=(0,1); a.copy_selection(); a.goto_cell(8,2); a.paste_special('formulas'); self.assertEqual(a.raw_cell_by_position(8,2),''); self.assertEqual(a.raw_cell_by_position(8,3),'=C9*2')
    def test_hide_and_tabs(self):
        a=self.a; old=a.db; a.goto_cell(1,0); a.sel_end=(3,0); a.hide_selection('row'); self.assertEqual(a.view_row_count(),47); self.assertTrue(all(r[3] not in (1,2,3) for r in a.page_rows)); self.assertEqual(a.raw_cell_by_position(2,0),'3'); a.unhide('row'); self.assertEqual(a.view_row_count(),50)
        a.goto_cell(0,1); a.hide_selection('col'); self.assertEqual(a.column_width(1),0); self.assertNotIn(1,a.grid.visible_columns()); self.assertEqual(a.raw_cell_by_position(0,1),'=A1*2'); a.unhide('col'); self.assertGreater(a.column_width(1),0)
        a.replace_rect(0,0,[['original']]); oldtab=a._tab; a.new_sheet(); new=a.db; self.assertIsNot(old,new); a.replace_rect(0,0,[['new']]); a.notebook.select(oldtab); a.switch_sheet(); self.assertIs(a.db,old); self.assertEqual(a.raw_cell_by_position(0,0),'original'); a.undo(); self.assertEqual(a.raw_cell_by_position(0,0),'1')
        newtab=next(t for t in a.notebook.tabs() if t!=oldtab); a.notebook.select(newtab); a.switch_sheet(); self.assertEqual(a.raw_cell_by_position(0,0),'new'); a.undo(); self.assertEqual(a.raw_cell_by_position(0,0),'')
    def test_structure_and_context(self):
        a=self.a; a.replace_rect(0,2,[['=SUM(A1:A5)']]); a.goto_cell(1,0)
        with patch('tkinter.messagebox.askyesno',return_value=True):
            a.edit_structure_span('row',1,2,'insert'); self.assertEqual(a.raw_cell_by_position(0,2),'=SUM(A1:A7)'); self.assertEqual(a.db.row_count(),52); a.undo(); self.assertEqual(a.db.row_count(),50)
            a.edit_structure_span('row',1,2,'delete'); self.assertEqual(a.raw_cell_by_position(0,2),'=SUM(A1:A3)'); a.undo()
            a.edit_structure_span('col',0,2,'insert'); self.assertEqual(a.raw_cell_by_position(0,3),'=C1*2'); a.undo()
        a.goto_cell(0,0); a.sel_end=(2,0)
        menus=[]
        class Menu:
            def __init__(self,*args,**kw): self.entries={}; menus.append(self)
            def add_command(self,label,command,state='normal'): self.entries[label]=(command,state)
            def add_separator(self): pass
            def tk_popup(self,*args): pass
            def grab_release(self): pass
            def destroy(self): pass
        with patch('tkinter.Menu',Menu): a.grid.on_context_menu(self.event(10,HH+H+5))
        self.assertIn('Delete rows 1–3',menus[-1].entries); self.assertIn('Paste Special…',menus[-1].entries)
        with patch('tkinter.messagebox.askyesno',return_value=True): menus[-1].entries['Delete rows 1–3'][0]()
        self.assertEqual(a.db.row_count(),47); a.undo(); self.assertEqual(a.db.row_count(),50)
    def test_fill_handle_and_scroll(self):
        a=self.a; a.goto_cell(0,1); g=a.grid; self.assertIsNotNone(g._handle)
        x,y=g._handle; g.on_click(self.event(x-g.canvas.canvasx(0)-1,y-g.canvas.canvasy(0)-1)); self.assertEqual(g._mode,'fill'); g.on_drag(self.event(RH+a.column_width(0)+20,HH+H*4+5)); g.release_drag(self.event(RH+a.column_width(0)+20,HH+H*4+5)); self.assertEqual(a.normalized_selection(),(0,1,4,1))
        a.goto_cell(0,0); g.on_click(self.event(10,HH+5)); g._drag_event=(10,g.canvas.winfo_height()+10); g.drag_tick(); g.stop_drag(); self.assertGreater(a.page_offset,0); self.assertGreater(a.normalized_selection()[2],0)
    def test_disjoint(self):
        a=self.a; g=a.grid; g.on_click(self.event(10,HH+H+5)); g.on_click(self.event(10,HH+H*3+5,4)); self.assertEqual(a.selection_cell_count(),8); self.assertEqual(len(a.multi_ranges),2)
        with patch('tkinter.messagebox.askyesno',return_value=True): a.delete_disjoint('row')
        self.assertEqual(a.db.row_count(),48); self.assertEqual(a.raw_cell_by_position(1,0),'3'); self.assertEqual(a.raw_cell_by_position(2,0),'5'); a.undo(); self.assertEqual(a.db.row_count(),50)
        a.goto_cell(0,0); g.on_click(self.event(RH+10,HH+H*2+5,4)); self.assertEqual(a.selection_cell_count(),2)
        with patch('tkinter.messagebox.askyesno',return_value=True): a.clear_selection()
        self.assertEqual(a.raw_cell_by_position(0,0),''); self.assertEqual(a.raw_cell_by_position(1,0),'2'); self.assertEqual(a.raw_cell_by_position(2,0),''); a.undo(); self.assertEqual(a.raw_cell_by_position(0,0),'1'); self.assertEqual(a.raw_cell_by_position(2,0),'3')
        a.goto_cell(0,0); g.on_click(self.event(RH+10,5)); g.on_click(self.event(RH+2*a.column_width(0)+10,5,4)); self.assertEqual(a.selection_cell_count(),100)
        with patch('tkinter.messagebox.askyesno',return_value=True): a.delete_disjoint('col')
        self.assertEqual(a.db.headers,['Formula','RPM']); self.assertEqual(a.raw_cell_by_position(0,0),'=#REF!*2'); a.undo(); self.assertEqual(len(a.db.headers),4)
if __name__=='__main__': unittest.main()
