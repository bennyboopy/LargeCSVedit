"""Durability post-processing. All calculations use full-resolution samples/cycles."""
import csv, json, math, bisect, re
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from rainflow_tool import analyze, parse_ref, GROUPS


def sn_curve(text):
    points=sorted(tuple(map(float,re.split(r'[, :]+',line.strip()))) for line in text.splitlines() if line.strip())
    if len(points)<2 or any(len(p)!=2 or not all(math.isfinite(x) and x>0 for x in p) for p in points):
        raise ValueError('Enter at least two amplitude,cycles pairs, both positive.')
    if any(a[0]>=b[0] or a[1]<=b[1] for a,b in zip(points,points[1:])): raise ValueError('S-N amplitudes must be distinct and life must decrease with amplitude.')
    return points


def life_at(amp, points):
    if amp<=0:return math.inf
    if not math.isfinite(amp):return 0.
    i=max(0,min(len(points)-2,bisect.bisect_right([p[0] for p in points],amp)-1))
    a,n=points[i]; b,k=points[i+1]
    loglife=math.log(n)+math.log(amp/a)*math.log(k/n)/math.log(b/a)
    try:return math.exp(loglife)
    except OverflowError:return math.inf


def inverse_life(life,points):
    if life<=0:return math.inf
    if not math.isfinite(life):return 0.
    inv=sorted((n,a) for a,n in points)
    return life_at(life,inv)


def rows_for(db,start,end,cols):
    for pos,(raw,) in enumerate(db.conn.execute('SELECT data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?', (end-start+1,start-1)),start):
        row=json.loads(raw); vals=[]
        for c in cols:
            try:
                x=float(row[c]); vals.append(x if math.isfinite(x) else None)
            except (IndexError,ValueError,TypeError,OverflowError):vals.append(None)
        yield pos,vals


