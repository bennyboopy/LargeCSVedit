import unittest, time, tempfile, tkinter as tk
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch
try:
    import numpy as np
    import matplotlib
    AVAILABLE=True
except ImportError:AVAILABLE=False
from csv_matrix_editor import CsvEditorApp
from chart_ui import open_chart, ChartWindow
from chart_tools import rectangular_grid

@unittest.skipUnless(AVAILABLE,'numpy/matplotlib optional')
class ChartUITest(unittest.TestCase):
    def test_dialog_link_zoom_events_export_and_independent_snapshot(self):
        app=CsvEditorApp();app.update()
        try:
            app.db.import_matrix_rows([(i,i*i,i+50) for i in range(30)],['Time','Torque','RPM']);app.refresh_page();app.goto_cell(0,1)
            w=open_chart(app);app.update()
            def descendants(parent):
                for item in parent.winfo_children():yield item;yield from descendants(item)
            widgets=list(descendants(w));combos=[i for i in widgets if isinstance(i,ttk.Combobox)];combos[1].set('1: Time')
            lists=[i for i in widgets if isinstance(i,tk.Listbox)];lists[1].selection_set(2)
            buttons={i.cget('text'):i for i in widgets if isinstance(i,ttk.Button)};buttons['Create chart'].invoke()
            deadline=time.monotonic()+15
            while getattr(app,'last_chart',None) is None and time.monotonic()<deadline:app.update();time.sleep(.05)
            a=app.last_chart;self.assertIsNotNone(a.right);self.assertEqual(a.data.shape,(3,30));a.group.set('Test')
            b=ChartWindow(app,a.data,a.labels,1,'Line',2,'Other','Time','Y','','Test')
            a.ax.set_xlim(3,12);app.update();self.assertEqual(b.ax.get_xlim(),(3,12))
            a.set_cursor(5.1);app.chart_hub.broadcast(a,'cursor',5.1);self.assertIn('base row 6',b.status.get())
            a.mark_event(6,'Shift');self.assertEqual(len(a.markers),1);a.clear_events();self.assertEqual(len(a.markers),0)
            app.db.update_cell_by_display_index(5,1,'999');self.assertEqual(a.data[1,5],25)
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/'test.png';q=Path(d)/'test.csv'
                with patch('chart_ui.filedialog.asksaveasfilename',return_value=str(p)):a.export_figure()
                with patch('chart_ui.filedialog.asksaveasfilename',return_value=str(q)):a.export_csv()
                self.assertTrue(p.read_bytes().startswith(b'\x89PNG'));self.assertEqual(len(q.read_text().splitlines()),31)
            b.close();a.close();app.update();self.assertEqual(len(app.chart_hub.windows),0)
        finally:
            app.store_tab()
            for state in app._tabs.values():state['db'].close()
            app.destroy()
    def test_grid_render(self):
        app=CsvEditorApp();app.update()
        try:
            data=np.array([[0,1,0,1],[0,0,1,1],[2,3,4,5]],dtype=float)
            for mode in ['3D surface','Contour']:
                p=ChartWindow(app,data,['X','Y','Z'],1,mode,1,mode,'','','',grid=rectangular_grid(*data));app.update();self.assertTrue(p.ax.collections);p.close();app.update()
        finally:app.db.close();app.destroy()

if __name__=='__main__':unittest.main()
