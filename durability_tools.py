"""Full-resolution durability summaries; no modification of source measurements.

Segment bounds use 1-based inclusive base rows. All fatigue counts use the
existing rainflow reversal algorithm; model assumptions are exported explicitly.
"""
from dataclasses import dataclass, field
from pathlib import Path
from contextlib import closing
from itertools import chain
import csv, io, json, math, os, sqlite3, tempfile, zipfile
from rainflow_tool import cycles
from fatigue_plus import sn_curve, life_at, inverse_life

MAX_SAMPLES = 2_000_000
MAX_SEGMENTS = 100


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Analysis cancelled')


def parse_ranges(text, total):
    spans = []
    for item in text.split(','):
        parts = item.strip().split(':')
        if len(parts) != 2:
            raise ValueError('Use comma-separated inclusive first:last base rows')
        a, b = map(int, parts)
        if not 1 <= a < b <= total or (spans and a <= spans[-1][1]):
            raise ValueError('Ranges must be ordered, nonoverlapping and contain at least two rows')
        spans.append((a, b))
    if not 1 <= len(spans) <= MAX_SEGMENTS or sum(b-a+1 for a,b in spans)>MAX_SAMPLES:
        raise ValueError('Select at most 100 ranges and two million total samples')
    return spans


def shaft_factor(outer_mm, inner_mm=0., kt=1.):
    """Peak elastic torsional shear stress in MPa per Nm, circular shaft."""
    d, di, kt = map(float, (outer_mm, inner_mm, kt))
    if not all(map(math.isfinite,(d,di,kt))) or not 0 <= di < d or kt < 1:
        raise ValueError('Require outer diameter > inner diameter >= 0 and Kt >= 1')
    # T in N mm, J in mm^4. Stable for thin-walled sections.
    factor=16e3*kt*d/(math.pi*(d-di)*(d+di)*(d*d+di*di))
    if not math.isfinite(factor) or factor<=0:raise ValueError('Shaft factor outside numeric limits')
    return factor


@dataclass(frozen=True)
class Model:
    name: str
    slope: float = 0.
    reference: float = 0.
    reference_cycles: float = 0.
    points: tuple = ()
    def __post_init__(self):
        if not self.name.strip(): raise ValueError('S-N model name required')
        if self.points:
            sn_curve('\n'.join(f'{a},{n}' for a,n in self.points))
            if tuple(sorted(self.points)) != tuple(self.points): raise ValueError('Sort S-N points by amplitude')
        elif not all(math.isfinite(x) and x>0 for x in (self.slope,self.reference,self.reference_cycles)):
            raise ValueError('Enter positive slope, reference amplitude and reference cycles')
    def damage(self, amplitude, count):
        if amplitude == 0: return 0.
        try:
            if self.points:
                life=life_at(amplitude,self.points)
                d=count/life if life>0 else math.inf
            else:
                d=count*(amplitude/self.reference)**self.slope/self.reference_cycles
        except OverflowError: d=math.inf
        if not math.isfinite(d) or d<=0: raise ValueError('S-N damage overflow/underflow; check units and curve')
        return d
    def equivalent(self, damage, count):
        if damage == 0: return 0.
        if not math.isfinite(damage) or not math.isfinite(count) or count<=0:
            raise ValueError('Invalid equivalent amplitude target')
        a=inverse_life(count/damage,self.points) if self.points else self.reference*(damage*self.reference_cycles/count)**(1/self.slope)
        if not math.isfinite(a) or a<=0: raise ValueError('Equivalent amplitude out of numeric range')
        return a


