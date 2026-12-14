import unittest, tempfile, csv
from pathlib import Path
try:
    import numpy as np
    import scipy
    AVAILABLE=True
except ImportError:AVAILABLE=False
from advanced_signal import calculate, angular_resample

@unittest.skipUnless(AVAILABLE,'numpy/scipy optional')
class AdvancedTests(unittest.TestCase):
    def test_cross_correlation_sign_and_limit(self):
        rng=np.random.default_rng(5);a=rng.standard_normal(4000);b=np.r_[np.zeros(37),a[:-37]]
        res=calculate(a,1000,'Cross-correlation',[.1],second=b)
        self.assertAlmostEqual(res.x[np.argmax(np.abs(res.y))],.037);self.assertGreater(max(res.y),.97)
        with self.assertRaises(ValueError):calculate(np.ones(30),100,'Cross-correlation',[0],second=np.ones(30))
    def test_coherence(self):
        rng=np.random.default_rng(1);a=rng.normal(size=8192)
        r=calculate(a,1024,'Coherence (Welch)',[512,50],second=3*a)
        np.testing.assert_allclose(r.y,1,atol=1e-12)
        with self.assertRaises(ValueError):calculate(a,1024,'Coherence (Welch)',[8192,50],second=a)
    def test_stft(self):
        fs=1024;t=np.arange(4096)/fs;y=3*np.sin(2*np.pi*64*t)
        r=calculate(y,fs,'STFT spectrogram',[512,50]);self.assertEqual(r.z.shape,(257,15))
        self.assertAlmostEqual(r.y[np.argmax(r.z[:,0])],64);np.testing.assert_allclose(r.z[32,:],3,atol=1e-10)
        with self.assertRaises(ValueError):calculate(y,fs,'STFT spectrogram',[512,100])
    def test_peak_and_transient(self):
        y=np.zeros(100);y[10]=3;y[20]=4;y[50:55]=-6
        r=calculate(y,100,'Peak detection',[2,.02],first_row=11)
        self.assertEqual([p[-1] for p in r.table],[21,31])
        r=calculate(y,100,'Transient events',[2,.03],first_row=11)
        self.assertEqual(len(r.table),1);self.assertEqual(r.table[0][-2:],(61,65));self.assertAlmostEqual(r.table[0][2],.05)
    def test_angular_order_ramp(self):
        fs=4096;t=np.arange(8192)/fs;rpm=1200+600*t;rev=20*t+5*t*t;y=2*np.sin(2*np.pi*3*rev)
        grid,v,rr,limit=angular_resample(y,rpm,fs,128)
        self.assertLess(np.sqrt(np.mean((v-2*np.sin(2*np.pi*3*grid))**2)),.01)
        self.assertAlmostEqual(rr[0],1200);self.assertLessEqual(limit,64)
        r=calculate(y,fs,'Order spectrum',[128],rpm=rpm);i=np.argmax(r.y)
        self.assertAlmostEqual(r.x[i],3,delta=.025);self.assertAlmostEqual(r.y[i],2,delta=.02)
        with self.assertRaises(ValueError):angular_resample(y,np.zeros_like(rpm),fs,128)
    def test_campbell_and_order_map(self):
        fs=4096;t=np.arange(16384)/fs;rpm=1200+600*t;rev=20*t+5*t*t;y=2*np.sin(2*np.pi*2*rev)
        r=calculate(y,fs,'Campbell (Hz vs RPM)',[1024,50,200],rpm=rpm)
        self.assertGreater(len(r.x),4)
        for j in np.flatnonzero(r.counts):self.assertAlmostEqual(r.y[np.nanargmax(r.z[:,j])],2*r.x[j]/60,delta=9)
        r=calculate(y,fs,'Order map (order vs RPM)',[128,8,200],rpm=rpm)
        for j in np.flatnonzero(r.counts):self.assertAlmostEqual(r.y[np.nanargmax(r.z[:,j])],2,delta=.125)
        self.assertGreater(r.counts.sum(),5)
    def test_export_repeatable_and_empty(self):
        y=np.arange(512,dtype=float);rpm=np.full_like(y,1200.)
        r=calculate(y,512,'Angular resampling',[16],rpm=rpm)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.csv';r.export(p);a=p.read_bytes();r.export(p);self.assertEqual(a,p.read_bytes());self.assertEqual(len(a.splitlines()),len(r.x)+1)
            empty=calculate(np.zeros(30),100,'Transient events',[1,.1]);empty.export(p);self.assertEqual(len(p.read_text().splitlines()),1)

if __name__=='__main__':unittest.main()
