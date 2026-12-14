"""Read-only signal processing. NumPy/SciPy optional for source users."""
import csv
from contextlib import closing
import json
import math
import sqlite3
import threading
from pathlib import Path

MAX_SAMPLES = 2_000_000


def read_signal(db_path, col, first, last, time_col=None, time_scale=1.0, cancel=None):
    import numpy as np
    n = last-first+1
    if first<1 or not 2<=n<=MAX_SAMPLES: raise ValueError(f'Select 2 to {MAX_SAMPLES:,} samples')
    y=np.empty(n); t=np.empty(n) if time_col is not None else None
    uri=Path(db_path).resolve().as_uri()+'?mode=ro'
    with closing(sqlite3.connect(uri,uri=True)) as c:
        cursor=c.execute('SELECT data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?',(n,first-1))
        count=0
        for i,(raw,) in enumerate(cursor):
            if cancel is not None and cancel.is_set(): raise InterruptedError('Cancelled')
            vals=json.loads(raw)
            try:
                y[i]=float(vals[col])
                if t is not None:t[i]=float(vals[time_col])*time_scale
            except (ValueError,IndexError,TypeError):raise ValueError(f'Missing/non-numeric data at base row {first+i:,}; use raw numeric channels') from None
            count+=1
    if count!=n or not np.isfinite(y).all() or (t is not None and not np.isfinite(t).all()): raise ValueError('Incomplete or non-finite signal')
    return y,t


def sample_rate(t, tolerance=0.001):
    import numpy as np
    d=np.diff(t); dt=float(np.median(d))
    if not math.isfinite(dt) or dt<=0 or np.any(d<=0): raise ValueError('Timestamps must be strictly increasing')
    if np.max(np.abs(d-dt))>tolerance*dt: raise ValueError('Nonuniform timestamps (>0.1% interval variation); resample explicitly before frequency analysis')
    return 1/dt


def calculate(y, fs, mode, p=0.0, q=0.0):
    import numpy as np
    from scipy import signal, integrate, ndimage
    y=np.asarray(y,dtype=float)
    if not math.isfinite(fs) or fs<=0 or y.ndim!=1 or len(y)<2 or not np.isfinite(y).all(): raise ValueError('Invalid sample rate or signal')
    t=np.arange(len(y))/fs
    if mode=='FFT amplitude':
        w=signal.windows.hann(len(y),sym=False); a=np.abs(np.fft.rfft((y-y.mean())*w))*2/w.sum(); a[0]/=2
        if len(y)%2==0:a[-1]/=2
        return np.fft.rfftfreq(len(y),1/fs),a,'Frequency (Hz)','Amplitude (peak, Hann)'
    if mode=='PSD (Welch)':
        f,a=signal.welch(y,fs=fs,nperseg=min(len(y),4096),detrend='constant');return f,a,'Frequency (Hz)','PSD (unit²/Hz)'
    if mode in ('Low-pass','High-pass','Band-pass','Notch'):
        if not 0<p<fs/2:raise ValueError('Cutoff must be between 0 and Nyquist')
        if mode=='Band-pass':
            if not p<q<fs/2:raise ValueError('Upper cutoff must exceed lower cutoff and be below Nyquist')
            sos=signal.butter(4,[p,q],btype='bandpass',fs=fs,output='sos')
        elif mode=='Notch':
            if q<=0:raise ValueError('Notch Q must be positive')
            b,a=signal.iirnotch(p,q,fs);sos=signal.tf2sos(b,a)
        else:sos=signal.butter(4,p,btype='lowpass' if mode=='Low-pass' else 'highpass',fs=fs,output='sos')
        out=signal.sosfiltfilt(sos,y)
    elif mode in ('Moving average','Moving RMS','Moving peak-to-peak'):
        k=int(p)
        if p!=k or not 1<=k<=len(y):raise ValueError('Window must be an integer sample count within the signal')
        if mode=='Moving average':out=ndimage.uniform_filter1d(y,k,mode='nearest')
        elif mode=='Moving RMS':out=np.sqrt(np.maximum(0,ndimage.uniform_filter1d(y*y,k,mode='nearest')))
        else:out=ndimage.maximum_filter1d(y,k,mode='nearest')-ndimage.minimum_filter1d(y,k,mode='nearest')
    elif mode=='Differentiate':out=np.gradient(y,1/fs)
    elif mode=='Integrate':out=integrate.cumulative_trapezoid(y,dx=1/fs,initial=0)
    else:raise ValueError('Unknown analysis')
    return t,out,'Time from first sample (s)',mode

MODES=('FFT amplitude','PSD (Welch)','Low-pass','High-pass','Band-pass','Notch','Moving average','Moving RMS','Moving peak-to-peak','Differentiate','Integrate')


