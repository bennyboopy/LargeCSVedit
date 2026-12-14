"""Versioned, read-only CSV analysis pipelines. No arbitrary code execution."""
import csv
import hashlib
import html
import json
import math
import os
import re
import shutil
import tempfile
from pathlib import Path
from datetime import datetime, timezone

from signal_tools import calculate, sample_rate, MODES, MAX_SAMPLES
from durability_tools import Model, analyze, shaft_factor

SCHEMA = 1
MAX_CELLS = 8_000_000
TRANSFORMS = set(MODES) - {'FFT amplitude', 'PSD (Welch)'}
OPS = {'scale', 'statistics', 'signal', 'fatigue', 'export'}


def check(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Cancelled')


def number(x, name, positive=False):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or (positive and x <= 0):
        raise ValueError(f'{name}: finite numeric value required' + (' (>0)' if positive else ''))
    return float(x)


def fields(obj, allowed, required):
    if not isinstance(obj, dict) or set(obj)-set(allowed) or set(required)-set(obj):
        raise ValueError(f'Invalid fields; required {sorted(required)}, allowed {sorted(allowed)}')


def label(x):
    if not isinstance(x,str) or not x.strip() or len(x)>256: raise ValueError('Nonempty channel name required')
    return x


def validate(template):
    fields(template, ('schema','name','sample_rate_hz','time_channel','time_scale','steps'), ('schema','name','steps'))
    if type(template['schema']) is not int or template['schema']!=SCHEMA: raise ValueError('Unsupported template schema')
    label(template['name'])
    if ('sample_rate_hz' in template)==('time_channel' in template): raise ValueError('Specify exactly one timebase: sample_rate_hz or time_channel')
    raw=set(); derived=set(); ids=set()
    if 'sample_rate_hz' in template:
        number(template['sample_rate_hz'],'sample rate',True)
        if 'time_scale' in template: raise ValueError('time_scale requires time_channel')
    else:
        raw.add(label(template['time_channel']));number(template.get('time_scale',1),'time scale',True)
    steps=template['steps']
    if not isinstance(steps,list) or not 1<=len(steps)<=50: raise ValueError('Use 1–50 steps')
    def input_name(x, original=False):
        x=label(x)
        if x in derived:
            if original: raise ValueError('Fatigue must use original raw channels, not derived data')
        else:raw.add(x)
    def output_name(x):
        x=label(x)
        if x in raw or x in derived: raise ValueError('Derived channel must have a unique name')
        derived.add(x)
    for step in steps:
        if not isinstance(step,dict) or step.get('op') not in OPS:raise ValueError('Unknown step operation')
        op=step['op']; name=step.get('id')
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}',name) or name.lower() in ids:raise ValueError('Step IDs must be unique, case-insensitive ASCII identifiers')
        ids.add(name.lower());base={'id','op'}
        if op=='scale':
            fields(step,base|{'channel','output','factor','offset'},base|{'channel','output','factor'})
            input_name(step['channel']);number(step['factor'],'factor');number(step.get('offset',0),'offset');output_name(step['output'])
        elif op=='statistics':
            fields(step,base|{'channel'},base|{'channel'});input_name(step['channel'])
        elif op=='signal':
            fields(step,base|{'channel','mode','p','q','output'},base|{'channel','mode'});input_name(step['channel'])
            if step['mode'] not in MODES:raise ValueError('Unknown signal mode')
            number(step.get('p',0),'p');number(step.get('q',0),'q')
            if 'output' in step:
                if step['mode'] not in TRANSFORMS:raise ValueError('Spectra cannot become time channels')
                output_name(step['output'])
        elif op=='export':
            fields(step,base|{'channels'},base|{'channels'});channels=step['channels']
            if not isinstance(channels,list) or not channels or any(not isinstance(x,str) for x in channels) or len(set(channels))!=len(channels):raise ValueError('Choose unique export channels')
            for x in channels:input_name(x)
        else:
            fields(step,base|{'channel','rpm','gear','speed','slope','reference','reference_cycles','ultimate','bins','repeats','retained','shaft'},base|{'channel','slope','reference','reference_cycles'})
            for k in ('channel','rpm','gear','speed'):
                if k in step:input_name(step[k],True)
            for k in ('slope','reference','reference_cycles','ultimate','repeats','retained'):
                if k in step:number(step[k],k,True)
            if step.get('retained',1)>1:raise ValueError('retained must be <=1')
            if type(step.get('bins',20)) is not int or not 2<=step.get('bins',20)<=200:raise ValueError('bins must be 2–200')
            if 'shaft' in step:
                sh=step['shaft'];fields(sh,('outer_mm','inner_mm','kt'),('outer_mm',));shaft_factor(number(sh['outer_mm'],'outer',True),number(sh.get('inner_mm',0),'inner'),number(sh.get('kt',1),'kt',True))
    if not raw:raise ValueError('No raw input channels')
    return raw,derived


