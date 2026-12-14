import unittest, tempfile, sqlite3, json, threading, csv
from pathlib import Path
try:
    import numpy as np
    AVAILABLE=True
except ImportError:AVAILABLE=False
from chart_tools import snapshot, validate_xy, line_display, scatter_display, CursorIndex, rectangular_grid, export_samples

@unittest.skipUnless(AVAILABLE,'numpy optional')
class ChartToolsTest(unittest.TestCase):
    def test_viewport_extrema_and_gaps(self):
        x=np.arange(100001,dtype=float);y=np.zeros_like(x);y[55555]=1234;y[55556]=-765;y[55560:55562]=np.nan
        xd,yd=line_display(x,y,buckets=80)
        self.assertLessEqual(len(xd),640);self.assertEqual(np.nanmax(yd),1234);self.assertEqual(np.nanmin(yd),-765)
        self.assertTrue(np.isnan(yd).any());self.assertTrue(np.all(np.diff(xd)>=0))
        # No finite pair of retained adjacent points crosses the original gap.
        for a,b,u,v in zip(xd[:-1],xd[1:],yd[:-1],yd[1:]):
            if np.isfinite(u) and np.isfinite(v):self.assertFalse(a<55560 and b>55561)
        z,w=line_display(x,y,(55550,55570),buckets=80);self.assertTrue(55555 in z);self.assertLess(len(z),30)
        self.assertEqual(np.nanmax(w),1234)
    def test_nearest_original_and_scatter(self):
        x=np.array([8.,1.,4.,4.,2.]);y=np.arange(5.)
        cursor=CursorIndex(x);self.assertEqual(cursor.nearest(4),2);self.assertEqual(cursor.nearest(3),4);self.assertIsNone(cursor.nearest(9))
        with self.assertRaises(ValueError):validate_xy(x,[y],True)
        validate_xy(x,[y],False)
        a,b=scatter_display(x,y,(1,4),2);self.assertEqual(len(a),2);self.assertTrue(np.all((a>=1)&(a<=4)))
    def test_grid_no_implicit_interpolation(self):
        x=np.array([0,1,0,1,2]);y=np.array([0,0,1,1,0]);z=np.array([0,1,2,3,4])
        ux,uy,g=rectangular_grid(x,y,z);np.testing.assert_array_equal(ux,[0,1,2]);self.assertEqual(g[1,1],3);self.assertTrue(np.isnan(g[1,2]))
        with self.assertRaises(ValueError):rectangular_grid(np.r_[x,0],np.r_[y,0],np.r_[z,9])
        with self.assertRaises(ValueError):rectangular_grid([0,1],[0,1],[3,4])
    def test_snapshot_export_cancel_and_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.sqlite3';c=sqlite3.connect(p);c.execute('CREATE TABLE rows(id INTEGER PRIMARY KEY, sort_key REAL, data TEXT)')
            c.executemany('INSERT INTO rows(sort_key,data) VALUES (?,?)',[(2,json.dumps(['3','9'])),(1,json.dumps(['2',''])),(0,json.dumps(['1','5']))]);c.commit()
            out=snapshot(p,[None,0,1],1,3);self.assertFalse(out.flags.writeable);np.testing.assert_array_equal(out[0],[1,2,3]);self.assertTrue(np.isnan(out[2,1]));self.assertEqual(out[2,2],9)
            dest=Path(d)/'out.csv';export_samples(dest,['Row','X','Y'],out,1)
            with dest.open(newline='') as f:rows=list(csv.reader(f))
            self.assertEqual(rows[2],['2','2.0','2.0',''])
            previous=dest.read_bytes();e=threading.Event();e.set()
            with self.assertRaises(InterruptedError):export_samples(dest,['Row','X','Y'],out,1,e)
            self.assertEqual(dest.read_bytes(),previous)
            with self.assertRaises(InterruptedError):snapshot(p,[0],1,3,e)
            c.execute('UPDATE rows SET data=? WHERE sort_key=1',(json.dumps(['2','=A1']),));c.commit();c.close()
            with self.assertRaisesRegex(ValueError,'base row 2'):snapshot(p,[1],1,3)

if __name__=='__main__':unittest.main()
