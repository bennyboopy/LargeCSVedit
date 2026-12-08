"""Streaming rainflow counting, with disk-backed cycle records and source row IDs."""
import csv, json, math, sqlite3, tempfile, re
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

GROUPS = ('overall','positive_only','negative_only')

def turning_points(samples):
    first = prev = None
    direction = 0
    for p in samples:
        if prev is None:
            first = prev = p
            yield p
            continue
        if p[1] == prev[1]:
            continue
        d = 1 if p[1] > prev[1] else -1
        if direction and d != direction:
            yield prev
        direction = d
        prev = p
    if prev is not None and prev != first:
        yield prev

def cycles(samples):
    stack=[]
    for p in turning_points(samples):
        stack.append(p)
        while len(stack)>=3:
            a,b=stack[-3:-1]
            if abs(stack[-1][1]-b[1]) < abs(b[1]-a[1]): break
            if len(stack)==3:
                yield a,b,.5
                del stack[0]
            else:
                yield a,b,1.
                del stack[-3:-1]
    for a,b in zip(stack,stack[1:]): yield a,b,.5

def parse_ref(text):
    m=re.fullmatch(r'\s*([A-Za-z]+)([1-9]\d*)\s*',text)
    if not m: raise ValueError('Use a cell address such as D15.')
    col=0
    for c in m[1].upper(): col=col*26+ord(c)-64
    return int(m[2]),col-1

def validate(m,ref,n,ultimate,bins):
    if any(v is not None for v in (m,ref,n)) and not all(v is not None and math.isfinite(v) and v>0 for v in (m,ref,n)):
        raise ValueError('Enter all three positive S-N inputs, or leave all blank.')
    if ultimate is not None and (not math.isfinite(ultimate) or ultimate<=0): raise ValueError('Ultimate torque must be positive.')
    if not 1<=bins<=1000: raise ValueError('Bins must be 1–1000.')

class Result:
    def __init__(self):
        self.tmp=tempfile.TemporaryDirectory(); self.conn=sqlite3.connect(str(Path(self.tmp.name)/'cycles.db'))
        self.conn.execute('CREATE TABLE cycles (start_row INT,end_row INT,start REAL,end REAL,range REAL,amplitude REAL,mean REAL,count REAL,corrected REAL,damage REAL,grp TEXT)')
        self.summary={}; self.hist={}; self.meta={}
    def close(self): self.conn.close(); self.tmp.cleanup()
    def export(self,folder):
        folder=Path(folder); folder.mkdir(parents=True,exist_ok=True)
        for group in GROUPS:
            sql='SELECT start_row,end_row,start,end,range,amplitude,mean,count,corrected,damage FROM cycles'; args=()
            if group!='overall': sql+=' WHERE grp=?'; args=(group,)
            with (folder/f'{group}_cycles.csv').open('w',newline='',encoding='utf-8') as f:
                w=csv.writer(f); w.writerow(['start_row','end_row','start','end','range','amplitude','mean','count','corrected_amplitude','damage']); w.writerows(self.conn.execute(sql,args))
            with (folder/f'{group}_summary.csv').open('w',newline='',encoding='utf-8') as f:
                w=csv.writer(f); w.writerow(['metric','value']); w.writerows(self.summary[group].items())
            with (folder/f'{group}_amplitude_histogram.csv').open('w',newline='',encoding='utf-8') as f:
                w=csv.writer(f); w.writerow(['bin_min','bin_max','cycle_count']); w.writerows(self.hist[group])
        (folder/'analysis_metadata.json').write_text(json.dumps(self.meta,indent=2),encoding='utf-8')

