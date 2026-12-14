"""Read-only NVH/time-frequency tools. Uniform time grid; RPM in rev/min.

Linear angular interpolation is not an anti-alias filter. Order results require
adequately band-limited acquisition and angular sampling.
"""
from dataclasses import dataclass
import csv
import math
import os
from pathlib import Path
import tempfile

MAX_SAMPLES = 2_000_000
MAX_MAP_CELLS = 2_000_000

@dataclass
class Result:
    x: object
    y: object
    xlabel: str
    ylabel: str
    title: str
    detail: str = ''
    z: object = None
    zlabel: str = ''
    counts: object = None
    table: object = None
    columns: tuple = ()
    scatter: bool = False
    steps: tuple = ()

    def export(self, path):
        """Atomic CSV export. Map values are long-form; empty bins stay blank."""
        import numpy as np
        path = Path(path)
        fd, tmp = tempfile.mkstemp(prefix='.lcsv-', suffix='.tmp', dir=path.parent)
        try:
            with os.fdopen(fd, 'w', newline='', encoding='utf-8') as f:
                w = csv.writer(f)
                if self.table is not None:
                    w.writerow(self.columns); w.writerows(self.table)
                elif self.z is None:
                    w.writerow((self.xlabel,self.ylabel)); w.writerows((x,y if np.isfinite(y) else '') for x,y in zip(self.x,self.y))
                else:
                    w.writerow([self.xlabel,self.ylabel,self.zlabel]+(['Window count'] if self.counts is not None else []))
                    for i, x in enumerate(self.x):
                        for j, y in enumerate(self.y):
                            v = self.z[j,i]
                            w.writerow([x,y,v if np.isfinite(v) else '']+([self.counts[i]] if self.counts is not None else []))
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)


def _vector(a, name, length=None):
    import numpy as np
    v=np.asarray(a,dtype=float)
    if v.ndim!=1 or not 2<=v.size<=MAX_SAMPLES or (length is not None and len(v)!=length) or not np.isfinite(v).all():
        raise ValueError(f'{name}: expected {"matching" if length else "2 to 2 million"} finite numeric samples')
    return v


def _integer(value, low, high, label):
    if not math.isfinite(value) or not low<=value<=high or value!=int(value):
        raise ValueError(f'{label} must be an integer from {low} to {high}')
    return int(value)


def _rate(fs):
    if not math.isfinite(fs) or fs<=0: raise ValueError('Sample rate must be positive and finite')
    return float(fs)