def read_segments(path, spans, cols, cancel=None):
    """One read-only SQLite snapshot; optional columns are omitted from records."""
    import numpy as np
    if not cols or any(not isinstance(c,int) or c<0 for c in cols.values()):raise ValueError('Invalid source column')
    result=[]
    uri=Path(path).resolve().as_uri()+'?mode=ro'
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.execute('BEGIN')
        for first,last in spans:
            arr={k:np.empty(last-first+1,dtype=object if k=='gear' else float) for k in cols}
            num=0
            for i,(raw,) in enumerate(db.execute('SELECT data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?', (last-first+1,first-1))):
                check_cancel(cancel); row=json.loads(raw)
                for key,c in cols.items():
                    try:
                        v=row[c]
                        if key=='gear':
                            v=str(v).strip()
                            if not v: raise ValueError()
                        else:
                            v=float(v)
                            if not math.isfinite(v): raise ValueError()
                        arr[key][i]=v
                    except (ValueError,IndexError,TypeError,OverflowError):
                        raise ValueError(f'Invalid raw {key} at base row {first+i:,}') from None
                num+=1
            if num!=last-first+1: raise ValueError('Source range incomplete')
            arr['first']=first;arr['last']=last;result.append(arr)
    return result


@dataclass
class Report:
    tables: dict = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)
    def add(self,name,headers,rows): self.tables[name]=(headers,rows)
    def export(self,path):
        path=Path(path); fd,tmp=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent);os.close(fd)
        try:
            with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED) as z:
                for name,(headers,rows) in self.tables.items():
                    with z.open(name+'.csv','w') as raw:
                        with io.TextIOWrapper(raw,encoding='utf-8',newline='') as text:
                            w=csv.writer(text);w.writerow(headers);w.writerows(rows)
                z.writestr('metadata.json',json.dumps(self.metadata,indent=2,allow_nan=False))
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)


def _edges(lo,hi,bins):
    import numpy as np
    if lo==hi:
        delta=max(.5,abs(lo)*1e-6);lo-=delta;hi+=delta
    return np.linspace(lo,hi,bins+1)


def _bin(value,edges):
    import bisect
    return max(0,min(len(edges)-2,bisect.bisect_right(edges,value)-1))


