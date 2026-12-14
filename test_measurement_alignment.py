import unittest, tempfile, csv
from pathlib import Path
from measurement_alignment import aligned_rows,csv_groups,concatenate_csv,time_diagnostics


def group(t,x,offset=0):
    return (zip(t,([v] for v in x)),1,offset)

class AlignmentTest(unittest.TestCase):
    def test_union_exact_offset(self):
        rows=list(aligned_rows([group(['0','0.2'],['A','B']),group(['0.1','0.2'],['C','D'],'0.1')]))
        self.assertEqual(rows,[['0','A',''],['0.2','B','C'],['0.3','','D']])
    def test_reference_tolerance(self):
        for method,expected in [('nearest',['','10','10','20','']),('hold',['','10','10','20','']),('linear',['','10','15.0','20',''])]:
            # Exact endpoint, equidistant interior point (tie chooses earlier), no extrapolation.
            out=list(aligned_rows([group([-1,0,1,2,3],[0]*5),group([0,2],[10,20])],method,grid='reference',tolerance=1))
            self.assertEqual([str(r[-1]) for r in out],expected)
        self.assertEqual(list(aligned_rows([group([0,2],[0,2])],'linear','fixed',start=0,stop=2,step=1,tolerance='.9'))[1],['1',''])
    def test_fixed_exact_decimal(self):
        out=list(aligned_rows([group(['0.0','0.2','0.4'],['0','2','4'])],'linear','fixed',start='0',stop='.4',step='.1',tolerance='.1'))
        self.assertEqual([float(r[0]) for r in out],[0,.1,.2,.3,.4]); self.assertEqual([float(r[1]) for r in out],[0,1,2,3,4])
    def test_bad_inputs_and_unused_tail(self):
        for timestamps in ([0,0],[1,0],[0,'nan'],[0,'inf']):
            with self.assertRaises(ValueError):list(aligned_rows([group(timestamps,[1,2])]))
        with self.assertRaises(ValueError):list(aligned_rows([group([0],[1]),group([0,5,4],[1,2,3])],grid='reference'))
        with self.assertRaises(ValueError):list(aligned_rows([group([0,1],['x','y'])],'linear','fixed',start=0,stop=1,step='.5',tolerance=1))
        with self.assertRaises(ValueError):list(aligned_rows([group([0,1],[0,1])],grid='fixed',start=0,stop=3,step=1,max_grid_rows=3))
    def test_missing_values_and_gap(self):
        rows=list(aligned_rows([group([0,2],['','3'])],'linear','fixed',start=0,stop=2,step=1,tolerance=1))
        self.assertEqual(rows[1],['1',''])
        stats=time_diagnostics(((x,()) for x in ['0','.01','.02','.1']),'.01')
        self.assertEqual(stats['gap_count'],1);self.assertEqual(stats['samples'],4)
    def test_csv_validation_and_concat(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/'a.csv',Path(d)/'b.csv';a.write_text('T,X\n0,10\n1,20\n');b.write_text('T,X\n0,30\n1,40\n')
            h,g=csv_groups([a,b],[0,0],[0,0]);self.assertEqual(len(h),3);self.assertEqual(list(aligned_rows(g))[-1],['1','20','40'])
            h,r=concatenate_csv([a,b]);self.assertEqual(list(r)[2],[2,'b.csv',1,'0','30'])
            b.write_text('T,X\n0\n');h,g=csv_groups([a,b],[0,0],[0,0]);
            with self.assertRaises(ValueError):list(aligned_rows(g))
            b.write_text('T,X\n0,=A1\n');h,r=concatenate_csv([b]);
            with self.assertRaises(ValueError):list(r)
    def test_large_stream(self):
        n=600001
        rows=aligned_rows([group(range(n),range(n)),group(range(0,n,2),range(0,n,2))])
        count=0
        for row in rows:count+=1
        self.assertEqual(count,n);self.assertEqual(row,[str(n-1),n-1,n-1])

if __name__=='__main__':unittest.main()
