import csv, json, math, tempfile, threading, unittest, zipfile
from pathlib import Path
from batch_tools import validate, preset, run_batch

class BatchTests(unittest.TestCase):
    def data(self,p,n=1000):
        with p.open('w',newline='') as f:
            w=csv.writer(f);w.writerow(['Time','Torque','RPM','Gear'])
            for i in range(n):w.writerow([i/1000,100*math.sin(2*math.pi*50*i/1000),1500,'2'])
    def test_pipeline_and_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);source=p/'input.csv';self.data(source);original=source.read_bytes()
            t=preset();t.pop('sample_rate_hz');t['time_channel']='Time';t['steps'][2].update(rpm='RPM',gear='Gear')
            t['steps'] += [{'id':'scale','op':'scale','channel':'Torque','factor':2,'output':'Doubled'},{'id':'derived','op':'statistics','channel':'Doubled'},{'id':'exp','op':'export','channels':['Torque','Doubled']}]
            root,m=run_batch([source],p,t);self.assertEqual(m['status'],'completed');self.assertEqual(source.read_bytes(),original)
            folder=root/'file_00001';self.assertAlmostEqual(json.loads((folder/'step_derived.json').read_text())['rms'],math.sqrt(20000),places=8)
            with (folder/'step_spectrum.csv').open() as f:
                rows=list(csv.reader(f))[1:];peak=max(rows,key=lambda x:float(x[1]));self.assertAlmostEqual(float(peak[0]),50);self.assertAlmostEqual(float(peak[1]),100)
            with zipfile.ZipFile(folder/'step_fatigue.zip') as z:self.assertTrue(json.loads(z.read('metadata.json'))['original_samples'])
            self.assertEqual(len(m['files'][0]['source_sha256']),64);self.assertTrue((root/'report.html').exists())
    def test_failure_isolation_and_cancel(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);a=p/'good.csv';b=p/'bad.csv';self.data(a,100);b.write_text('Torque\n1\nbad\n')
            root,m=run_batch([b,a],p,preset('Signal only'));self.assertEqual([x['status'] for x in m['files']],['failed','success']);self.assertFalse((root/'file_00001').exists());self.assertFalse(list(root.glob('*.partial')))
            event=threading.Event();root,m=run_batch([a,b],p,preset(),event,lambda _:event.set());self.assertEqual(m['status'],'cancelled');self.assertFalse((root/'file_00001').exists());self.assertEqual(len(m['unprocessed']),1)
            root,m=run_batch([b,a],p,preset(),stop_on_error=True);self.assertEqual(len(m['unprocessed']),1)
    def test_invalid_template_and_nonuniform(self):
        t=preset();t['steps'].insert(0,{'id':'scale','op':'scale','channel':'Torque','factor':2,'output':'Derived'});t['steps'][-1]['channel']='Derived'
        with self.assertRaises(ValueError):validate(t)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);a=p/'badtime.csv';a.write_text('Time,Torque\n0,1\n1,2\n3,3\n');t=preset('Signal only');t.pop('sample_rate_hz');t['time_channel']='Time'
            root,m=run_batch([a],p,t);self.assertEqual(m['files'][0]['status'],'failed');self.assertIn('Nonuniform',m['files'][0]['error']);self.assertFalse((root/'file_00001').exists())
    def test_filter_chain(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);a=p/'good.csv';self.data(a);t=preset('Filter and export');t['steps'].append({'id':'stats','op':'statistics','channel':'Torque_filtered'});root,m=run_batch([a],p,t);self.assertEqual(m['status'],'completed');self.assertEqual(m['files'][0]['steps'][-1]['count'],1000)

if __name__=='__main__':unittest.main()
