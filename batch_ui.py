"""Batch pipeline editor: edit JSON, validate, save/load, run files in worker."""
import json
import queue
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from batch_tools import validate, preset, run_batch


def open_batch(app):
    w=tk.Toplevel(app);w.title('Batch analysis / reusable templates');w.geometry('960x710');w.transient(app);w.grab_set()
    top=ttk.Frame(w,padding=8);top.pack(fill='x');choice=tk.StringVar(value='Signal and fatigue')
    ttk.Label(top,text='Preset:').pack(side='left');ttk.Combobox(top,textvariable=choice,values=('Signal and fatigue','Signal only','Filter and export'),state='readonly',width=23).pack(side='left')
    editor=tk.Text(w,wrap='none',height=22,font=('Consolas',10),undo=True);editor.pack(fill='both',expand=True,padx=8,pady=4)
    def set_template(t):editor.delete('1.0','end');editor.insert('1.0',json.dumps(t,indent=2));editor.edit_reset()
    set_template(preset());w.batch_editor=editor
    state={'paths':(), 'output':'', 'running':False,'closing':False};cancel=threading.Event();messages=queue.Queue()
    status=tk.StringVar(value='Edit channel names, measured sample rate and fatigue model before running. Presets are examples, not validated parameters.')
    files=tk.StringVar(value='No input files selected');output=tk.StringVar(value='No output folder selected');stop=tk.BooleanVar(value=False)
    def get():
        text=editor.get('1.0','end-1c')
        if len(text)>1_000_000:raise ValueError('Template exceeds 1 MB')
        obj=json.loads(text);validate(obj);return obj
    def guarded(fn):
        def wrapped():
            try:fn()
            except Exception as exc:status.set(str(exc));messagebox.showerror('Batch analysis',str(exc),parent=w)
        return wrapped
    def load():
        p=filedialog.askopenfilename(parent=w,filetypes=[('Batch JSON','*.json')]);
        if p:
            if Path(p).stat().st_size>1_000_000:raise ValueError('Template exceeds 1 MB')
            t=json.loads(Path(p).read_text(encoding='utf-8-sig'));validate(t);set_template(t);status.set('Loaded template')
    def save():
        t=get();p=filedialog.asksaveasfilename(parent=w,defaultextension='.json',filetypes=[('Batch JSON','*.json')]);
        if p:Path(p).write_text(json.dumps(t,indent=2),encoding='utf-8');status.set('Saved template')
    def select_files():
        paths=filedialog.askopenfilenames(parent=w,filetypes=[('CSV files','*.csv')]);
        if paths:state['paths']=paths;files.set(f'{len(paths)} input files selected')
    def select_output():
        p=filedialog.askdirectory(parent=w);
        if p:state['output']=p;output.set(p)
    controls=[]
    for text,fn in [('Load preset',lambda:set_template(preset(choice.get()))),('Open template',load),('Save template',save),('Validate',lambda:(get(),status.set('Template valid; source channels are checked at run time.')))]:
        b=ttk.Button(top,text=text,command=guarded(fn));b.pack(side='left',padx=3);controls.append(b)
    for text,fn,var in [('Choose CSV files',select_files,files),('Output folder',select_output,output)]:
        row=ttk.Frame(w,padding=(8,3));row.pack(fill='x');b=ttk.Button(row,text=text,command=guarded(fn));b.pack(side='left');controls.append(b);ttk.Label(row,textvariable=var,wraplength=700).pack(side='left',padx=8)
    cb=ttk.Checkbutton(w,text='Stop on first failed file',variable=stop);cb.pack(anchor='w',padx=8);controls.append(cb)
    ttk.Label(w,textvariable=status,wraplength=900).pack(fill='x',padx=8,pady=5)
    bar=ttk.Frame(w,padding=8);bar.pack(fill='x')
    def close():
        if state['running']:state['closing']=True;cancel.set();status.set('Cancelling…')
        else:w.destroy()
    def poll():
        try:
            while True:
                kind,value=messages.get_nowait()
                if kind=='progress':status.set(value);continue
                state['running']=False
                if state['closing']:w.destroy();return
                for b in controls:b.configure(state='normal')
                editor.configure(state='normal');run.configure(state='normal')
                if kind=='error':status.set(value)
                else:
                    root,manifest=value;w.batch_result=value;status.set(f'{manifest["status"]}: {root}')
                return
        except queue.Empty:w.after(75,poll)
    def start():
        if state['running']:return
        t=get();paths=tuple(state['paths']);out=state['output'];stop_flag=stop.get()
        if not paths or not out:raise ValueError('Select CSV files and an output folder')
        if not messagebox.askyesno('Run batch','Run with these template parameters? Original files are not modified. Each file is analyzed independently.',parent=w):return
        cancel.clear();state['running']=True;editor.configure(state='disabled');run.configure(state='disabled')
        for b in controls:b.configure(state='disabled')
        def worker():
            try:messages.put(('done',run_batch(paths,out,t,cancel,lambda s:messages.put(('progress',s)),stop_flag)))
            except Exception as exc:messages.put(('error',str(exc)))
        threading.Thread(target=worker,daemon=True).start();w.after(75,poll)
    run=ttk.Button(bar,text='Run batch',command=guarded(start));run.pack(side='left');ttk.Button(bar,text='Cancel',command=cancel.set).pack(side='left',padx=5);ttk.Button(bar,text='Close',command=close).pack(side='right');w.protocol('WM_DELETE_WINDOW',close)
    return w


def install(Base):
    class BatchApp(Base):
        def _build_ui(self):
            super()._build_ui();bar=self.nametowidget(self.cget('menu'))
            menu=next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')=='Analysis')
            menu.add_command(label='Batch analysis / templates…',command=lambda:open_batch(self))
    return BatchApp
