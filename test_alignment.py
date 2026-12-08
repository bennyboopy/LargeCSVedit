import unittest
from matlab_alignment import timestamp_join
from csv_matrix_editor import matlab_timestamp_rows

class Alignment(unittest.TestCase):
    def test_union(self):
        def group(t,d): return ([[x] for x in t],[[x] for x in d],1)
        self.assertEqual(list(timestamp_join([group([0,2],[10,20]),group([1,2],[30,40])])),[['0',10,''],['1','',30],['2',20,40]])
    def test_invalid(self):
        for t in ([0,0],[1,0],[0,float('nan')],[0,float('inf')],[0]):
            with self.assertRaises(ValueError): list(timestamp_join([([[x] for x in t],[[1],[2]],1)]))
    def test_classic(self):
        def var(n,v): return dict(name=n,dims=[1,len(v)],values=v,kind='numeric')
        a,b=var('Torque',[10,20]),var('RPM',[100,200])
        t,u=var('t',[0,2]),var('u',[1,2])
        h,r=matlab_timestamp_rows(None,[a,b],[t,u],False)
        self.assertEqual(h,['Timestamp','Torque','RPM']); self.assertEqual(list(r),[['0',10,''],['1','',100],['2',20,200]])
    def test_large(self):
        n=600001
        def group(scale): return (([i] for i in range(n)),([i*scale] for i in range(n)),1)
        count=0
        for row in timestamp_join([group(1),group(2)]): count+=1
        self.assertEqual(count,n); self.assertEqual(row,['600000',600000,1200000])