def analyze(db,start,col,end,m=None,ref=None,n=None,ultimate=None,bins=20,gaps='reject',progress=None):
    validate(m,ref,n,ultimate,bins)
    if not 1<=start<=end<=db.row_count() or not 0<=col<len(db.headers): raise ValueError('Cell or end row outside matrix.')
    if gaps not in ('reject','split'): raise ValueError('Invalid gap policy')
    result=Result(); valid=missing=0
    try:
        # A gap ends the current independent signal segment; no synthetic bridging.
        def samples():
            nonlocal valid,missing
            for pos,(raw,) in enumerate(db.conn.execute('SELECT data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?', (end-start+1,start-1)),start):
                row=json.loads(raw)
                try:
                    x=float(row[col]); assert math.isfinite(x)
                except (ValueError,TypeError,IndexError,OverflowError,AssertionError):
                    missing+=1
                    if gaps=='reject': raise ValueError(f'Invalid torque at data row {pos}. Adjust range or select Split at gaps.')
                    yield None
                else:
                    valid+=1; yield (pos,x)
                if progress and (pos-start)%10000==0: progress(pos-start+1)
        from itertools import groupby
        batch=[]
        for good, segment in groupby(samples(),key=lambda p:p is not None):
            if not good: continue
            for a,b,w in cycles(segment):
                rng=abs(a[1]-b[1]); amp=rng/2; mean=a[1]/2+b[1]/2
                if not rng: continue
                denom=1-abs(mean)/ultimate if ultimate else 1
                corr=amp/denom if denom>0 else math.inf
                try: damage=w*(corr/ref)**m/n if m is not None else None
                except OverflowError: damage=math.inf
                grp='positive_only' if min(a[1],b[1])>=0 else 'negative_only' if max(a[1],b[1])<=0 else 'cross_zero'
                batch.append((a[0],b[0],a[1],b[1],rng,amp,mean,w,corr,damage,grp))
                if len(batch)>=5000:
                    result.conn.executemany('INSERT INTO cycles VALUES (?,?,?,?,?,?,?,?,?,?,?)',batch); batch.clear()
        result.conn.executemany('INSERT INTO cycles VALUES (?,?,?,?,?,?,?,?,?,?,?)',batch); result.conn.commit()
        if valid<3: raise ValueError('Need at least 3 valid torque samples.')
        for group in GROUPS:
            where='' if group=='overall' else ' WHERE grp=?'; args=() if not where else (group,)
            rec,total,mr,ma,mean,mc,damage=result.conn.execute('SELECT COUNT(*),COALESCE(SUM(count),0),COALESCE(MAX(range),0),COALESCE(MAX(amplitude),0),SUM(mean*count),COALESCE(MAX(corrected),0),SUM(damage) FROM cycles'+where,args).fetchone()
            damage=(damage or 0.) if m is not None else None
            teq=ref*(damage*n/total)**(1/m) if m is not None and total else (0. if m is not None else None)
            result.summary[group]=dict(n_closed_and_half_cycles=rec,total_cycle_count=total,max_range=mr,max_amplitude=ma,mean_of_cycle_means=mean/total if total else 0,max_corrected_amplitude=mc,total_damage=damage,equivalent_torque_amplitude=teq)
            counts=[0.]*bins
            if ma:
                for amp,w in result.conn.execute('SELECT amplitude,count FROM cycles'+where,args): counts[min(bins-1,int(amp/ma*bins))]+=w
            result.hist[group]=[(i*ma/bins,(i+1)*ma/bins,w) for i,w in enumerate(counts)] if ma else []
        result.meta=dict(start_row=start,end_row=end,column=col+1,channel=db.headers[col],valid_samples=valid,invalid_samples=missing,gap_policy=gaps,sn_slope=m,ref_torque=ref,ref_cycles=n,ultimate_torque=ultimate,bins=bins,filter_policy='all base rows; filter ignored',mean_correction='absolute mean Goodman-style')
        return result
    except BaseException:
        result.close(); raise

