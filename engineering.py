"""Read-only streaming engineering analysis; standard library only."""
import math, json, re, csv, tkinter as tk
from tkinter import ttk, messagebox, filedialog


def detect_time(headers):
    for i, h in enumerate(headers):
        if re.match(r'^\s*(time|timestamp|elapsed[ _]time|t)(?:\s|_|\[|\(|$)', h, re.I):
            unit = re.search(r'\b(ms|us|µs|ns|min|s)\b', h, re.I)
            return i, unit.group(1).lower() if unit else 's'
    return -1, 's'


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError, OverflowError):
        return None


class Stats:
    def __init__(self):
        self.n = self.missing = 0
        self.mean = self.m2 = self.rms = 0.0
        self.lo = math.inf; self.hi = -math.inf
    def add(self, x):
        if x is None:
            self.missing += 1; return
        self.n += 1
        d = x-self.mean; self.mean += d/self.n
        self.m2 += d*(x-self.mean)
        self.rms = math.hypot(self.rms*math.sqrt((self.n-1)/self.n), x/math.sqrt(self.n))
        self.lo = min(self.lo,x); self.hi = max(self.hi,x)
    def values(self):
        return [self.n,self.missing,self.lo,self.hi,self.mean,self.rms,math.sqrt(max(0,self.m2/self.n)),self.hi-self.lo] if self.n else [0,self.missing]+['']*6