def open_tool(app):
    import tkinter as tk
    from tkinter import ttk,messagebox,filedialog
    import queue
    if not app.db.conn or not app.db.headers or app.db.row_count()<2:
        messagebox.showinfo('Signal processing','Load at least two samples first.',parent=app);return
    try:import numpy as np; import scipy
    except ImportError:
        messagebox.showerror('Signal processing','Install numpy and scipy, or use the portable build.',parent=app);return
    w=tk.Toplevel(app);w.title('Signal processing');w.geometry('900x660');w.transient(app);w.grab_set()
    controls=ttk.Frame(w,padding=8);controls.pack(fill='x')
    labels=[f'{i+1}: {h}' for i,h in enumerate(app.db.headers)]
    fields={}
    def field(label,key,value,options=None):
        r=len(fields);ttk.Label(controls,text=label).grid(row=r,column=0,sticky='w');v=tk.StringVar(value=value);fields[key]=v
        e=ttk.Combobox(controls,textvariable=v,values=options,state='readonly',width=36) if options else ttk.Entry(controls,textvariable=v,width=36)
        e.grid(row=r,column=1,sticky='ew',padx=5,pady=2)
    rect=app.normalized_selection();field('Channel','col',labels[app.active_col],labels);field('Time column (seconds)','time','Manual sample rate',['Manual sample rate']+labels)
    field('First base row','first',str(rect[0]+1 if rect else 1));field('Last base row','last',str(rect[2]+1 if rect and rect[2]>rect[0] else app.db.row_count()))
    field('Manual sample rate (Hz)','fs','1000');field('Operation','mode',MODES[0],MODES);field('Cutoff Hz / window samples','p','10');field('Upper cutoff Hz / notch Q','q','30')
    status=tk.StringVar(value='Raw numeric values only; no implicit interpolation.');ttk.Label(w,textvariable=status).pack(fill='x',padx=10)
    canvas=tk.Canvas(w,bg='white',height=270);canvas.pack(fill='both',expand=True,padx=10,pady=5)
    bar=ttk.Frame(w);bar.pack(fill='x');cancel=threading.Event();messages=queue.Queue();state={'running':False,'result':None,'close':False}
    def draw(result):
        x,y,xlabel,ylabel=result;canvas.delete('all');width=max(300,canvas.winfo_width());height=max(200,canvas.winfo_height());left,top=65,25;right,bottom=width-20,height-40
        xmin,xmax=float(x[0]),float(x[-1]);ymin,ymax=float(np.min(y)),float(np.max(y));dx=xmax-xmin or 1;dy=ymax-ymin or 1
        canvas.create_rectangle(left,top,right,bottom);canvas.create_text(left,10,text=ylabel,anchor='w');canvas.create_text((left+right)/2,height-12,text=xlabel);canvas.create_text(left-5,top,text=f'{ymax:.4g}',anchor='e');canvas.create_text(left-5,bottom,text=f'{ymin:.4g}',anchor='e');canvas.create_text(left,bottom+12,text=f'{xmin:.4g}');canvas.create_text(right,bottom+12,text=f'{xmax:.4g}')
        # Preserve extrema within each display bucket.
        step=max(1,math.ceil(len(x)/max(1,right-left)));indices=[]
        for i in range(0,len(x),step):
            z=y[i:i+step];indices.extend(sorted({i,i+int(np.argmin(z)),i+int(np.argmax(z)),i+len(z)-1}))
        pts=[(left+(float(x[i])-xmin)/dx*(right-left),bottom-(float(y[i])-ymin)/dy*(bottom-top)) for i in indices]
        if len(pts)>1:canvas.create_line(*pts,fill='#1768a5')
    def start():
        if state['running']:return
        try:
            col=labels.index(fields['col'].get());time=fields['time'].get();tc=None if time=='Manual sample rate' else labels.index(time);first=int(fields['first'].get());last=int(fields['last'].get());fs=float(fields['fs'].get()) if tc is None else None;mode=fields['mode'].get();p=float(fields['p'].get());q=float(fields['q'].get())
            if last>app.db.row_count():raise ValueError('End row outside dataset')
        except Exception as e:messagebox.showerror('Signal processing',str(e),parent=w);return
        path=app.db.db_path;cancel.clear();state.update(running=True,result=None);run.configure(state='disabled');export.configure(state='disabled');status.set('Processing…')
        def worker():
            try:
                y,t=read_signal(path,col,first,last,tc,cancel=cancel);rate=sample_rate(t) if t is not None else fs
                if cancel.is_set():raise InterruptedError('Cancelled')
                result=calculate(y,rate,mode,p,q)
                if cancel.is_set():raise InterruptedError('Cancelled')
                messages.put(('ok',result))
            except Exception as e:messages.put(('error',str(e)))
        threading.Thread(target=worker,daemon=True).start();w.after(100,poll)
    def poll():
        try:kind,value=messages.get_nowait()
        except queue.Empty:w.after(100,poll);return
        state['running']=False;run.configure(state='normal')
        if state['close']:w.destroy();return
        if kind=='ok':state['result']=value;draw(value);status.set(f'Complete: {len(value[0]):,} output points');export.configure(state='normal')
        else:status.set(value)
    def save():
        result=state['result']
        if result is None:return
        path=filedialog.asksaveasfilename(parent=w,defaultextension='.csv',filetypes=[('CSV','*.csv')])
        if path:
            try:
                with open(path,'w',newline='',encoding='utf-8') as f:
                    writer=csv.writer(f);writer.writerow(result[2:]);writer.writerows(zip(result[0],result[1]))
            except Exception as e:messagebox.showerror('Export',str(e),parent=w)
    def close():
        if state['running']:state['close']=True;cancel.set();status.set('Cancelling…')
        else:w.destroy()
    run=ttk.Button(bar,text='Run',command=start);run.pack(side='left');ttk.Button(bar,text='Cancel analysis',command=cancel.set).pack(side='left');export=ttk.Button(bar,text='Export CSV',command=save,state='disabled');export.pack(side='left');ttk.Button(bar,text='Close',command=close).pack(side='right');w.protocol('WM_DELETE_WINDOW',close)