def open_rainflow(app):
    if not app.db.conn or not app.db.row_count() or not app.db.headers:
        messagebox.showinfo('Rainflow','Load a matrix first.'); return
    from csv_matrix_editor import excel_col_name
    win=tk.Toplevel(app); win.title('Torque rainflow fatigue'); win.geometry('940x680'); win.transient(app); win.grab_set()
    frame=ttk.Frame(win,padding=10); frame.pack(fill='x')
    rect=app.normalized_selection(); r=app.active_row if app.active_row is not None else 0; c=app.active_col or 0
    if rect and rect[1]==rect[3]: r,c=rect[:2]
    defaults=[f'{excel_col_name(c)}{r+1}',str(rect[2]+1 if rect and rect[1]==rect[3] and rect[2]>rect[0] else app.db.row_count()),'', '', '', '', '20']
    labels=['Torque start cell','Last data row','S-N slope m','Reference torque amplitude','Reference cycles','Ultimate torque (optional)','Histogram bins']
    vars=[tk.StringVar(value=v) for v in defaults]
    for i,(label,var) in enumerate(zip(labels,vars)):
        ttk.Label(frame,text=label).grid(row=i//2,column=(i%2)*2,sticky='w',padx=4,pady=4)
        ttk.Entry(frame,textvariable=var,width=19).grid(row=i//2,column=(i%2)*2+1,sticky='w')
    gap=tk.StringVar(value='reject'); ttk.Label(frame,text='Invalid samples').grid(row=3,column=2,sticky='w'); ttk.Combobox(frame,textvariable=gap,values=['reject','split'],state='readonly',width=17).grid(row=3,column=3)
    ttk.Label(win,text='Data row 1 is the first row below the optional CSV header. Filters are ignored; use original chronological order.\nTorque units must be consistent. Leave all three S-N fields blank for cycle counting only.',padding=8).pack(fill='x')
    note=tk.StringVar(value='Select any torque starting cell or type its address.'); ttk.Label(win,textvariable=note,padding=8,wraplength=880).pack(fill='x')
    cols=('Group','Cycles','Max range','Max amplitude','Damage','Equivalent amplitude')
    tree=ttk.Treeview(win,columns=cols,show='headings',height=4)
    for k in cols: tree.heading(k,text=k); tree.column(k,width=140)
    tree.pack(fill='x',padx=8)
    canvas=tk.Canvas(win,bg='white',height=240); canvas.pack(fill='both',expand=True,padx=8,pady=8)
    state={'result':None}; group=tk.StringVar(value='overall')
    def draw(*_):
        canvas.delete('all'); res=state['result']
        if not res:return
        hist=res.hist[group.get()]; w=max(200,canvas.winfo_width()); h=max(150,canvas.winfo_height()); top=max((x[2] for x in hist),default=0) or 1
        canvas.create_text(w/2,12,text='Torque amplitude histogram – weighted cycle count')
        canvas.create_line(50,30,50,h-35,w-20,h-35)
        if not hist:return
        bw=(w-70)/len(hist)
        for i,(lo,hi,count) in enumerate(hist): canvas.create_rectangle(50+i*bw,h-35-count/top*(h-70),50+(i+1)*bw,h-35,fill='#4682b4',outline='')
        canvas.create_text(25,30,text=f'{top:.3g}'); canvas.create_text(50,h-18,text='0'); canvas.create_text(w-30,h-18,text=f'{hist[-1][1]:.4g}')
    def run():
        try:
            start,col=parse_ref(vars[0].get()); end=int(vars[1].get()); opts=[float(v.get()) if v.get().strip() else None for v in vars[2:6]]
            note.set('Counting original samples (no plot downsampling)...'); win.update_idletasks()
            res=analyze(app.db,start,col,end,*opts,bins=int(vars[6].get()),gaps=gap.get(),progress=lambda n:(note.set(f'Processed {n:,} rows'),win.update_idletasks()))
            if state['result']:state['result'].close()
            state['result']=res; tree.delete(*tree.get_children())
            for g,s in res.summary.items():
                vals=[s[k] for k in ('total_cycle_count','max_range','max_amplitude','total_damage','equivalent_torque_amplitude')]
                tree.insert('','end',values=[g]+['—' if v is None else f'{v:.7g}' for v in vals])
            note.set(f"{res.meta['channel']}: {res.meta['valid_samples']:,} valid samples; {res.meta['invalid_samples']:,} invalid. Export includes individual cycles and source row numbers."); draw()
        except Exception as e:messagebox.showerror('Rainflow',str(e),parent=win)
    def export():
        if not state['result']:return
        folder=filedialog.askdirectory(parent=win,title='Choose rainflow output folder')
        if folder:
            try:state['result'].export(folder); note.set('Exported cycle tables, summaries, histograms and metadata.')
            except Exception as e:messagebox.showerror('Export',str(e),parent=win)
    def close():
        if state['result']:state['result'].close()
        win.destroy()
    bar=ttk.Frame(win,padding=8); bar.pack(fill='x'); ttk.Button(bar,text='Run rainflow',command=run).pack(side='left'); ttk.Button(bar,text='Export results',command=export).pack(side='left',padx=8); cb=ttk.Combobox(bar,textvariable=group,values=GROUPS,state='readonly'); cb.pack(side='left'); cb.bind('<<ComboboxSelected>>',draw); ttk.Button(bar,text='Close',command=close).pack(side='right'); canvas.bind('<Configure>',draw); win.protocol('WM_DELETE_WINDOW',close)