def preset(kind='Signal and fatigue'):
    steps=[{'id':'stats','op':'statistics','channel':'Torque'}, {'id':'spectrum','op':'signal','channel':'Torque','mode':'FFT amplitude'}]
    if kind=='Signal and fatigue':steps.append({'id':'fatigue','op':'fatigue','channel':'Torque','slope':5,'reference':100,'reference_cycles':1000000})
    if kind=='Filter and export':steps=[{'id':'filtered','op':'signal','channel':'Torque','mode':'Low-pass','p':50,'output':'Torque_filtered'},{'id':'export','op':'export','channels':['Torque','Torque_filtered']}]
    return {'schema':1,'name':kind,'sample_rate_hz':1000,'steps':steps}


def load_csv(path, raw, derived, categorical, cancel):
    import numpy as np
    from array import array
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.reader(f,strict=True); headers=next(reader,None)
        if not headers or len(set(headers))!=len(headers):raise ValueError('Missing or duplicate CSV headers')
        if raw-set(headers):raise ValueError('Missing channels: '+', '.join(sorted(raw-set(headers))))
        if derived.intersection(headers):raise ValueError('Derived channel conflicts with source header')
        names=sorted(raw); indices=[headers.index(x) for x in names]
        data={x:[] if x in categorical else array('d') for x in names}
        count=0
        for row in reader:
            check(cancel);count+=1
            if count>MAX_SAMPLES or count*(len(raw)+len(derived))>MAX_CELLS:raise ValueError('Sample or numeric-cell budget exceeded')
            if len(row)!=len(headers):raise ValueError(f'CSV row {count+1}: inconsistent width')
            for k,i in zip(names,indices):
                try:
                    if k in categorical:
                        v=row[i]
                        if not v or v.startswith('='):raise ValueError()
                    else:
                        v=float(row[i]);
                        if not math.isfinite(v):raise ValueError()
                    data[k].append(v)
                except ValueError:raise ValueError(f'CSV row {count+1}: invalid value in {k}') from None
        if count<2:raise ValueError('At least two samples required')
    return {k:np.asarray(v,dtype=object if k in categorical else float) for k,v in data.items()},count


def write_csv(path, headers, rows, cancel):
    with open(path,'w',encoding='utf-8',newline='') as f:
        writer=csv.writer(f);writer.writerow(headers)
        for i,row in enumerate(rows):
            if i%1024==0:check(cancel)
            writer.writerow(row)
    check(cancel)


def atomic_json(path,obj):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(obj,indent=2,allow_nan=False),encoding='utf-8');os.replace(tmp,path)


def digest(path,cancel):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            check(cancel);h.update(chunk)
    return h.hexdigest()


