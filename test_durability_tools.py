import math, tempfile, unittest, zipfile, json, threading
from pathlib import Path
from csv_matrix_editor import CsvDatabase
from durability_tools import Model, analyze, parse_ranges, shaft_factor, read_segments, weibull_fit

class DurabilityTest(unittest.TestCase):
    def test_damage_exposure_and_blocks(self):
        model=Model('A',5,100,1e6)
        s=dict(first=1,last=5,torque=[-100,100,-100,100,-100],time=[0,1,3,6,10],speed=[10]*5,rpm=[1000,1100,1200,1300,1400],gear=['1','1','2','2','3'])
        out=analyze([s],[model,Model('B',4,100,2e6)],bins=5,repeats=10,retained=.25)
        summary=out.tables['duty_cycle_comparison'][1][0]
        self.assertAlmostEqual(summary[2],10);self.assertAlmostEqual(summary[3],100/1609.344)
        self.assertAlmostEqual(summary[4],2);self.assertAlmostEqual(summary[5],2e-6);self.assertAlmostEqual(summary[6],100)
        self.assertAlmostEqual(summary[8],.00072);self.assertAlmostEqual(summary[9],2e-6*1609.344/100)
        self.assertAlmostEqual(sum(x[2] for x in out.tables['load_duration'][1]),10)
        self.assertAlmostEqual(out.tables['absolute_load_exceedance'][1][-1][1],10)
        for name in ('damage_vs_rpm','damage_vs_gear','damage_vs_rpm_and_gear'):
            self.assertAlmostEqual(sum(x[-1] for x in out.tables[name][1]),2e-6)
        block=out.tables['equivalent_blocks'][1][0]
        self.assertAlmostEqual(block[4],5);self.assertAlmostEqual(block[5],100*4**.2);self.assertAlmostEqual(block[7],2e-5);self.assertAlmostEqual(block[8],2e-5)
        self.assertIn('CHECK',block[9]);self.assertAlmostEqual(out.tables['sn_model_comparison'][1][1][3],1e-6)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'report.zip';out.export(p);out.export(p)
            with zipfile.ZipFile(p) as z:
                self.assertIsNone(z.testzip());self.assertEqual(json.loads(z.read('metadata.json'))['primary_model'],'A')
    def test_residue_and_independent(self):
        m=Model('A',3,100,1e6)
        a=dict(first=1,last=2,torque=[0,100]);b=dict(first=3,last=4,torque=[-100,0])
        one=analyze([a,b],[m],fs=1,continuous=False)
        two=analyze([a,b],[m],fs=1,continuous=True)
        self.assertAlmostEqual(one.tables['duty_cycle_comparison'][1][0][5],.125e-6)
        self.assertAlmostEqual(two.tables['duty_cycle_comparison'][1][0][5],.625e-6)
        self.assertEqual(two.tables['duty_cycle_comparison'][1][0][2],2)
        self.assertAlmostEqual(sum(x[5] for x in two.tables['duty_cycle_comparison'][1][1:]),.125e-6)
    def test_stress_and_curve(self):
        f=shaft_factor(30,20,1.2);J=math.pi*(30**4-20**4)/32
        self.assertAlmostEqual(f,1000*15*1.2/J)
        self.assertAlmostEqual(shaft_factor(30),16e3/(math.pi*30**3))
        m=Model('curve',points=((100,1e6),(200,1e5)))
        a=m.equivalent(m.damage(150,10),10);self.assertAlmostEqual(a,150)
        out=analyze([dict(first=1,last=3,torque=[-100/f,100/f,-100/f])],[m],fs=10,factor=f,basis='MPa')
        self.assertAlmostEqual(out.tables['duty_cycle_comparison'][1][0][5],1e-6)
    def test_validation_and_read_only(self):
        self.assertEqual(parse_ranges('1:2, 3:5',5),[(1,2),(3,5)])
        for bad in ['1:2,2:3','0:2','3:1','1:6','1:1']:
            with self.assertRaises(ValueError):parse_ranges(bad,5)
        db=CsvDatabase();db.import_matrix_rows([[0,100,'N'],[1,200,'1'],[2,0,'2']],['time','torque','gear'])
        try:
            ss=read_segments(db.db_path,[(1,3)],{'time':0,'torque':1,'gear':2});self.assertEqual(ss[0]['gear'].tolist(),['N','1','2'])
            with self.assertRaises(ValueError):analyze(ss,[Model('A',3,100,1e6)],ultimate=100)
            self.assertEqual(db.get_row_by_display_index(1)[2][1],'200')
            cancel=threading.Event();cancel.set()
            with self.assertRaises(InterruptedError):read_segments(db.db_path,[(1,3)],{'torque':1},cancel)
        finally:db.close()
        with self.assertRaises(ValueError):analyze([dict(first=1,last=3,torque=[1,2,1],time=[0,1,1])],[Model('A',3,100,1e6)])
    def test_weibull_against_scipy(self):
        from scipy.stats import weibull_min,CensoredData
        failed=[30,45,62,75,92,100,145];censored=[70,110,130]
        result=weibull_fit(failed+censored,[1]*len(failed)+[0]*len(censored));p=dict(result.tables['weibull_fit'][1]);k,_,eta=weibull_min.fit(CensoredData(uncensored=failed,right=censored),floc=0)
        self.assertAlmostEqual(p['shape_beta'],k,places=4);self.assertAlmostEqual(p['scale_eta'],eta,places=3)
        self.assertAlmostEqual(p['B10'],p['scale_eta']*(-math.log(.9))**(1/p['shape_beta']))
        with self.assertRaises(ValueError):weibull_fit([100,100,100],[1,1,1])
        with self.assertRaises(ValueError):weibull_fit([1,2,3],[1,0,0])
        with self.assertRaises(ValueError):weibull_fit([1,2,3],[1,2,0])

if __name__=='__main__':unittest.main()