def postprocess(res, db, bins=20, curve=None, target_count=100000, time_col=None, rpm_col=None, blocks=1):
    if not 2<=bins<=100:raise ValueError('2D bins must be 2–100.')
    if not math.isfinite(target_count) or target_count<=0 or not math.isfinite(blocks) or blocks<=0:raise ValueError('Target cycles and repeat blocks must be positive.')
    meta=res.meta; start,end,col=meta['start_row'],meta['end_row'],meta['column']-1
    for c in (time_col,rpm_col):
        if c is not None and not 0<=c<len(db.headers):raise ValueError('Time or RPM column outside matrix.')
    if curve:
        def damage(corr,w):
            life=life_at(corr,curve)
            return w/life if life else math.inf
        res.conn.create_function('curve_damage',2,damage)
        res.conn.execute('UPDATE cycles SET damage=curve_damage(corrected,count)');res.conn.commit()
    has_damage=curve is not None or meta['sn_slope'] is not None
    maxamp,lo,hi=res.conn.execute('SELECT COALESCE(MAX(amplitude),0),COALESCE(MIN(mean),0),COALESCE(MAX(mean),0) FROM cycles').fetchone()
    if hi==lo:lo-=.5;hi+=.5
    amax=maxamp or 1.
    def idx(x,l,h):return max(0,min(bins-1,int((x-l)/(h-l)*bins)))
    countmat=[[0.]*bins for _ in range(bins)]; dammat=[[0.]*bins for _ in range(bins)]
    cycle_exceed=[0.]*bins
    for a,m,w,d in res.conn.execute('SELECT amplitude,mean,count,damage FROM cycles'):
        i,j=idx(a,0,amax),idx(m,lo,hi);countmat[i][j]+=w;dammat[i][j]+=d or 0;cycle_exceed[i]+=w
    tables={}
    tables['rainflow_matrix']=(['amplitude_min','amplitude_max','mean_min','mean_max','cycles','damage'],[[i*amax/bins,(i+1)*amax/bins,lo+j*(hi-lo)/bins,lo+(j+1)*(hi-lo)/bins,countmat[i][j],dammat[i][j] if has_damage else ''] for i in range(bins) for j in range(bins)])
    # Exact sample extrema, paired RPM extrema, and chronological time check.
    tmin=math.inf;tmax=-math.inf;rmin=math.inf;rmax=-math.inf; lasttime=None; badtime=0
    cols=[col]+([time_col] if time_col is not None else [])+([rpm_col] if rpm_col is not None else [])
    for pos,v in rows_for(db,start,end,cols):
        x=v[0]
        if x is not None:tmin=min(tmin,x);tmax=max(tmax,x)
        if time_col is not None:
            t=v[1]
            if t is None or (lasttime is not None and t<=lasttime):badtime+=1
            lasttime=t
        if rpm_col is not None and x is not None and v[-1] is not None:rmin=min(rmin,v[-1]);rmax=max(rmax,v[-1])
    if time_col is not None and badtime:raise ValueError('Time channel must be finite and strictly increasing over the selected range.')
    if not math.isfinite(tmin):raise ValueError('No torque samples.')
    if tmin==tmax:tmin-=.5;tmax+=.5
    absmax=max(abs(tmin),abs(tmax)); thresholds=[i*absmax/bins for i in range(bins+1)]
    exceed_diff=[0]*(bins+2); duty=[[0]*bins for _ in range(bins)]; paired=0; total=0
    if rmin==rmax:rmin-=.5;rmax+=.5
    # Damage assigned to later endpoint; this is not cycle closure time.
    cur=iter(res.conn.execute('SELECT MAX(start_row,end_row), SUM(damage) FROM cycles GROUP BY MAX(start_row,end_row) ORDER BY 1')) if has_damage else iter(())
    pending=next(cur,None); cum=0.; cumulative=[]; stride=max(1,(end-start+1)//2000)
    for pos,v in rows_for(db,start,end,cols):
        x=v[0]
        if x is not None:
            total+=1;k=bisect.bisect_right(thresholds,abs(x));exceed_diff[0]+=1;exceed_diff[k]-=1
            if rpm_col is not None and v[-1] is not None:
                duty[idx(x,tmin,tmax)][idx(v[-1],rmin,rmax)]+=1;paired+=1
        while pending and pending[0]<=pos:
            cum+=pending[1] or 0;pending=next(cur,None)
        if has_damage and ((pos-start)%stride==0 or pos==end):cumulative.append([pos,v[1] if time_col is not None else pos,cum])
    running=0; exceed=[]
    for t,d in zip(thresholds,exceed_diff):
        running+=d;exceed.append([t,running,100*running/total])
    tables['torque_exceedance']=(['absolute_torque_threshold','samples_at_or_above','percent_samples'],exceed)
    tables['cycle_exceedance']=(['amplitude_threshold','cycles_at_or_above'],[[i*amax/bins,sum(cycle_exceed[i:])] for i in range(bins)])
    if has_damage:tables['cumulative_damage']=(['data_row','time' if time_col is not None else 'row','damage_attributed_to_later_endpoint'],cumulative)
    if rpm_col is not None:
        if not paired:raise ValueError('No valid paired torque and RPM samples.')
        tables['torque_speed_duty']=(['torque_min','torque_max','rpm_min','rpm_max','sample_count','percent_paired_samples'],[[tmin+i*(tmax-tmin)/bins,tmin+(i+1)*(tmax-tmin)/bins,rmin+j*(rmax-rmin)/bins,rmin+(j+1)*(rmax-rmin)/bins,duty[i][j],100*duty[i][j]/paired] for i in range(bins) for j in range(bins)])
    summary=[]
    for g in GROUPS:
        where='' if g=='overall' else ' WHERE grp=?'; args=() if not where else (g,)
        count,dam=res.conn.execute('SELECT COALESCE(SUM(count),0),COALESCE(SUM(damage),0) FROM cycles'+where,args).fetchone()
        target=None; eq=None
        if has_damage:
            if dam==0:target=eq=0.
            elif curve:target=inverse_life(target_count/(dam*blocks),curve);eq=inverse_life(count/dam,curve)
            else:
                m,ref,n=meta['sn_slope'],meta['ref_torque'],meta['ref_cycles'];target=ref*(dam*blocks*n/target_count)**(1/m);eq=ref*(dam*n/count)**(1/m)
        summary.append([g,count,dam if has_damage else '',eq if eq is not None else '',blocks,target_count,target if target is not None else ''])
        if curve:res.summary[g]['total_damage']=dam;res.summary[g]['equivalent_torque_amplitude']=eq
    tables['accelerated_targets']=(['group','measured_cycles','measured_damage','equivalent_amplitude','repeat_blocks','target_cycles','target_zero_mean_amplitude'],summary)
    res.meta.update(sn_points=curve, target_cycles=target_count, repeat_blocks=blocks, time_column=time_col, rpm_column=rpm_col, cumulative_policy='later endpoint attribution, sampled display; not actual closure time', duty_policy='sample-weighted, not duration-weighted', sn_extrapolation='log-log end segment extrapolation', paired_samples=paired)
    return tables, countmat, dammat if has_damage else None, duty if rpm_col is not None else None


def export_tables(folder,tables):
    for name,(head,rows) in tables.items():
        with (Path(folder)/(name+'.csv')).open('w',newline='',encoding='utf-8') as f:
            w=csv.writer(f);w.writerow(head);w.writerows(rows)


def open_durability(app):
    if not app.db.conn or not app.db.row_count():messagebox.showinfo('Durability','Load data first.');return
    from csv_matrix_editor import excel_col_name
    win=tk.Toplevel(app);win.title('Durability analysis v0.9');win.geometry('1080x800');win.transient(app);win.grab_set()
    rect=app.normalized_selection();r=app.active_row or 0;c=app.active_col or 0
    if rect and rect[1]==rect[3]:r,c=rect[:2]
    fields=[('Torque start cells (comma separated)',f'{excel_col_name(c)}{r+1}'),('Last data row',str(rect[2]+1 if rect and rect[1]==rect[3] and rect[2]>rect[0] else app.db.row_count())),('Time start cell (optional)',''),('RPM start cell (optional)',''),('S-N slope m',''),('Reference amplitude',''),('Reference life',''),('Ultimate torque (optional)',''),('Bins per axis','20'),('Target cycles','100000'),('Measured block repeats','1')]
    frm=ttk.Frame(win,padding=8);frm.pack(fill='x');vs=[]
    for i,(label,default) in enumerate(fields):
        v=tk.StringVar(value=default);vs.append(v);ttk.Label(frm,text=label).grid(row=i//2,column=2*(i%2),sticky='w',padx=4,pady=2);ttk.Entry(frm,textvariable=v,width=25).grid(row=i//2,column=2*(i%2)+1,sticky='ew')
    ttk.Label(frm,text='Invalid torque').grid(row=5,column=2);gap=tk.StringVar(value='reject');ttk.Combobox(frm,textvariable=gap,values=['reject','split'],state='readonly').grid(row=5,column=3)
    ttk.Label(win,text='Optional multi-point S-N curve: one amplitude,cycles pair per line. Overrides power-law fields. End-segment log-log extrapolation.').pack(anchor='w',padx=8)
    sn=tk.Text(win,height=4);sn.pack(fill='x',padx=8)
    ttk.Label(win,text='Use original chronological row order. Time/RPM start rows must match every torque start row. Duty bins use sample counts. Targets assume zero mean and are not validated test schedules.',wraplength=1020).pack(fill='x',padx=8)
    status=tk.StringVar(value='Select a first sample or enter addresses such as D15,F15.');ttk.Label(win,textvariable=status,wraplength=1020).pack(fill='x',padx=8)
    bar=ttk.Frame(win,padding=8);bar.pack(fill='x');channel=tk.StringVar(); view=tk.StringVar(value='rainflow_matrix');cb=ttk.Combobox(bar,textvariable=channel,state='readonly',width=14);cb.pack(side='left');vb=ttk.Combobox(bar,textvariable=view,state='readonly',width=26,values=['rainflow_matrix','damage_heatmap','cumulative_damage','torque_exceedance','cycle_exceedance','torque_speed_duty','accelerated_targets']);vb.pack(side='left',padx=5)
    canvas=tk.Canvas(win,bg='white');canvas.pack(fill='both',expand=True,padx=8,pady=8)
    state={}
    def draw(*_):
        canvas.delete('all'); item=state.get(channel.get());key=view.get();w=max(300,canvas.winfo_width());h=max(180,canvas.winfo_height())
        if not item:return
        res,tables,cm,dm,duty=item;matrix={'rainflow_matrix':cm,'damage_heatmap':dm,'torque_speed_duty':duty}.get(key)
        canvas.create_text(w/2,15,text=key.replace('_',' ').title())
        if matrix is not None:
            n=len(matrix);peak=max((v for row in matrix for v in row if math.isfinite(v)),default=0) or 1;dx=(w-110)/n;dy=(h-75)/n
            source=tables['torque_speed_duty' if key=='torque_speed_duty' else 'rainflow_matrix'][1]
            for i,row in enumerate(matrix):
                for j,v in enumerate(row):
                    q=min(1,math.log1p(v)/math.log1p(peak)) if math.isfinite(v) else 1;color='#%02x%02x%02x'%(int(245-190*q),int(248-135*q),int(255-40*q));x=65+j*dx;y=h-45-(i+1)*dy
                    ident=canvas.create_rectangle(x,y,x+dx,y+dy,fill=color,outline='');canvas.tag_bind(ident,'<Enter>',lambda e,i=i,j=j,v=v:status.set(f'Bin {i+1},{j+1}: {v:.8g}'))
            canvas.create_text(w/2,h-10,text=('RPM' if key=='torque_speed_duty' else 'Mean torque')+f'   {source[0][2]:.4g} to {source[-1][3]:.4g}')
            canvas.create_text(32,h/2,text=('Torque' if key=='torque_speed_duty' else 'Amplitude')+f'\n{source[0][0]:.4g}\n to\n{source[-1][1]:.4g}');canvas.create_text(w-65,34,text=('Inf present' if any(math.isinf(v) for row in matrix for v in row) else f'Max {peak:.4g}'))
        elif key=='accelerated_targets':
            canvas.create_text(20,45,anchor='nw',text='Group | Measured damage | Equivalent amplitude | Target zero-mean amplitude',font=('TkDefaultFont',10,'bold'))
            for i,row in enumerate(tables[key][1]):canvas.create_text(20,75+i*32,anchor='nw',text='  |  '.join(str(x) if isinstance(x,str) else f'{x:.7g}' for x in [row[0],row[2],row[3],row[6]]))
        elif key in tables:
            data=tables[key][1];
            if key=='cumulative_damage' and any(math.isinf(r[2]) for r in data):
                canvas.create_text(w/2,h/2,text='Infinite damage: mean correction exceeds model domain.');return
            xy=[(r[1],r[2]) if key=='cumulative_damage' else (r[0],r[-1]) for r in data];xy=[(x,y) for x,y in xy if math.isfinite(x) and math.isfinite(y)]
            if xy:
                xmin=min(x for x,y in xy);xmax=max(x for x,y in xy);ymax=max(y for x,y in xy) or 1;pts=[p for x,y in xy for p in (60+(x-xmin)/(xmax-xmin or 1)*(w-90),h-40-y/ymax*(h-80))];canvas.create_line(60,30,60,h-40,w-30,h-40);canvas.create_text(30,30,text=f'{ymax:.4g}');canvas.create_text(w/2,h-15,text=f'{xmin:.5g} — {xmax:.5g}');
                if len(pts)>=4:canvas.create_line(*pts,fill='#2465a0',width=2)
        else:canvas.create_text(w/2,h/2,text='Unavailable: supply fatigue inputs or RPM channel.')
    def run():
        fresh={}
        try:
            refs=[parse_ref(x) for x in vs[0].get().split(',')];end=int(vs[1].get());opts=[float(v.get()) if v.get().strip() else None for v in vs[4:8]];bins=int(vs[8].get());target=float(vs[9].get());blocks=float(vs[10].get());text=sn.get('1.0','end').strip();curve=sn_curve(text) if text else None
            extras=[parse_ref(v.get()) if v.get().strip() else None for v in vs[2:4]]
            if not 2<=bins<=100:raise ValueError('Bins must be 2–100.')
            for start,col in refs:
                if any(x and x[0]!=start for x in extras):raise ValueError('Time/RPM starting rows must match torque.')
                key=f'{excel_col_name(col)}{start}'
                if key in fresh:raise ValueError('Duplicate torque address.')
                status.set(f'Analyzing {key}...');win.update_idletasks()
                res=analyze(app.db,start,col,end,*( [None,None,None,opts[3]] if curve else opts),bins=bins,gaps=gap.get(),progress=lambda n:(status.set(f'{key}: {n:,} samples'),win.update_idletasks()))
                try:result=postprocess(res,app.db,bins,curve,target,*(x[1] if x else None for x in extras),blocks=blocks)
                except BaseException:res.close();raise
                fresh[key]=(res,*result)
            for item in state.values():item[0].close()
            state.clear();state.update(fresh);cb['values']=list(state);channel.set(next(iter(state)));status.set(f'Analyzed {len(state)} channel(s). Export includes all matrices and metadata.');draw()
        except Exception as e:
            for item in fresh.values():item[0].close()
            messagebox.showerror('Durability',str(e),parent=win)
    def export():
        if not state:return
        folder=filedialog.askdirectory(parent=win)
        if not folder:return
        try:
            for key,(res,tables,*_) in state.items():
                path=Path(folder)/key;res.export(path);export_tables(path,tables)
            status.set('Exported all channels.')
        except Exception as e:messagebox.showerror('Export',str(e),parent=win)
    def close():
        for item in state.values():item[0].close()
        win.destroy()
    ttk.Button(bar,text='Run analysis',command=run).pack(side='left',padx=5);ttk.Button(bar,text='Export all',command=export).pack(side='left');ttk.Button(bar,text='Close',command=close).pack(side='right');cb.bind('<<ComboboxSelected>>',draw);vb.bind('<<ComboboxSelected>>',draw);canvas.bind('<Configure>',draw);win.protocol('WM_DELETE_WINDOW',close)