def analyze(segments, models, *, fs=None, continuous=False, ultimate=None,
            bins=20, factor=1., basis='Nm', repeats=1., retained=1., cancel=None):
    """Load duration is left-hold; each range's elapsed time excludes boundaries.

    Continuous mode explicitly joins the reversal sequence across ranges. RPM
    and gear damage are attributed to the later endpoint, NOT closure time.
    Repeated-block damage assumes linear Miner accumulation, no sequence effects.
    """
    import numpy as np
    if not segments or not 1<=len(models)<=10 or len({m.name for m in models})!=len(models): raise ValueError('Choose 1–10 uniquely named S-N models')
    if basis not in ('Nm','MPa') or (basis=='Nm' and factor!=1.):raise ValueError('Select Nm or MPa fatigue basis')
    if not isinstance(bins,int) or not 2<=bins<=200: raise ValueError('Use 2–200 bins')
    if not all(math.isfinite(v) and v>0 for v in (factor,repeats,retained)) or retained>1: raise ValueError('Invalid factor, repeats or retained fraction (0 < fraction <= 1)')
    if ultimate is not None and (not math.isfinite(ultimate) or ultimate<=0):raise ValueError('Ultimate amplitude/mean limit must be positive')
    size=sum(len(s['torque']) for s in segments)
    if not 2<=size<=MAX_SAMPLES:raise ValueError('Invalid sample count')
    has_time='time' in segments[0]; has_rpm='rpm' in segments[0]; has_gear='gear' in segments[0]; has_speed='speed' in segments[0]
    if not has_time and (fs is None or not math.isfinite(fs) or fs<=0):raise ValueError('Enter measured sample rate or time column')
    samples=[]; durations=[]; distances=[]; load=[];weights=[]
    for seg in segments:
        check_cancel(cancel)
        torque=np.asarray(seg['torque'],dtype=float); n=len(torque)
        if n<2 or not np.isfinite(torque).all():raise ValueError('Torque requires finite original samples')
        if any((key in seg)!=enabled for key,enabled in [('time',has_time),('rpm',has_rpm),('gear',has_gear),('speed',has_speed)]):raise ValueError('All ranges must use the same channels')
        for key in ('time','rpm','speed','gear'):
            if key in seg and len(seg[key])!=n:raise ValueError('Channel length mismatch')
        dt=np.diff(np.asarray(seg['time'],dtype=float)) if has_time else np.full(n-1,1/fs)
        if not np.isfinite(dt).all() or np.any(dt<=0):raise ValueError('Time must increase strictly within each range')
        dur=float(dt.sum())
        if not math.isfinite(dur) or dur<=0:raise ValueError('Invalid exposure duration')
        durations.append(dur)
        if has_speed:
            speed=np.asarray(seg['speed'],dtype=float)
            if not np.isfinite(speed).all() or np.any(speed<0):raise ValueError('Speed must be finite nonnegative m/s (distance magnitude)')
            dist=float(np.dot(speed[:-1],dt))/1609.344
            if not math.isfinite(dist):raise ValueError('Invalid distance integral')
        else:dist=None
        distances.append(dist);load.append(torque[:-1]);weights.append(dt)
        y=torque*factor
        if not np.isfinite(y).all():raise ValueError('Stress conversion overflow')
        if has_rpm and not np.isfinite(np.asarray(seg['rpm'],dtype=float)).all():raise ValueError('RPM must be finite')
        samples.append(y)
    rpm=np.concatenate([np.asarray(s['rpm'],dtype=float) for s in segments]) if has_rpm else None
    gear=np.concatenate([np.asarray(s['gear'],dtype=object) for s in segments]) if has_gear else None
    if gear is not None and len(set(gear))>500:raise ValueError('Gear must be a categorical channel (max 500 distinct labels)')
    # Assign monotonically increasing local IDs; source base rows are retained in metadata.
    offsets=np.cumsum([0]+[len(y) for y in samples]).tolist()
    def stream(indexes):
        for j in indexes:
            for i,x in enumerate(samples[j],offsets[j]):
                if i%4096==0:check_cancel(cancel)
                yield i,float(x)
    def counted(indexes,join):
        if join:yield from cycles(stream(indexes))
        else:
            for j in indexes:yield from cycles(stream([j]))
    def records(indexes,join):
        for a,b,w in counted(indexes,join):
            amp=abs(a[1]-b[1])/2
            if not amp:continue
            mean=a[1]/2+b[1]/2
            if ultimate is not None:
                denominator=1-abs(mean)/ultimate
                if denominator<=0:raise ValueError('Cycle absolute mean reaches ultimate limit; Goodman correction invalid')
                amp/=denominator
            if not math.isfinite(amp):raise ValueError('Nonfinite corrected amplitude')
            yield max(a[0],b[0]),amp,w,[m.damage(amp,w) for m in models]
    def stats(indexes,join):
        count=peak=0.;damage=[0.]*len(models)
        for _,a,w,ds in records(indexes,join):
            count+=w;peak=max(peak,a)
            for i,d in enumerate(ds):damage[i]+=d
        if not all(map(math.isfinite,damage)):raise ValueError('Accumulated damage overflow')
        return count,peak,damage
    allids=list(range(len(samples))); count,peak,dam=stats(allids,continuous)
    report=Report();summary=[];model_rows=[]
    def summarize(name,ids,values):
        c,p,ds=values;sec=sum(durations[j] for j in ids);mi=sum(distances[j] for j in ids) if has_speed else None
        if not math.isfinite(sec) or (mi is not None and not math.isfinite(mi)):raise ValueError('Combined exposure outside numeric range')
        for m,d in zip(models,ds):
            if not math.isfinite(d*3600/sec) or (mi and not math.isfinite(d/mi)):raise ValueError('Normalized damage outside numeric range')
            eq=m.equivalent(d,c) if c else 0.
            model_rows.append([name,m.name,c,d,eq,d*3600/sec,d/mi if mi else ''])
        summary.append([name,sum(len(samples[j]) for j in ids),sec,mi if mi is not None else '',c,ds[0],models[0].equivalent(ds[0],c) if c else 0.,p,ds[0]*3600/sec,ds[0]/mi if mi else '',float(min(samples[j].min() for j in ids)),float(max(samples[j].max() for j in ids))])
    summarize('Combined',allids,(count,peak,dam))
    for j,seg in enumerate(segments):
        check_cancel(cancel);summarize(f'Rows {seg["first"]}:{seg["last"]}',[j],stats([j],False) if len(segments)>1 else (count,peak,dam))
    report.add('duty_cycle_comparison',['range','samples','duration_s','distance_miles','weighted_cycles','primary_miner_damage',f'equivalent_amplitude_{basis}',f'max_corrected_amplitude_{basis}','damage_per_hour','damage_per_mile',f'min_{basis}',f'max_{basis}'],summary)
    report.add('sn_model_comparison',['range','model','weighted_cycles','damage',f'equivalent_amplitude_{basis}','damage_per_hour','damage_per_mile'],model_rows)
    # Time-weighted signed torque distribution and exact threshold exceedance.
    lv=np.concatenate(load);wv=np.concatenate(weights);total_sec=float(wv.sum());edges=_edges(float(lv.min()),float(lv.max()),bins)
    hist,_=np.histogram(lv,bins=edges,weights=wv)
    report.add('load_duration',['torque_lower_Nm','torque_upper_Nm','seconds','percent_time'],[[float(edges[i]),float(edges[i+1]),float(v),100*float(v)/total_sec] for i,v in enumerate(hist)])
    ab=np.abs(lv);order=np.argsort(ab);ab=ab[order]; suffix=np.concatenate((np.cumsum(wv[order][::-1])[::-1],[0.]));thresholds=np.linspace(0,float(ab[-1]),bins+1)
    report.add('absolute_load_exceedance',['torque_threshold_Nm','seconds_at_or_above','percent_time'],[[float(t),float(suffix[np.searchsorted(ab,t,side='left')]),float(suffix[np.searchsorted(ab,t,side='left')])*100/total_sec] for t in thresholds])
    # One second pass: RPM/gear damage and fatigue-equivalent amplitude blocks.
    ae=np.linspace(0,peak if peak else 1.,bins+1); bc=np.zeros(bins);bd=np.zeros(bins)
    re=_edges(float(rpm.min()),float(rpm.max()),bins) if has_rpm else None;rc=np.zeros(bins);rd=np.zeros(bins);ge={};joint={}
    for endpoint,a,w,ds in records(allids,continuous):
        d=ds[0];i=_bin(a,ae);bc[i]+=w;bd[i]+=d
        if has_rpm:
            r=_bin(rpm[endpoint],re);rc[r]+=w;rd[r]+=d
        if has_gear:
            g=str(gear[endpoint]);v=ge.setdefault(g,[0.,0.]);v[0]+=w;v[1]+=d
        if has_rpm and has_gear:
            v=joint.setdefault((r,g),[0.,0.]);v[0]+=w;v[1]+=d
    if has_rpm:report.add('damage_vs_rpm',['rpm_lower','rpm_upper','weighted_cycles','damage'],[[float(re[i]),float(re[i+1]),float(rc[i]),float(rd[i])] for i in range(bins)])
    if has_gear:report.add('damage_vs_gear',['gear_at_later_endpoint','weighted_cycles','damage'],[[g,*ge[g]] for g in sorted(ge)])
    if has_gear and has_rpm:report.add('damage_vs_rpm_and_gear',['rpm_lower','rpm_upper','gear_at_later_endpoint','weighted_cycles','damage'],[[float(re[r]),float(re[r+1]),g,*v] for (r,g),v in sorted(joint.items())])
    blocks=[]
    for i,(c,d) in enumerate(zip(bc,bd)):
        if c==0:continue
        target_count=float(c)*repeats*retained;target_damage=float(d)*repeats
        amp=models[0].equivalent(target_damage,target_count)
        flag='CHECK: >= ultimate limit' if ultimate is not None and amp>=ultimate else ('CHECK: exceeds source corrected peak' if amp>peak*(1+1e-12) else '')
        blocks.append([float(ae[i]),float(ae[i+1]),float(c),float(d),target_count,amp,amp/factor,target_damage,models[0].damage(amp,target_count),flag])
    report.add('equivalent_blocks',['corrected_amplitude_lower','corrected_amplitude_upper','measured_weighted_cycles','measured_damage','target_weighted_cycles',f'fully_reversed_amplitude_{basis}','equivalent_torque_amplitude_Nm','target_damage','recomputed_damage','warning'],blocks)
    report.metadata=dict(basis=basis,stress_MPa_per_Nm=factor if basis=='MPa' else None,models=[dict(name=m.name,slope=m.slope,reference=m.reference,reference_cycles=m.reference_cycles,points=m.points) for m in models],primary_model=models[0].name,spans=[[s['first'],s['last']] for s in segments],segment_policy='continuous concatenation (explicit; carry residual stack across boundaries)' if continuous else 'independent ranges; flush residual half cycles at each range end',excluded_boundary_intervals=len(segments)-1,exposure_policy='left sample hold within each selected range; no time or distance across range boundaries; last sample has zero exposure',sample_rate_Hz=fs if not has_time else None,timestamps='seconds' if has_time else None,distance='nonnegative speed m/s, left-hold integration, miles' if has_speed else None,cycle_attribution='later reversal endpoint RPM and gear, not closure time or cycle-average operating condition',mean_correction='absolute-mean Goodman-style' if ultimate is not None else 'none',ultimate=ultimate,sn_extrapolation='power law or log-log end segments outside supplied points',block_policy='Miner damage-equivalent fully reversed amplitudes, weighted/fractional counts, NOT an executable chronological test spectrum; no sequence/mean effects beyond selected correction',block_repeats=repeats,retained_fraction=retained,original_data_unchanged=True)
    return report


