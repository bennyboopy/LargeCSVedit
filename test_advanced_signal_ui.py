import time, unittest, tempfile, csv
from pathlib import Path
from unittest.mock import patch
import tkinter as tk
from tkinter import ttk
try:
    import numpy as np
    import scipy
    AVAILABLE=True
except ImportError:AVAILABLE=False
from csv_matrix_editor import CsvEditorApp
from advanced_signal_ui import open_tool

@unittest.skipUnless(AVAILABLE,'numpy/scipy optional')
class AdvancedUITest(unittest.TestCase):
    def test_spectrogram_dialog_and_export(self):
        app=CsvEditorApp()
        try:
            fs=1024; t=np.arange(4096)/fs; y=3*np.sin(2*np.pi*64*t)
            app.db.import_matrix_rows(zip(t,y,np.full_like(y,1200)),['Time','Torque','RPM']);app.active_row=0;app.active_col=1
            app.sel_anchor=app.sel_end=(0,1);app.refresh_page();app.update()
            dlg=open_tool(app);app.update()
            def descendants(w):
                for item in w.winfo_children():
                    yield item;yield from descendants(item)
            combos=[i for i in descendants(dlg) if isinstance(i,ttk.Combobox)]
            combos[0].set('STFT spectrogram');combos[0].event_generate('<<ComboboxSelected>>');combos[3].set('1: Time')
            buttons={i.cget('text'):i for i in descendants(dlg) if isinstance(i,ttk.Button)}
            buttons['Run'].invoke();until=time.monotonic()+12
            while str(buttons['Export CSV'].cget('state'))=='disabled' and time.monotonic()<until:
                app.update();time.sleep(.02)
            self.assertEqual(str(buttons['Export CSV'].cget('state')),'normal',[(i.cget('text'),i.cget('textvariable')) for i in descendants(dlg) if isinstance(i,ttk.Label)]) 
            canv=next(i for i in descendants(dlg) if isinstance(i,tk.Canvas));self.assertTrue(any(canv.type(i)=='image' for i in canv.find_all()))
            with tempfile.TemporaryDirectory() as d:
                path=Path(d)/'spectrogram.csv'
                with patch('advanced_signal_ui.filedialog.asksaveasfilename',return_value=str(path)):buttons['Export CSV'].invoke()
                with path.open() as f:
                    reader=csv.reader(f);self.assertEqual(next(reader),['Window center time (s)','Frequency (Hz)','Peak amplitude']); rows=list(reader)
                self.assertEqual(len(rows),513*7)
            buttons['Close'].invoke();app.update();self.assertEqual(app.db.row_count(),4096)
        finally:
            app.db.close();app.destroy()

if __name__=='__main__':unittest.main()
