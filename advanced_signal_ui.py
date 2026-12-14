"""Modal, cancellable acquisition/analysis UI for advanced_signal."""
import math
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from advanced_signal import MODES, calculate
from signal_tools import read_signal, sample_rate, MAX_SAMPLES


def open_tool(app):
    if not app.db.conn or not app.db.headers or app.db.row_count()<2:
        messagebox.showinfo('Advanced signal analysis','Load at least two samples first.',parent=app);return
    try:
        import numpy as np
        import scipy
    except ImportError:
        messagebox.showerror('Advanced signal analysis','Install NumPy and SciPy or use the portable package.',parent=app);return
    w=tk.Toplevel(app);w.title('Advanced signal analysis / NVH');w.geometry('960x760');w.minsize(700,570);w.transient(app);w.grab_set()
    form=ttk.Frame(w,padding=10);form.pack(fill='x');form.columnconfigure(1,weight=1);form.columnconfigure(3,weight=1)
    labels=[f'{i+1}: {h}' for i,h in enumerate(app.db.headers)]
    fields={}; widgets={}
    def field(row,col,label,key,value,choices=None):
        ttk.Label(form,text=label).grid(row=row,column=col,sticky='w',padx=3,pady=2)
        v=tk.StringVar(value=value);fields[key]=v
        widget=ttk.Combobox(form,textvariable=v,values=choices,state='readonly',width=27) if choices else ttk.Entry(form,textvariable=v,width=14)
        widget.grid(row=row,column=col+1,sticky='ew',padx=3,pady=2);widgets[key]=widget
    rect=app.normalized_selection()
    field(0,0,'Operation','mode',next(iter(MODES)),list(MODES))
    field(0,2,'Primary signal','primary',labels[max(0,min(app.active_col,len(labels)-1))],labels)
    field(1,0,'Secondary / RPM channel','second',labels[min(app.active_col+1,len(labels)-1)],labels)
    field(1,2,'Time column (s)','time','Manual sample rate',['Manual sample rate']+labels)
    field(2,0,'First base row','first',str(rect[0]+1 if rect else 1))
    field(2,2,'Last base row','last',str(rect[2]+1 if rect and rect[2]>rect[0] else app.db.row_count()))
    field(3,0,'Manual sample rate (Hz)','fs','1000')
    param_widgets=[]
    for i in range(3):
        label=ttk.Label(form); label.grid(row=4+i//2,column=(i%2)*2,sticky='w',padx=3,pady=2)
        value=tk.StringVar(); widget=ttk.Entry(form,textvariable=value,width=14);widget.grid(row=4+i//2,column=(i%2)*2+1,sticky='ew',padx=3,pady=2)
        param_widgets.append((label,value,widget))
    hint=tk.StringVar();ttk.Label(w,textvariable=hint,wraplength=900,justify='left').pack(fill='x',padx=12)
    status=tk.StringVar(value='Ready. Raw numeric base rows; hidden/filtered rows are not excluded.');ttk.Label(w,textvariable=status,wraplength=900,justify='left').pack(fill='x',padx=12,pady=5)
    canvas=tk.Canvas(w,bg='white',height=380,highlightthickness=1,highlightbackground='#c9c9c9');canvas.pack(fill='both',expand=True,padx=10,pady=5)
    bar=ttk.Frame(w,padding=6);bar.pack(fill='x')
    state={'running':False,'result':None,'closing':False,'image':None}; messages=queue.Queue(); cancel=threading.Event()
    def update_fields(*_):
        channel,params,description=MODES[fields['mode'].get()]; hint.set(description)
        widgets['second'].configure(state='disabled' if channel=='none' else 'readonly')
        for i,(label,value,widget) in enumerate(param_widgets):
            if i<len(params):
                label.configure(text=params[i][0]);value.set(params[i][1]);widget.configure(state='normal')
            else:label.configure(text='');value.set('');widget.configure(state='disabled')
    widgets['mode'].bind('<<ComboboxSelected>>',update_fields);update_fields()
    def draw(result):
        canvas.delete('all');state['image']=None
        width=max(300,canvas.winfo_width());height=max(230,canvas.winfo_height());left,top,right,bottom=75,30,width-85,height-45
        canvas.create_text(left,12,text=result.title,anchor='w',font=('Segoe UI',11,'bold'))
        x=np.asarray(result.x);y=np.asarray(result.y)
        if not len(x) or not len(y):canvas.create_text(width/2,height/2,text='No results match these parameters');return
        is_map=result.z is not None
        if is_map:
            # Map coordinates are regular; show bin edges instead of center-only extents.
            def ext(v,step):
                d=step/2
                return float(v[0]-d),float(v[-1]+d)
            xmin,xmax=ext(x,result.steps[0]);ymin,ymax=ext(y,result.steps[1])
            z=np.asarray(result.z)
            # Max-pool for display only, with blank bins kept distinct from zero.
            a,b=z.shape; fy=max(1,math.ceil(a/max(1,bottom-top)));fx=max(1,math.ceil(b/max(1,right-left)))
            finite=np.isfinite(z);vmax=float(np.max(z[finite])) if finite.any() else 0.
            reduced=np.maximum.reduceat(np.maximum.reduceat(np.where(finite,z,-np.inf),np.arange(0,a,fy),axis=0),np.arange(0,b,fx),axis=1)
            valid=np.isfinite(reduced);u=np.clip(np.where(valid,reduced,0)/(vmax or 1),0,1)
            # Blue -> cyan -> yellow, linear amplitude; gray = no measurement.
            rgb=np.stack([np.clip(2*u-0.4,0,1),np.clip(1.65*u+0.12,0,1),np.clip(1.0-0.9*u,0,1)],axis=-1)
            rgb[~valid]=.87
            iy=np.minimum((np.arange(bottom-top)*rgb.shape[0]//(bottom-top)),rgb.shape[0]-1)
            ix=np.minimum((np.arange(right-left)*rgb.shape[1]//(right-left)),rgb.shape[1]-1)
            img=(rgb[::-1][iy[:,None],ix[None,:]]*255).astype(np.uint8)
            ppm=f'P6\n{img.shape[1]} {img.shape[0]}\n255\n'.encode()+img.tobytes()
            state['image']=tk.PhotoImage(master=w,data=ppm,format='PPM');canvas.create_image(left,top,anchor='nw',image=state['image'])
            canvas.create_text(right+8,top,text=f'{vmax:.4g}',anchor='w');canvas.create_text(right+8,bottom,text='0',anchor='w')
            for j in range(50):
                t=1-j/49;c=(int(255*np.clip(2*t-.4,0,1)),int(255*np.clip(1.65*t+.12,0,1)),int(255*np.clip(1-.9*t,0,1)))
                canvas.create_rectangle(right+8,top+16+j*(bottom-top-32)/50,right+20,top+16+(j+1)*(bottom-top-32)/50,fill='#%02x%02x%02x'%c,outline='')
            canvas.create_text(right+45,(top+bottom)/2,text=result.zlabel,angle=90)
        else:
            good=np.isfinite(x)&np.isfinite(y)
            if not good.any():canvas.create_text(width/2,height/2,text='No finite results');return
            xmin,xmax=float(x[good].min()),float(x[good].max());ymin,ymax=float(y[good].min()),float(y[good].max())
            if xmax==xmin:xmin-=.5;xmax+=.5
            if ymax==ymin:ymin-=.5;ymax+=.5
            # Preserve extrema; break lines at undefined samples.
            step=max(1,math.ceil(len(x)/max(1,right-left)));coords=[]
            for i in range(0,len(x),step):
                block=np.flatnonzero(good[i:i+step])+i
                if not len(block):
                    if len(coords)>=4 and not result.scatter:canvas.create_line(*coords,fill='#1864a4')
                    coords=[];continue
                ids=sorted({int(block[0]),int(block[-1]),int(block[np.argmin(y[block])]),int(block[np.argmax(y[block])])})
                for k in ids:
                    px=left+(float(x[k])-xmin)/(xmax-xmin)*(right-left);py=bottom-(float(y[k])-ymin)/(ymax-ymin)*(bottom-top)
                    if result.scatter:canvas.create_oval(px-2,py-2,px+2,py+2,fill='#1864a4',outline='')
                    else:coords.extend((px,py))
            if len(coords)>=4:canvas.create_line(*coords,fill='#1864a4')
        canvas.create_rectangle(left,top,right,bottom,outline='#333333')
        for i in range(5):
            t=i/4;px=left+t*(right-left);py=bottom-t*(bottom-top)
            canvas.create_text(px,bottom+12,text=f'{xmin+t*(xmax-xmin):.4g}');canvas.create_text(left-5,py,text=f'{ymin+t*(ymax-ymin):.4g}',anchor='e')
        canvas.create_text((left+right)/2,height-12,text=result.xlabel);canvas.create_text(12,(top+bottom)/2,text=result.ylabel,angle=90)
    def start():
        if state['running']:return
        try:
            mode=fields['mode'].get();channel,params,_=MODES[mode];p=[float(param_widgets[i][1].get()) for i in range(len(params))]
            c=labels.index(fields['primary'].get());secondary=labels.index(fields['second'].get()) if channel!='none' else None
            time=fields['time'].get();tc=None if time=='Manual sample rate' else labels.index(time)
            first,last=int(fields['first'].get()),int(fields['last'].get());fs=float(fields['fs'].get()) if tc is None else None
            if first<1 or last>app.db.row_count() or not 2<=last-first+1<=MAX_SAMPLES:raise ValueError('Select 2 to 2 million valid base rows')
        except Exception as exc:messagebox.showerror('Advanced signal analysis',str(exc),parent=w);return
        path=app.db.db_path;cancel.clear();state.update(running=True,result=None);run.configure(state='disabled');export.configure(state='disabled');canvas.delete('all');status.set('Reading and processing selected samples…')
        def worker():
            try:
                y,t=read_signal(path,c,first,last,tc,cancel=cancel);rate=sample_rate(t) if t is not None else fs
                s=read_signal(path,secondary,first,last,cancel=cancel)[0] if secondary is not None else None
                if cancel.is_set():raise InterruptedError('Cancelled')
                result=calculate(y,rate,mode,p,second=s if channel=='second' else None,rpm=s if channel=='rpm' else None,first_row=first)
                if cancel.is_set():raise InterruptedError('Cancelled')
                messages.put(('ok',result))
            except Exception as exc:messages.put(('error',str(exc)))
        threading.Thread(target=worker,daemon=True).start();w.after(100,poll)
    def poll():
        try:kind,value=messages.get_nowait()
        except queue.Empty:w.after(100,poll);return
        state['running']=False;run.configure(state='normal')
        if state['closing']:w.destroy();return
        if kind=='ok':
            state['result']=value;export.configure(state='normal')
            try:draw(value);status.set(value.detail)
            except Exception as exc:status.set('Plot failed (CSV export available): '+str(exc))
        else:status.set(value)
    def save():
        if state['result'] is None:return
        path=filedialog.asksaveasfilename(parent=w,defaultextension='.csv',filetypes=[('CSV','*.csv')])
        if path:
            try:state['result'].export(path);status.set('Exported: '+path)
            except Exception as exc:messagebox.showerror('Export',str(exc),parent=w)
    def close():
        if state['running']:state['closing']=True;cancel.set();status.set('Cancelling…')
        else:w.destroy()
    def redraw(_event):
        if state['result'] is not None and not state['running']:draw(state['result'])
    canvas.bind('<Configure>',redraw)
    run=ttk.Button(bar,text='Run',command=start);run.pack(side='left',padx=3)
    ttk.Button(bar,text='Cancel analysis',command=cancel.set).pack(side='left',padx=3)
    export=ttk.Button(bar,text='Export CSV',command=save,state='disabled');export.pack(side='left',padx=3)
    ttk.Button(bar,text='Close',command=close).pack(side='right',padx=3);w.protocol('WM_DELETE_WINDOW',close)
    return w