def weibull_fit(lives, failed, cancel=None):
    """Two-parameter Weibull MLE with right censoring, profiled scale."""
    import numpy as np
    from scipy.optimize import brentq
    from scipy.special import logsumexp
    t=np.asarray(lives,dtype=float);f=np.asarray(failed)
    if t.ndim!=1 or f.shape!=t.shape or not 2<=len(t)<=MAX_SAMPLES or not np.isfinite(t).all() or np.any(t<=0) or not np.isin(f,[0,1]).all():raise ValueError('Positive finite lives and failure flags 1 (failure) or 0 (right censored) required')
    n=int(f.sum())
    if n<2:raise ValueError('At least two failures required for a two-parameter fit')
    logs=np.log(t);center=float(logs.max());x=logs-center;xf=float(x[f.astype(bool)].mean())
    def score(k):
        check_cancel(cancel);z=k*x;w=np.exp(z-logsumexp(z));return 1/k+xf-float(np.dot(w,x))
    lo,hi=1e-4,1e4
    if score(lo)<=0 or score(hi)>=0:raise ValueError('No finite identifiable Weibull shape within numerical bounds; check failures/censoring')
    k=float(brentq(score,lo,hi));logeta=center+(float(logsumexp(k*x))-math.log(n))/k;eta=math.exp(logeta)
    if not math.isfinite(eta):raise ValueError('Weibull scale overflow')
    def quantile(p):return math.exp(logeta+math.log(-math.log1p(-p))/k)
    report=Report();report.add('weibull_fit',['metric','value'],[['specimens',len(t)],['failures',n],['right_censored',len(t)-n],['shape_beta',k],['scale_eta',eta],['B1',quantile(.01)],['B10',quantile(.1)],['B50',quantile(.5)],['B90',quantile(.9)]])
    report.add('weibull_quantiles',['failure_probability','life'],[[p/100,quantile(p/100)] for p in range(1,100)])
    report.metadata=dict(method='two-parameter Weibull maximum likelihood with right censoring',life_units='same as input',confidence_intervals='not calculated',assumptions='independent specimens; common life distribution; noninformative right censoring; no location parameter; extrapolated quantiles not a warranty/life certification')
    return report
