import tempfile, time, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
from tkinter import ttk
from csv_matrix_editor import CsvEditorApp
from durability_ui import open_durability,open_weibull

class DurabilityUI(unittest.TestCase):
    def test_analysis_and_export(self):
        app=CsvEditorApp();app.update()
        try:
            app.db.import_matrix_rows([(i,100*(-1)**i,1000+i) for i in range(5)],['time','torque','rpm']);app.refresh_page();app.goto_cell(0,1)
            w=open_durability(app);app.update()
            form=w.winfo_children()[0]
            def setval(r,c,v):
                widget=form.grid_slaves(row=r,column=c)[0]
                if isinstance(widget,ttk.Combobox):widget.set(v)
                else:widget.delete(0,'end');widget.insert(0,v)
            setval(1,1,'1: time');setval(2,1,'3: rpm');setval(4,1,'5');setval(4,3,'100');setval(5,1,'1000000')
            def buttons(parent):
                for x in parent.winfo_children():
                    if isinstance(x,ttk.Button):yield x
                    yield from buttons(x)
            controls={x.cget('text'):x for x in buttons(w)};controls['Run'].invoke()
            deadline=time.monotonic()+10
            while not hasattr(w,'durability_report') and time.monotonic()<deadline:app.update();time.sleep(.05)
            self.assertAlmostEqual(w.durability_report.tables['duty_cycle_comparison'][1][0][5],2e-6)
            with tempfile.TemporaryDirectory() as d:
                path=Path(d)/'report.zip'
                with patch('durability_ui.filedialog.asksaveasfilename',return_value=str(path)):controls['Export report ZIP'].invoke()
                with zipfile.ZipFile(path) as z:self.assertIn('equivalent_blocks.csv',z.namelist())
            controls['Close'].invoke();app.update()
            self.assertEqual(app.db.get_row_by_display_index(0)[2][1],'100')
            app.db.import_matrix_rows([[20,1],[30,1],[40,0],[45,1]],['life','flag']);app.refresh_page();app.goto_cell(0,0)
            w=open_weibull(app);app.update();form=w.winfo_children()[0];setval(1,1,'2: flag')
            controls={x.cget('text'):x for x in buttons(w)};controls['Run'].invoke();deadline=time.monotonic()+10
            while not hasattr(w,'durability_report') and time.monotonic()<deadline:app.update();time.sleep(.05)
            self.assertEqual(dict(w.durability_report.tables['weibull_fit'][1])['failures'],3);controls['Close'].invoke()
        finally:
            app.store_tab()
            for state in app._tabs.values():state['db'].close()
            app.destroy()

if __name__=='__main__':unittest.main()