def execute_file(path, target, template, raw, derived, cancel, progress):
    import numpy as np
    steps=template['steps'];cat={s['gear'] for s in steps if s['op']=='fatigue' and 'gear' in s}
    initial=path.stat(); sha=digest(path,cancel)
    data,n=load_csv(path,raw,derived,cat,cancel)
    end=path.stat()
    if (initial.st_size,initial.st_mtime_ns)!=(end.st_size,end.st_mtime_ns):raise ValueError('Source changed during read')
    if 'time_channel' in template and template['time_channel'] in cat:raise ValueError('Time channel cannot be categorical')
    t=data[template['time_channel']]*template.get('time_scale',1) if 'time_channel' in template else None
    if t is not None and (not np.isfinite(t).all() or np.any(np.diff(t)<=0)):raise ValueError('Time channel must be finite and strictly increasing')
    fs=template.get('sample_rate_hz'); results=[]
    def numeric(name):
        a=data[name]
        if a.dtype.kind not in 'fiu' or not np.isfinite(a).all():raise ValueError('Numeric channel required: '+name)
        return a
    for step in steps:
        check(cancel); op=step['op'];name=step['id'];progress(name)
        if op=='scale':
            a=numeric(step['channel'])*step['factor']+step.get('offset',0)
            if not np.isfinite(a).all():raise ValueError('Scale overflow')
            data[step['output']]=a; result={'step':name,'derived':step['output']}
        elif op=='statistics':
            a=numeric(step['channel']); stats={'count':len(a),'min':float(a.min()),'max':float(a.max()),'mean':float(a.mean()),'std_population':float(a.std()),'rms':float(np.sqrt(np.mean(a*a)))}
            atomic_json(target/('step_'+name+'.json'),stats);result={'step':name,**stats}
        elif op=='signal':
            rate=sample_rate(t) if t is not None else fs
            x,a,xlabel,ylabel=calculate(numeric(step['channel']),rate,step['mode'],step.get('p',0),step.get('q',0))
            if not np.isfinite(a).all():raise ValueError('Non-finite signal result')
            if 'output' in step:data[step['output']]=a
            write_csv(target/('step_'+name+'.csv'),[xlabel,ylabel],zip(x,a),cancel);result={'step':name,'points':len(a),'sample_rate_hz':rate}
        elif op=='export':
            channels=step['channels'];write_csv(target/('step_'+name+'.csv'),['Source sample']+channels,((i+1,*r) for i,r in enumerate(zip(*(data[k] for k in channels)))),cancel);result={'step':name,'rows':n}
        else:
            seg={'first':1,'last':n,'torque':numeric(step['channel'])}
            if t is not None:seg['time']=t
            for k in ('rpm','speed','gear'):
                if k in step:seg[k]=data[step[k]] if k=='gear' else numeric(step[k])
            model=Model(name,step['slope'],step['reference'],step['reference_cycles']); factor=shaft_factor(**step['shaft']) if 'shaft' in step else 1.
            report=analyze([seg],[model],fs=fs,ultimate=step.get('ultimate'),bins=step.get('bins',20),factor=factor,basis='MPa' if 'shaft' in step else 'Nm',repeats=step.get('repeats',1),retained=step.get('retained',1),cancel=cancel)
            report.metadata.update(source=str(path),template_step=step,source_sha256=sha,original_samples=True)
            report.export(target/('step_'+name+'.zip'));result={'step':name,'damage':float(report.tables['duty_cycle_comparison'][1][0][5])}
        check(cancel);results.append(result)
    return {'source_sha256':sha,'samples':n,'steps':results}


def run_batch(paths, output, template, cancel=None, progress=None, stop_on_error=False):
    raw,derived=validate(template);paths=[Path(p).resolve() for p in paths]
    if not paths or len(set(paths))!=len(paths) or any(p.suffix.lower()!='.csv' for p in paths):raise ValueError('Select unique CSV files')
    if not Path(output).is_dir():raise ValueError('Select an existing output directory')
    notify=progress or (lambda _:None)
    root=Path(tempfile.mkdtemp(prefix='LargeCSV_batch_',dir=output));manifest={'schema':SCHEMA,'template':template,'started_utc':datetime.now(timezone.utc).isoformat(),'status':'running','requested_sources':[str(p) for p in paths],'files':[]}
    atomic_json(root/'manifest.json',manifest)
    for i,path in enumerate(paths,1):
        if cancel is not None and cancel.is_set():break
        stage=root/f'.file_{i:05d}.partial';target=root/f'file_{i:05d}';entry={'source':str(path)}
        try:
            stage.mkdir();detail=execute_file(path,stage,template,raw,derived,cancel,lambda s:notify(f'{i}/{len(paths)} {path.name}: {s}'))
            check(cancel);stage.rename(target);entry.update(status='success',folder=target.name,**detail)
        except InterruptedError as exc:entry.update(status='cancelled',error=str(exc))
        except Exception as exc:entry.update(status='failed',error=str(exc))
        finally:shutil.rmtree(stage,ignore_errors=True)
        manifest['files'].append(entry);atomic_json(root/'manifest.json',manifest)
        if entry['status']=='cancelled' or (stop_on_error and entry['status']=='failed'):break
    cancelled=(cancel is not None and cancel.is_set()) or any(e['status']=='cancelled' for e in manifest['files'])
    manifest['status']='cancelled' if cancelled else ('completed_with_errors' if any(e['status']=='failed' for e in manifest['files']) else 'completed')
    manifest['unprocessed']=[str(x) for x in paths[len(manifest['files']):]];manifest['finished_utc']=datetime.now(timezone.utc).isoformat();atomic_json(root/'manifest.json',manifest)
    lines=['<!doctype html><meta charset="utf-8"><title>Batch analysis</title><h1>Batch analysis</h1>',f'<p>{html.escape(template["name"])} — {manifest["status"]}</p><table border="1"><tr><th>Source</th><th>Status</th><th>Details</th></tr>']
    for e in manifest['files']:
        lines.append('<tr><td>'+html.escape(e['source'])+'</td><td>'+e['status']+'</td><td>'+html.escape(e.get('error',json.dumps(e.get('steps',[]))))+'</td></tr>')
    lines.append('</table><p>See manifest.json for settings and provenance.</p>');(root/'report.html').write_text('\n'.join(lines),encoding='utf-8')
    return root,manifest
