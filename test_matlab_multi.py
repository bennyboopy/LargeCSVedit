import unittest, tempfile
from pathlib import Path
from csv_matrix_editor import MatlabV5Reader, matlab_combined_rows, matlab_hdf5_inventory, CsvDatabase

class MultiImport(unittest.TestCase):
    def test_classic(self):
        import numpy as np
        from scipy.io import savemat
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'test.mat'
            savemat(p, {'Time':np.array([0,1,2]), 'Torque':np.array([[10],[20],[30]]), 'RPM':np.array([100,200]), 'Matrix':np.array([[1,2],[3,4],[5,6]])},do_compression=True)
            v=MatlabV5Reader(p).read()
            h,rows,n=matlab_combined_rows(p,v,False)
            self.assertEqual(h,['Time','Torque','RPM','Matrix_A','Matrix_B'])
            self.assertEqual(n,[3,3,2,3]); self.assertEqual(list(rows),[[0,10,100,1,2],[1,20,200,3,4],[2,30,'',5,6]])
            h,rows,n=matlab_combined_rows(p,v[:1],False,False)
            self.assertEqual(list(rows),[[0,1,2]])
    def test_hdf5_large(self):
        import h5py, numpy as np
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'test.mat'; n=600001
            with h5py.File(p,'w',userblock_size=512) as f:
                f['Time']=np.arange(n).reshape(1,n)
                f['Torque']=np.arange(n).reshape(n,1)*2
                f['RPM']=np.array([[10,20]])
                f['Matrix']=np.array([[1,3],[2,4]])
            v={x['name']:x for x in matlab_hdf5_inventory(p)}
            h,rows,counts=matlab_combined_rows(p,[v[k] for k in ['Time','Torque','RPM','Matrix']],True)
            db=CsvDatabase()
            try:
                self.assertEqual(db.import_matrix_rows(rows,h),n)
                self.assertEqual(db.fetch_page(0,1)[0][2],['0','0','10','1','2'])
                self.assertEqual(db.fetch_page(n-1,1)[0][2],['600000','1200000','','',''])
            finally: db.close()
if __name__=='__main__': unittest.main()
