import unittest, threading
try:
    import numpy as np
    import scipy
    AVAILABLE=True
except ImportError:AVAILABLE=False
from signal_tools import calculate,sample_rate,read_signal
from csv_matrix_editor import CsvDatabase

@unittest.skipUnless(AVAILABLE,'numpy/scipy optional')
class SignalTests(unittest.TestCase):
    def test_fft_psd_filter(self):
        fs=1000.; t=np.arange(2000)/fs; y=3*np.sin(2*np.pi*50*t)
        f,a,*_=calculate(y,fs,'FFT amplitude');self.assertAlmostEqual(f[np.argmax(a)],50);self.assertAlmostEqual(max(a),3,places=10)
        f,p,*_=calculate(y,fs,'PSD (Welch)');self.assertAlmostEqual(np.sum(p)*(f[1]-f[0]),4.5,places=6)
        _,out,*_=calculate(y+np.sin(2*np.pi*250*t),fs,'Low-pass',100); self.assertLess(np.std(out[100:-100]-y[100:-100]),.02)
    def test_sample_rate_and_numeric_operations(self):
        t=np.arange(1000)/100.;self.assertAlmostEqual(sample_rate(t),100)
        with self.assertRaises(ValueError):sample_rate([0,1,3])
        _,y,*_=calculate(2*t,100,'Differentiate');np.testing.assert_allclose(y,2)
        _,y,*_=calculate(np.ones(len(t))*4,100,'Integrate');np.testing.assert_allclose(y,4*t)
    def test_read_and_cancel(self):
        db=CsvDatabase();db.import_matrix_rows([[0,1],[.1,2],[.2,3]],['t','x'])
        try:
            y,t=read_signal(db.db_path,1,1,3,0);np.testing.assert_array_equal(y,[1,2,3]);self.assertAlmostEqual(sample_rate(t),10)
            stop=threading.Event();stop.set()
            with self.assertRaises(InterruptedError):read_signal(db.db_path,1,1,3,cancel=stop)
        finally:db.close()