def scan(db, cols, xcol=-1, factor=1., start=1, end=None, filter_spec=None, buckets=1200, progress=None):
    """One sequential SQL pass; stats use every selected row; plot retains extrema."""
    end = db.row_count() if end is None else end
    if not 1 <= start <= end <= db.row_count(): raise ValueError('Invalid row range')
    where, params = db._filter_clause(filter_spec)
    # Assign base coordinates before applying filters; use sort order, not sort_key as row number.
    query = f'SELECT pos,data FROM (SELECT row_number() OVER (ORDER BY sort_key,id) AS pos,data FROM rows) WHERE pos BETWEEN ? AND ? AND ({where}) ORDER BY pos'
    if not filter_spec:
        query = 'SELECT data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?'
        iterator = ((i, r[0]) for i,r in enumerate(db.conn.execute(query,(end-start+1,start-1)),start))
    else:
        iterator = db.conn.execute(query,[start,end]+params)
    stats = [Stats() for _ in cols]; points=[{} for _ in cols]
    dt=Stats(); last=None; nonpositive=0; invalid_x=0; count=0
    for pos, data in iterator:
        row=json.loads(data); count+=1
        def cell(c): return number(row[c]) if c<len(row) else None
        x = float(pos) if xcol<0 else cell(xcol)
        if x is not None: x*=factor
        if x is None or not math.isfinite(x): invalid_x+=1; last=None; x=None
        elif xcol>=0:
            if last is not None:
                delta=x-last; dt.add(delta if math.isfinite(delta) else None)
                if delta<=0: nonpositive+=1
            last=x
        b=min(buckets-1,(pos-start)*buckets//(end-start+1))
        for j,c in enumerate(cols):
            y=cell(c); stats[j].add(y)
            if x is None or y is None: continue
            p=(pos,x,y); old=points[j].get(b)
            if old is None: points[j][b]=[p,p,p,p]
            else:
                old[3]=p
                if y<old[1][2]: old[1]=p
                if y>old[2][2]: old[2]=p
        if progress and count%10000==0: progress(count)
    series=[sorted({p for group in d.values() for p in group}) for d in points]
    return stats,series,dict(rows=count,invalid_x=invalid_x,nonpositive=nonpositive,dt=dt)


def open_analysis(app):
    if not app.db.conn or not app.db.headers or not app.db.row_count():
        messagebox.showinfo('Engineering analysis','Load a nonempty matrix first.'); return
    win=tk.Toplevel(app); win.title('Engineering signal analysis'); win.geometry('1100x760'); win.transient(app); win.grab_set()
    headers=list(app.db.headers); labels=[f'{i+1}: {h}' for i,h in enumerate(headers)]
    controls=ttk.Frame(win,padding=8); controls.pack(fill='x')
    ttk.Label(controls,text='Y channels (Ctrl/Shift to select)').grid(row=0,column=0,sticky='w')
    lb=tk.Listbox(controls,selectmode='extended',exportselection=False,height=6,width=36); lb.grid(row=1,column=0,rowspan=5,sticky='nsew')
    for label in labels: lb.insert('end',label)
    t,unit=detect_time(headers); lb.selection_set(next((i for i in range(len(headers)) if i!=t),0))
    ttk.Label(controls,text='X axis').grid(row=0,column=1,sticky='w',padx=8)
    x=ttk.Combobox(controls,values=['Row number']+labels,state='readonly',width=35); x.current(t+1); x.grid(row=1,column=1,padx=8)
    u=ttk.Combobox(controls,values=['s','ms','us','µs','ns','min'],state='readonly',width=8); u.set(unit); u.grid(row=1,column=2)
    ttk.Label(controls,text='Input time unit').grid(row=0,column=2)
    rect=app.normalized_selection()
    if app.active_row is not None:
        lb.selection_clear(0,'end'); lb.selection_set(app.active_col or 0)
    a=tk.StringVar(value=str((rect[0] if rect else app.active_row or 0)+1)); b=tk.StringVar(value=str(rect[2]+1 if rect and rect[2]>rect[0] else app.db.row_count()))
    ttk.Label(controls,text='First / last base row').grid(row=2,column=1,sticky='w',padx=8)
    f=ttk.Frame(controls); f.grid(row=3,column=1,sticky='w',padx=8)
    ttk.Entry(f,textvariable=a,width=12).pack(side='left'); ttk.Entry(f,textvariable=b,width=12).pack(side='left')
    filtered=tk.BooleanVar(value=bool(app.filter_spec)); ttk.Checkbutton(controls,text='Respect current filter',variable=filtered).grid(row=4,column=1,sticky='w',padx=8)
    note=tk.StringVar(value='Numeric raw cells only; formulas, blanks and nonfinite values are skipped.'); ttk.Label(win,textvariable=note,wraplength=1000).pack(fill='x',padx=8)
    canvas=tk.Canvas(win,bg='white',height=300); canvas.pack(fill='both',expand=True,padx=8,pady=4)
    fields=('Channel','Valid','Missing','Min','Max','Mean','RMS','Std dev (pop)','Peak-peak')
    table=ttk.Treeview(win,columns=fields,show='headings',height=6); table.pack(fill='x',padx=8)
    for field in fields: table.heading(field,text=field); table.column(field,width=100,anchor='e' if field!='Channel' else 'w')
    result={}; colors=['#2059a3','#be5326','#23805c','#8557a8','#997000','#007e99','#b33d65','#495767']
    def draw(event=None):
        canvas.delete('all')
        if not result:return
        w=canvas.winfo_width(); h=canvas.winfo_height(); left=82; right=max(left+1,w-24); top=30; bottom=max(top+1,h-45)
        series=result['series']; nonempty=[p for s in series for p in s]
        if not nonempty: canvas.create_text(w/2,h/2,text='No finite numeric X/Y pairs'); return
        xmin=min(p[1] for p in nonempty); xmax=max(p[1] for p in nonempty); ymin=min(p[2] for p in nonempty); ymax=max(p[2] for p in nonempty)
        if xmin==xmax: xmax=xmin+1
        if ymin==ymax: ymax=ymin+1
        for i in range(5):
            q=i/4; yy=bottom-q*(bottom-top); xx=left+q*(right-left)
            canvas.create_line(left,yy,right,yy,fill='#dddddd'); canvas.create_text(left-5,yy,text=f'{ymin+q*(ymax-ymin):.5g}',anchor='e')
            canvas.create_text(xx,bottom+15,text=f'{xmin+q*(xmax-xmin):.5g}')
        canvas.create_text((left+right)/2,bottom+33,text=result['xlabel'])
        for j,seq in enumerate(series):
            coords=[v for _,xx,yy in seq for v in (left+(xx-xmin)/(xmax-xmin)*(right-left),bottom-(yy-ymin)/(ymax-ymin)*(bottom-top))]
            color=colors[j%len(colors)]
            # Points rather than interpolated lines avoid inventing data across missing samples.
            for k in range(0,len(coords),2):
                xx,yy=coords[k:k+2]; canvas.create_line(xx,yy,xx+1,yy+1,fill=color,width=2)
            canvas.create_text(left+j*(right-left)/max(1,len(series)),12,text=result['names'][j][:24],fill=color,anchor='w')
    def run():
        try:
            cols=list(lb.curselection()); xc=x.current()-1
            if not 1<=len(cols)<=8: raise ValueError('Select 1–8 Y channels')
            factor=1 if xc<0 else {'s':1,'ms':1e-3,'us':1e-6,'µs':1e-6,'ns':1e-9,'min':60}[u.get()]
            stats,series,info=scan(app.db,cols,xc,factor,int(a.get()),int(b.get()),app.filter_spec if filtered.get() else None,progress=lambda n:(note.set(f'Scanned {n:,} rows'),win.update_idletasks()))
            names=[headers[c] for c in cols]; rows=[[name]+s.values() for name,s in zip(names,stats)]
            result.update(series=series,names=names,rows=rows,xlabel='Base row' if xc<0 else f'{headers[xc]} (s)')
            table.delete(*table.get_children())
            for row in rows: table.insert('','end',values=[f'{v:.8g}' if isinstance(v,float) else v for v in row])
            dt=info['dt']; msg=f"{info['rows']:,} rows scanned; {info['invalid_x']:,} invalid X; plot: extrema-preserving sampled points."
            if xc>=0 and dt.n:
                msg+=f' Mean Δt: {dt.mean:.6g} s; nonpositive intervals: {info["nonpositive"]}.'
                if dt.mean>0 and not info['nonpositive']: msg+=f' Nominal rate: {1/dt.mean:.6g} Hz (not a uniformity guarantee).'
            note.set(msg); draw()
        except Exception as exc: messagebox.showerror('Analysis',str(exc),parent=win)
    def export():
        if not result:return
        path=filedialog.asksaveasfilename(parent=win,defaultextension='.csv',filetypes=[('CSV','*.csv')])
        if path:
            try:
                with open(path,'w',newline='',encoding='utf-8') as out:
                    writer=csv.writer(out); writer.writerow(fields); writer.writerows(result['rows'])
            except OSError as exc: messagebox.showerror('Export',str(exc),parent=win)
    ttk.Button(controls,text='Analyze / Plot',command=run).grid(row=3,column=2,padx=8)
    ttk.Button(controls,text='Export statistics',command=export).grid(row=4,column=2,padx=8)
    canvas.bind('<Configure>',draw)
