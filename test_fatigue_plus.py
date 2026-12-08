import unittest, math
from csv_matrix_editor import CsvDatabase
from rainflow_tool import analyze
from fatigue_plus import postprocess,sn_curve,life_at,inverse_life
class Tests(unittest.TestCase):
    def test_curve(self):
        p=sn_curve('100,1000000\n200,100000');self.assertAlmostEqual(life_at(100,p),1e6);self.assertAlmostEqual(inverse_life(1e5,p),200);self.assertAlmostEqual(inverse_life(life_at(150,p),p),150)
        with self.assertRaises(ValueError):sn_curve('100,100\n200,200')
    def test_post(self):
        db=CsvDatabase();db.import_matrix_rows([[i,100*(-1)**i,1000+i] for i in range(201)],['time','torque','rpm']);r=analyze(db,1,1,201,5,100,1000000)
        try:
            t,c,d,s=postprocess(r,db,10,target_count=100,time_col=0,rpm_col=2,blocks=2)
            self.assertAlmostEqual(sum(map(sum,c)),100);self.assertAlmostEqual(sum(map(sum,d)),.0001);self.assertEqual(sum(map(sum,s)),201);self.assertAlmostEqual(t['cumulative_damage'][1][-1][-1],.0001);self.assertAlmostEqual(t['accelerated_targets'][1][0][-1],100*2**.2);self.assertEqual(t['torque_exceedance'][1][0][1],201)
            t,c,d,s=postprocess(r,db,10,curve=sn_curve('100,1000000\n200,100000'),target_count=100,time_col=0);self.assertAlmostEqual(t['accelerated_targets'][1][0][-1],100)
        finally:r.close();db.close()
if __name__=='__main__':unittest.main()
