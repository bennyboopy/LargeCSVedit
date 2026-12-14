"""Modal, read-only fatigue and Weibull analysis dialogs."""
import queue, threading, tkinter as tk
from tkinter import ttk, filedialog, messagebox
from durability_tools import (Model, analyze, parse_ranges, read_segments,
                              shaft_factor, weibull_fit)
from fatigue_plus import sn_curve


def _dialog(app, reliability=False):
    title='Weibull reliability' if reliability else 'Advanced durability toolbox'
    if not app.db.conn or app.db.row_count()<2 or not app.db.headers:
        messagebox.showinfo(title,'Load at least two data rows.',parent=app);return
    try:
        import numpy, scipy
    except ImportError:
        messagebox.showerror(title,'Install NumPy and SciPy or use the portable package.',parent=app);return
    w=tk.Toplevel(app);w.title(title);w.geometry('1050x800' if not reliability else '850x620');w.minsize(750,580);w.transient(app);w.grab_set()
    form=ttk.Frame(w,padding=10);form.pack(fill='x');form.columnconfigure(1,weight=1);form.columnconfigure(3,weight=1)
    names=[f'{i+1}: {h}' for i,h in enumerate(app.db.headers)];optional=['None']+names
    selected=names[max(0,min(app.active_col,len(names)-1))]
    fields={}
    def field(r,c,label,key,value,choices=None):
        ttk.Label(form,text=label).grid(row=r,column=c,sticky='w',padx=3,pady=2)
        v=tk.StringVar(w,value=value);fields[key]=v
        e=ttk.Combobox(form,textvariable=v,values=choices,state='readonly',width=22) if choices else ttk.Entry(form,textvariable=v,width=18)
        e.grid(row=r,column=c+1,sticky='ew',padx=3,pady=2);return e
    rect=app.normalized_selection();first=rect[0]+1 if rect else 1;last=rect[2]+1 if rect and rect[2]>rect[0] else app.db.row_count()
    if first>=last:first=1
    field(0,0,'Life channel' if reliability else 'Torque channel (Nm)','signal',selected,names)
    field(0,2,'Base rows first:last','ranges',f'{first}:{last}')
    if reliability:
        field(1,0,'Failure flag (1 fail / 0 censored)','flag','All failures',['All failures']+names)
        helptext='Each row must be one independent specimen. Two-parameter maximum likelihood; right censoring only. Positive life values; common units. No confidence bounds or certification.'
    else:
        field(1,0,'Time channel (s)','time','None',optional);field(1,2,'Manual sample rate (Hz)','fs','')
        field(2,0,'RPM channel','rpm','None',optional);field(2,2,'Gear label channel','gear','None',optional)
        field(3,0,'Vehicle speed (m/s)','speed','None',optional);field(3,2,'Range boundary handling','policy','Independent ranges',['Independent ranges','Continuous sequence (confirmed)'])
        field(4,0,'S-N slope m','slope','');field(4,2,'S-N reference amplitude','ref','')
        field(5,0,'S-N reference cycles','n','');field(5,2,'Ultimate limit (optional)','ultimate','')
        field(6,0,'Fatigue basis','basis','Torque (Nm)',['Torque (Nm)','Shaft shear stress (MPa)']);field(6,2,'Outer shaft diameter (mm)','outer','')
        field(7,0,'Inner shaft diameter (mm)','inner','0');field(7,2,'Elastic stress factor Kt','kt','1')
        field(8,0,'Histogram / block bins','bins','20');field(8,2,'Repeated exposure blocks','repeats','1')
        field(9,0,'Retained cycle fraction (0–1]','retained','1');field(9,2,'Primary model name','name','Primary')
        ttk.Label(form,text='Optional named S-N curves (amplitude, cycles pairs; one curve per line; overrides power law for first curve)').grid(row=10,column=0,columnspan=4,sticky='w')
        curves=tk.Text(form,height=3,width=70,wrap='none');curves.grid(row=11,column=0,columnspan=4,sticky='ew',padx=3)
        ttk.Label(form,text='Example: Material A: 100,1000000; 200,100000    (first line is primary; up to 10 curves)').grid(row=12,columnspan=4,sticky='w')
        helptext=('Select original chronological raw numeric data, including hidden/filtered rows. Ranges separated by commas; independent mode flushes residue. Continuous mode carries the stack across ranges only when confirmed contiguous physical history. Exposure never spans range boundaries. RPM/gear = later reversal endpoint. Kt is elastic, not a validated fatigue notch factor. Equivalent blocks preserve modeled Miner damage, not load sequence or rig feasibility.')
    ttk.Label(w,text=helptext,wraplength=990 if not reliability else 800,justify='left',padding=(10,2)).pack(fill='x')
    top=ttk.Frame(w,padding=(10,3));top.pack(fill='x');status=tk.StringVar(w,value='Ready.');ttk.Label(top,textvariable=status,wraplength=990).pack(side='left',fill='x',expand=True)
    select=ttk.Frame(w,padding=(10,3));select.pack(fill='x');ttk.Label(select,text='Result table').pack(side='left');tab=tk.StringVar(w);combo=ttk.Combobox(select,textvariable=tab,state='readonly',width=35);combo.pack(side='left',padx=5)
    grid=ttk.Frame(w,padding=(10,0));grid.pack(fill='both',expand=True);grid.rowconfigure(0,weight=1);grid.columnconfigure(0,weight=1)
    tree=ttk.Treeview(grid,show='headings');ys=ttk.Scrollbar(grid,orient='vertical',command=tree.yview);xs=ttk.Scrollbar(grid,orient='horizontal',command=tree.xview);tree.configure(yscrollcommand=ys.set,xscrollcommand=xs.set);tree.grid(row=0,column=0,sticky='nsew');ys.grid(row=0,column=1,sticky='ns');xs.grid(row=1,column=0,sticky='ew')
    bar=ttk.Frame(w,padding=10);bar.pack(fill='x');state={'running':False,'closing':False,'report':None};cancel=threading.Event();messages=queue.Queue()
    def show(*_):
        report=state['report'];tree.delete(*tree.get_children())
        if report is None or tab.get() not in report.tables:return
        headers,rows=report.tables[tab.get()];ids=[str(i) for i in range(len(headers))];tree.configure(columns=ids)
        for i,h in zip(ids,headers):tree.heading(i,text=h);tree.column(i,width=max(130,min(270,len(h)*8)),stretch=False)
        for row in rows[:1000]:tree.insert('', 'end',values=[f'{x:.8g}' if isinstance(x,float) else x for x in row])
        status.set(f'{tab.get()}: {len(rows):,} rows; preview first 1,000. ZIP includes all results and assumptions.')
    combo.bind('<<ComboboxSelected>>',show)
    def config():
        p={k:v.get().strip() for k,v in fields.items()};spans=parse_ranges(p['ranges'],app.db.row_count());cols={'life' if reliability else 'torque':names.index(p['signal'])};settings={}
        if reliability:
            if p['flag']!='All failures':cols['flag']=names.index(p['flag'])
        else:
            for key in ('time','rpm','speed','gear'):
                if p[key]!='None':cols[key]=names.index(p[key])
            models=[];curve_text=curves.get('1.0','end').strip()
            if curve_text:
                for line in curve_text.splitlines():
                    if not line.strip():continue
                    name,points=line.split(':',1);models.append(Model(name.strip(),points=tuple(sn_curve(points.replace(';','\n')))))
            else:models=[Model(p['name'],float(p['slope']),float(p['ref']),float(p['n']))]
            continuous=p['policy'].startswith('Continuous')
            if continuous and len(spans)>1 and not messagebox.askyesno(title,'Treat every selected range as a physically continuous load sequence, even across omitted rows or clock resets? This carries residual half cycles between ranges; elapsed time across boundaries is excluded.',parent=w):return None
            stress=p['basis'].startswith('Shaft');factor=shaft_factor(float(p['outer']),float(p['inner']),float(p['kt'])) if stress else 1.
            settings=dict(models=models,fs=float(p['fs']) if 'time' not in cols else None,continuous=continuous,ultimate=float(p['ultimate']) if p['ultimate'] else None,bins=int(p['bins']),factor=factor,basis='MPa' if stress else 'Nm',repeats=float(p['repeats']),retained=float(p['retained']))
        return spans,cols,settings,p
    def start():
        if state['running']:return
        try:
            cfg=config()
            if cfg is None:return
            spans,cols,settings,p=cfg;path=app.db.db_path;labels={k:app.db.headers[c] for k,c in cols.items()}
            worksheet=app.notebook.tab(app._tab,'text').rstrip(' *')
        except Exception as exc:messagebox.showerror(title,str(exc),parent=w);return
        cancel.clear();state.update(running=True,report=None);run.configure(state='disabled');export.configure(state='disabled');status.set('Reading original samples and calculating…')
        def worker():
            try:
                segments=read_segments(path,spans,cols,cancel)
                if reliability:
                    import numpy as np
                    lives=np.concatenate([s['life'] for s in segments]);flags=np.concatenate([s['flag'] for s in segments]) if 'flag' in cols else np.ones(len(lives));report=weibull_fit(lives,flags,cancel)
                else:report=analyze(segments,cancel=cancel,**settings)
                report.metadata.update(worksheet=worksheet,channels=labels,channel_columns_one_based={k:v+1 for k,v in cols.items()},spans=spans,worksheet_filter_policy='raw base rows, filter and hidden state ignored')
                if not reliability and settings['basis']=='MPa':report.metadata.update(outer_diameter_mm=float(p['outer']),inner_diameter_mm=float(p['inner']),elastic_Kt=float(p['kt']))
                if cancel.is_set():raise InterruptedError('Cancelled')
                messages.put((True,report))
            except Exception as exc:messages.put((False,str(exc)))
        threading.Thread(target=worker,daemon=True).start();w.after(75,poll)
    def poll():
        try:ok,result=messages.get_nowait()
        except queue.Empty:w.after(75,poll);return
        state['running']=False;run.configure(state='normal')
        if state['closing']:w.destroy();return
        if not ok:status.set(result);return
        state['report']=result;w.durability_report=result;combo.configure(values=list(result.tables));tab.set(next(iter(result.tables)));export.configure(state='normal');show()
    def save():
        if state['report'] is None:return
        path=filedialog.asksaveasfilename(parent=w,defaultextension='.zip',filetypes=[('Report ZIP','*.zip')])
        if path:
            try:state['report'].export(path);status.set('Exported '+path)
            except Exception as exc:messagebox.showerror(title,str(exc),parent=w)
    def close():
        if state['running']:state['closing']=True;cancel.set();status.set('Cancelling…')
        else:w.destroy()
    run=ttk.Button(bar,text='Run',command=start);run.pack(side='left',padx=3);ttk.Button(bar,text='Cancel analysis',command=cancel.set).pack(side='left',padx=3);export=ttk.Button(bar,text='Export report ZIP',command=save,state='disabled');export.pack(side='left',padx=3);ttk.Button(bar,text='Close',command=close).pack(side='right');w.protocol('WM_DELETE_WINDOW',close)
    return w


def open_durability(app):return _dialog(app)
def open_weibull(app):return _dialog(app,True)


def install(Base):
    class DurabilityApp(Base):
        def _build_ui(self):
            super()._build_ui();bar=self.nametowidget(self.cget('menu'))
            menu=next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')=='Analysis')
            menu.add_command(label='Advanced durability toolbox…',command=lambda:open_durability(self))
            menu.add_command(label='Weibull reliability…',command=lambda:open_weibull(self))
    return DurabilityApp
