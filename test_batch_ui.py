import csv, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from csv_matrix_editor import CsvEditorApp
from batch_ui import open_batch

class BatchUITest(unittest.TestCase):
    def test_run_and_export(self):
        app=CsvEditorApp()
        try:
            app.update()
            with tempfile.TemporaryDirectory() as d:
                p=Path(d);source=p/'input.csv'
                with source.open('w',newline='') as f:
                    writer=csv.writer(f);writer.writerow(['Torque']);writer.writerows([[100 if i%2 else -100] for i in range(100)])
                w=open_batch(app);app.update()
                def button(text):
                    def walk(widget):
                        for child in widget.winfo_children():
                            try:
                                if child.cget('text')==text:return child
                            except Exception:pass
                            found=walk(child)
                            if found:return found
                    return walk(w)
                with patch('batch_ui.filedialog.askopenfilenames',return_value=(str(source),)):
                    button('Choose CSV files').invoke()
                with patch('batch_ui.filedialog.askdirectory',return_value=d):button('Output folder').invoke()
                with patch('batch_ui.messagebox.askyesno',return_value=True):button('Run batch').invoke()
                deadline=time.monotonic()+20
                while not hasattr(w,'batch_result') and time.monotonic()<deadline:app.update();time.sleep(.03)
                self.assertTrue(hasattr(w,'batch_result'));root,m=w.batch_result;self.assertEqual(m['status'],'completed');self.assertTrue((root/'manifest.json').exists());w.destroy()
        finally:
            app.db.close();app.destroy()

if __name__=='__main__':unittest.main()
