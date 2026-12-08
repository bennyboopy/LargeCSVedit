import unittest, math, tempfile
from pathlib import Path
from csv_matrix_editor import CsvDatabase, MatlabV5Reader, MatlabMatError
from engineering import scan, detect_time
class Tests(unittest.TestCase):
    def test_large(self):
        db=CsvDatabase()
        try:
            db.import_matrix_rows(((i, 1000 if i==555555 else 2) for i in range(600000)),['Time [ms]','Torque'])
            s,p,info=scan(db,[1],0,.001)
            self.assertEqual(s[0].n,600000); self.assertEqual(s[0].hi,1000)
            self.assertTrue(any(y==1000 for _,x,y in p[0])); self.assertLessEqual(len(p[0]),4800)
            self.assertAlmostEqual(info['dt'].mean,.001)
            self.assertEqual(info['nonpositive'],0)
            s,p,info=scan(db,[1],0,.001,filter_spec={'col':1,'op':'equals','value':'1000'})
            self.assertEqual(info['rows'],1); self.assertEqual(p[0][0][0],555556)
        finally: db.close()
    def test_missing(self):
        db=CsvDatabase()
        try:
            db.import_matrix_rows([[0,3],[1,4],[2,'nan'],[1,'=A1']],['Time','Y'])
            s,p,i=scan(db,[1],0)
            self.assertEqual(s[0].values()[:4],[2,2,3,4]); self.assertAlmostEqual(s[0].rms,math.sqrt(12.5)); self.assertEqual(i['nonpositive'],1)
            self.assertEqual(detect_time(['RPM','Time [ms]']),(1,'ms'))
        finally:db.close()
    def test_mat(self):
        try: import scipy.io, numpy as np, h5py
        except ImportError: self.skipTest('optional dependencies unavailable')
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'a.mat'; scipy.io.savemat(p,{'a':np.array([[1,2],[3,4]]),'b':np.arange(5)},do_compression=True)
            v=MatlabV5Reader(p).read(); self.assertEqual([x['name'] for x in v],['a','b']); self.assertEqual(MatlabV5Reader.to_rows(v[0]),[[1,2],[3,4]])
            with h5py.File(p,'w',userblock_size=512) as f:f['a']=[1,2]
            with self.assertRaisesRegex(MatlabMatError,'v7.3'):MatlabV5Reader(p).read()
if __name__=='__main__':unittest.main()