def _segments(y, fs, n, overlap):
    import numpy as np
    from scipy import signal
    n=_integer(n,8,len(y),'Window samples')
    if not math.isfinite(overlap) or not 0<=overlap<100: raise ValueError('Overlap must be in [0, 100) percent')
    no=min(n-1,int(n*overlap/100)); hop=n-no
    cols=1+(len(y)-n)//hop
    if cols*(n//2+1)>MAX_MAP_CELLS: raise ValueError('Time-frequency map exceeds 2 million cells; use a shorter record or less overlap')
    f,t,z=signal.stft(y,fs=fs,window='hann',nperseg=n,noverlap=no,detrend='constant',boundary=None,padded=False,scaling='spectrum')
    a=2*np.abs(z); a[0]*=.5
    if n%2==0:a[-1]*=.5
    # For even/odd windows SciPy timestamps represent half-window locations.
    return f,t,a,n,hop


def angular_resample(y, rpm, fs, spr):
    import numpy as np
    from scipy.integrate import cumulative_trapezoid
    y=_vector(y,'Signal'); rpm=_vector(rpm,'RPM',len(y)); fs=_rate(fs)
    spr=_integer(spr,4,8192,'Samples/revolution')
    if np.any(rpm<=0): raise ValueError('Angular resampling requires strictly positive RPM; split out stops and reversals')
    rev=cumulative_trapezoid(rpm/60,dx=1/fs,initial=0)
    if not np.isfinite(rev).all() or np.any(np.diff(rev)<=0): raise ValueError('Integrated rotation is invalid')
    size=rev[-1]*spr
    if not math.isfinite(size) or size>=MAX_SAMPLES:raise ValueError('Angular grid exceeds 2 million samples')
    points=math.floor(size)+1
    if not 8<=points<=MAX_SAMPLES: raise ValueError('Angular grid must contain 8 to 2 million samples; adjust samples/rev or input range')
    grid=np.arange(points)/spr
    # Limit reliable plotted order by worst time-domain Nyquist and angular Nyquist.
    limit=min(spr/2,fs*30/float(np.max(rpm)))
    return grid,np.interp(grid,rev,y),np.interp(grid,rev,rpm),limit


def _speed_map(f,a,rpm_centers,width,upper=None):
    import numpy as np
    if not math.isfinite(width) or width<=0: raise ValueError('RPM bin width must be positive')
    if np.any(rpm_centers<=0) or not np.isfinite(rpm_centers).all():raise ValueError('RPM must be positive and finite')
    if upper is not None:
        keep=f<=upper+1e-12; f=f[keep]; a=a[keep]
    low=float(rpm_centers.min())/width; high=float(rpm_centers.max())/width
    if not math.isfinite(high) or high>=2**52:raise ValueError('RPM bin width is too small for the speed range')
    first=math.floor(low); last=math.floor(high)
    n=last-first+1
    if n*len(f)>MAX_MAP_CELLS:raise ValueError('RPM map exceeds 2 million cells; increase RPM bin width')
    x=(np.arange(n)+first+.5)*width
    z=np.full((len(f),n),np.nan); counts=np.zeros(n,dtype=int)
    ids=np.clip(np.floor(rpm_centers/width).astype(int)-first,0,n-1)
    for i,b in enumerate(ids):
        z[:,b]=np.fmax(z[:,b],a[:,i]); counts[b]+=1
    return x,f,z,counts

MODES={
    'Cross-correlation': ('second',(('Maximum lag (s; 0 = all)','1'),), 'Positive lag means secondary channel is delayed; peak uses absolute correlation.'),
    'Coherence (Welch)': ('second',(('Window samples','1024'),('Overlap (%)','50')), 'Magnitude-squared coherence; at least two nonoverlapping windows required.'),
    'STFT spectrogram': ('none',(('Window samples','1024'),('Overlap (%)','50')), 'Hann peak amplitude; no zero-padding or incomplete final windows.'),
    'Peak detection': ('none',(('Minimum prominence','1'),('Minimum separation (s)','0.01')), 'Positive local maxima; output time, amplitude, prominence and base row.'),
    'Transient events': ('none',(('Absolute threshold','1'),('Minimum duration (s)','0.01')), 'Contiguous samples with |signal| >= threshold; event duration is sample count / rate.'),
    'Angular resampling': ('rpm',(('Samples/revolution','128'),), 'Positive RPM only; linear interpolation, not anti-alias filtering.'),
    'Order spectrum': ('rpm',(('Samples/revolution','128'),), 'FFT on uniform revolution grid; limited by worst-case time and angular Nyquist.'),
    'Campbell (Hz vs RPM)': ('rpm',(('Window samples','1024'),('Overlap (%)','50'),('RPM bin width','100')), 'Frequency vs mean-window RPM; peak-hold in each speed bin.'),
    'Order map (order vs RPM)': ('rpm',(('Samples/revolution','128'),('Window revolutions','8'),('RPM bin width','100')), '50% overlap; peak-hold by mean-window RPM; linear angular interpolation.'),
}


def calculate(y,fs,mode,params=(),second=None,rpm=None,first_row=1):
    import numpy as np
    from scipy import signal
    from signal_tools import calculate as basic
    y=_vector(y,'Signal'); fs=_rate(fs); p=tuple(float(v) for v in params)
    if not all(math.isfinite(v) for v in p):raise ValueError('Parameters must be finite')
    if mode not in MODES or len(p)!=len(MODES[mode][1]):raise ValueError('Invalid operation parameters')
    if mode in ('Cross-correlation','Coherence (Welch)'):
        b=_vector(second,'Secondary signal',len(y))
        if mode=='Cross-correlation':
            a=y-y.mean(); b=b-b.mean(); norm=np.linalg.norm(a)*np.linalg.norm(b)
            if not np.isfinite(norm) or norm<=0:raise ValueError('Correlation requires nonconstant channels')
            c=signal.correlate(b,a,mode='full',method='fft')/norm
            lags=signal.correlation_lags(len(b),len(a))/fs
            if p[0]<0:raise ValueError('Maximum lag cannot be negative')
            if p[0]>0:
                keep=np.abs(lags)<=p[0]+1e-15; lags=lags[keep]; c=c[keep]
            i=int(np.argmax(np.abs(c)))
            return Result(lags,c,'Lag (s)','Normalized correlation',mode,f'Peak |correlation|: {c[i]:.5g} at {lags[i]:.6g} s. Positive = secondary delayed.')
        n=_integer(p[0],8,len(y)//2,'Window samples')
        if not 0<=p[1]<100:raise ValueError('Overlap must be in [0, 100) percent')
        if np.std(y)==0 or np.std(b)==0:raise ValueError('Coherence requires nonconstant channels')
        no=min(n-1,int(n*p[1]/100)); windows=1+(len(y)-n)//(n-no)
        if windows*n>8_000_000:raise ValueError('Coherence window workload exceeds 8 million samples; reduce overlap or record length')
        f,c=signal.coherence(y,b,fs=fs,nperseg=n,noverlap=no)
        return Result(f,c,'Frequency (Hz)','Magnitude-squared coherence',mode,'Welch estimate; bins with no spectral energy may be undefined.')
    if mode=='Peak detection':
        if p[0]<=0 or p[1]<0:raise ValueError('Prominence must be positive and separation nonnegative')
        i,prop=signal.find_peaks(y,prominence=p[0],distance=max(1,math.ceil(p[1]*fs)))
        t=i/fs; data=zip(t,y[i],prop['prominences'],i+first_row)
        return Result(t,y[i],'Time from first sample (s)','Amplitude',mode,f'{len(i):,} positive peaks',table=list(data),columns=('Time (s)','Amplitude','Prominence','Base row'),scatter=True)
    if mode=='Transient events':
        if p[0]<=0 or p[1]<0:raise ValueError('Threshold must be positive and duration nonnegative')
        active=np.abs(y)>=p[0]; edges=np.flatnonzero(np.diff(np.r_[False,active,False].astype(np.int8)))
        events=[]
        for a,b in edges.reshape(-1,2):
            duration=(b-a)/fs
            if duration+1e-15<p[1]:continue
            k=a+int(np.argmax(np.abs(y[a:b])))
            events.append((a/fs,(b-1)/fs,duration,k/fs,y[k],a+first_row,b-1+first_row))
        return Result(np.array([r[3] for r in events]),np.array([r[4] for r in events]),'Peak time (s)','Signed peak amplitude',mode,f'{len(events):,} events; end = last active sample.',table=events,columns=('Start (s)','Last sample (s)','Duration (s)','Peak time (s)','Peak amplitude','First base row','Last base row'),scatter=True)
    if mode=='STFT spectrogram':
        f,t,a,n,hop=_segments(y,fs,*p)
        return Result(t,f,'Window center time (s)','Frequency (Hz)',mode,'Linear amplitude; Hann window, mean removed.',a,'Peak amplitude',steps=(hop/fs,fs/n))
    rpm=_vector(rpm,'RPM',len(y))
    if np.any(rpm<=0):raise ValueError('Select a strictly positive RPM range')
    if mode=='Campbell (Hz vs RPM)':
        f,t,a,n,hop=_segments(y,fs,p[0],p[1]); starts=np.arange(len(t))*hop
        sums=np.r_[0,np.cumsum(rpm,dtype=float)]; means=(sums[starts+n]-sums[starts])/n
        x,f,z,counts=_speed_map(f,a,means,p[2]);return Result(x,f,'RPM bin center','Frequency (Hz)',mode,'Peak-hold of Hann amplitude; empty speed bins are blank.',z,'Peak amplitude',counts,steps=(p[2],fs/n))
    rev,v,r,limit=angular_resample(y,rpm,fs,p[0]); spr=int(p[0]); note=f'Worst-case Nyquist order {limit:.3g}. Linear angular interpolation; acquisition must be band-limited.'
    if mode=='Angular resampling':return Result(rev,v,'Rotation (rev)','Amplitude',mode,note,table=np.column_stack((rev,v,r)),columns=('Rotation (rev)','Amplitude','Interpolated RPM'))
    if mode=='Order spectrum':
        f,a,*_=basic(v,spr,'FFT amplitude'); keep=f<=limit+1e-12
        return Result(f[keep],a[keep],'Order (cycles/rev)','Amplitude (peak)',mode,note)
    if mode=='Order map (order vs RPM)':
        n=_integer(p[1]*spr,8,len(v),'Angular window samples'); f,t,a,n,hop=_segments(v,spr,n,50)
        starts=np.arange(len(t))*hop; sums=np.r_[0,np.cumsum(r,dtype=float)]; means=(sums[starts+n]-sums[starts])/n
        x,f,z,counts=_speed_map(f,a,means,p[2],limit)
        return Result(x,f,'RPM bin center','Order (cycles/rev)',mode,'Peak-hold; '+note,z,'Peak amplitude',counts,steps=(p[2],spr/n))
    raise ValueError('Unsupported mode')
