import tempfile,threading,unittest,csv
from pathlib import Path
from csv_matrix_editor import CsvDatabase
from background_save import export_snapshot,snapshot_specs,Cancelled
from workbook import read_workbook

class BackgroundTests(unittest.TestCase):
    def test_worker_and_cancel(self):
        db=CsvDatabase();db.import_matrix_rows([['1','=A1*2'],['α','']],['A','B']);specs=snapshot_specs([('Run',db,{'named_ranges':{'test':[0,0,1,0]}})])
        try:
            with tempfile.TemporaryDirectory() as folder:
                p=Path(folder)/'copy.lcwb';q=Path(folder)/'copy.csv';errors=[];stop=threading.Event()
                def task():
                    try:export_snapshot(p,specs,'workbook',stop);export_snapshot(q,specs,'csv',stop)
                    except Exception as e:errors.append(e)
                t=threading.Thread(target=task);t.start();t.join();self.assertEqual(errors,[])
                data=read_workbook(p,CsvDatabase)
                try:self.assertEqual(data[0][1].get_row_by_display_index(0)[2],['1','=A1*2'])
                finally:data[0][1].close()
                with q.open(encoding='utf-8-sig') as f:self.assertEqual(list(csv.reader(f)),[['A','B'],['1','=A1*2'],['α','']])
                original=q.read_bytes();stop.set()
                with self.assertRaises(Cancelled):export_snapshot(q,specs,'csv',stop)
                self.assertEqual(original,q.read_bytes())
        finally:db.close()
