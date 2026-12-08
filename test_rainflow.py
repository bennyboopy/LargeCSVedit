import unittest, tempfile, csv, math
from pathlib import Path
from rainflow_tool import cycles, analyze
from csv_matrix_editor import CsvDatabase
class Tests(unittest.TestCase):
    def test_known(self):
        for signal,expected in [([0,10,0],10),([0,10,0,10,0],20),([0,5,2,10,0],13),([1,1,1],0)]:
            self.assertAlmostEqual(sum(abs(a[1]-b[1])*w for a,b,w in cycles(enumerate(signal,1))),expected)
    def test_large(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'large.csv'
            with p.open('w',newline='') as f:
                w=csv.writer(f);w.writerow(['time','torque']);w.writerow(['units','Nm']);w.writerows((i,(-1)**i*100) for i in range(600001))
            db=CsvDatabase();db.import_csv(p)
            try:
                res=analyze(db,2,1,600002,5,100,1000000)
                self.assertEqual(res.summary['overall']['total_cycle_count'],300000)
                self.assertAlmostEqual(res.summary['overall']['total_damage'],.3)
                self.assertAlmostEqual(res.summary['overall']['equivalent_torque_amplitude'],100)
                self.assertEqual(res.summary['positive_only']['total_cycle_count'],0)
                self.assertEqual(sum(r[2] for r in res.hist['overall']),300000)
                res.export(Path(d)/'out');res.close()
            finally:db.close()
    def test_gaps(self):
        db=CsvDatabase();db.import_matrix_rows([[0],[10],[0],['bad'],[0],[-10],[0]],['torque'])
        try:
            with self.assertRaises(ValueError):analyze(db,1,0,7)
            r=analyze(db,1,0,7,gaps='split'); self.assertEqual(r.summary['positive_only']['total_cycle_count'],1);self.assertEqual(r.summary['negative_only']['total_cycle_count'],1);r.close()
            r=analyze(db,1,0,3,5,5,100,ultimate=5);self.assertTrue(math.isinf(r.summary['overall']['total_damage']));r.close()
        finally:db.close()
if __name__=='__main__':unittest.main()
