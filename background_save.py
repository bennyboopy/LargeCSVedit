"""Cancellable atomic background export; Tk and live connections stay on main thread."""
import csv,json,os,sqlite3,tempfile,threading,queue,copy
from pathlib import Path
from types import SimpleNamespace
from tkinter import Toplevel,StringVar,ttk,filedialog,messagebox
from workbook import write_workbook

class Cancelled(Exception):pass

def snapshot_specs(sheets):
    out=[]
    for name,db,view in sheets:
        if db.conn is not None and db.conn.in_transaction:raise ValueError('Active database transaction')
        out.append((name,str(db.db_path) if db.conn else None,list(db.headers),bool(db.has_header),copy.deepcopy(view)))
    return out

def export_snapshot(path,specs,mode,stop):
    def check():
        if stop.is_set():raise Cancelled('Save cancelled')
    conns=[];sheets=[];tmp=None
    try:
        for name,src,headers,has_header,view in specs:
            check();conn=sqlite3.connect(Path(src).resolve().as_uri()+'?mode=ro',uri=True) if src else None
            if conn is not None:conns.append(conn)
            sheets.append((name,SimpleNamespace(conn=conn,headers=headers,has_header=has_header),view))
        if mode=='workbook':write_workbook(path,sheets,checkpoint=check)
        elif mode=='csv':
            if len(sheets)!=1 or not sheets[0][1].conn:raise ValueError('CSV export requires one open sheet')
            _,db,_=sheets[0];fd,tmp=tempfile.mkstemp(prefix='.csv-save-',suffix='.tmp',dir=Path(path).parent);os.close(fd)
            with open(tmp,'w',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f)
                if db.has_header:w.writerow(db.headers)
                for i,(raw,) in enumerate(db.conn.execute('SELECT data FROM rows ORDER BY sort_key,id')):
                    if i%1000==0:check()
                    vals=json.loads(raw);w.writerow((vals+['']*len(db.headers))[:len(db.headers)])
                f.flush();os.fsync(f.fileno())
            check();os.replace(tmp,path);tmp=None
        else:raise ValueError('Unknown export mode')
    finally:
        for conn in conns:conn.close()
        if tmp and os.path.exists(tmp):os.unlink(tmp)

def install(Base):
    class BackgroundApp(Base):
        def _build_ui(self):
            super()._build_ui();bar=self.nametowidget(self.cget('menu'));menu=next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')=='File')
            menu.add_separator();menu.add_command(label='Save workbook copy in background…',command=lambda:self.background_save('workbook'));menu.add_command(label='Export CSV copy in background…',command=lambda:self.background_save('csv'));menu.add_command(label='Manage recovery snapshots…',command=self.manage_recovery)
        def open_csv(self):
            if not getattr(self,'_background_active',False):return super().open_csv()
        def save_csv(self):
            if not getattr(self,'_background_active',False):return super().save_csv()
        def save_as(self):
            if not getattr(self,'_background_active',False):return super().save_as()
        def load_path(self,path):
            if not getattr(self,'_background_active',False):return super().load_path(path)
        def open_matlab(self):
            if not getattr(self,'_background_active',False):return super().open_matlab()
        def background_save(self,mode):
            if not self.can_switch() or (mode=='csv' and not self.db.conn):return
            ext='.lcwb' if mode=='workbook' else '.csv'
            path=filedialog.asksaveasfilename(parent=self,defaultextension=ext,filetypes=[('Workbook' if mode=='workbook' else 'CSV','*'+ext)])
            if not path:return
            try:
                sheets=self.snapshot_sheets() if mode=='workbook' else [('CSV',self.db,{})];specs=snapshot_specs(sheets)
            except Exception as exc:messagebox.showerror('Background save',str(exc),parent=self);return
            w=Toplevel(self);w.title('Background save');w.transient(self);w.grab_set();state=StringVar(value='Writing an atomic copy. Editing is temporarily locked.');ttk.Label(w,textvariable=state,padding=12).pack();p=ttk.Progressbar(w,mode='indeterminate',length=320);p.pack(padx=12,pady=5);p.start();stop=threading.Event();results=queue.Queue()
            def cancel():stop.set();state.set('Cancelling…');button.configure(state='disabled')
            button=ttk.Button(w,text='Cancel',command=cancel);button.pack(pady=8);w.protocol('WM_DELETE_WINDOW',cancel)
            def work():
                try:export_snapshot(path,specs,mode,stop);results.put(('ok',''))
                except Cancelled as exc:results.put(('cancel',str(exc)))
                except Exception as exc:results.put(('error',str(exc)))
            self._background_active=True
            thread=threading.Thread(target=work,daemon=True);thread.start()
            def poll():
                try:status,error=results.get_nowait()
                except queue.Empty:w.after(100,poll);return
                self._background_active=False
                p.stop();w.destroy();self.status_var.set('Copy saved: '+str(path) if status=='ok' else error)
                if status=='error':messagebox.showerror('Background save',error,parent=self)
            w.after(100,poll)
        def manage_recovery(self):
            self.recovery_dir.mkdir(parents=True,exist_ok=True)
            w=Toplevel(self);w.title('Recovery snapshots');w.transient(self);w.grab_set();tree=ttk.Treeview(w,columns=('size','date'),show='tree headings');tree.heading('#0',text='Snapshot');tree.heading('size',text='Size (MiB)');tree.heading('date',text='Modified');tree.pack(fill='both',expand=True,padx=8,pady=8)
            import datetime
            paths={}
            for path in sorted(self.recovery_dir.glob('*.lcwb'),key=lambda x:x.stat().st_mtime,reverse=True):
                if path==self.recovery_path:continue
                stat=path.stat();key=tree.insert('','end',text=path.name,values=(f'{stat.st_size/1048576:.2f}',datetime.datetime.fromtimestamp(stat.st_mtime).isoformat(timespec='minutes')));paths[key]=path
            def selected():return paths.get(tree.selection()[0]) if tree.selection() else None
            def recover():
                path=selected()
                if path:
                    w.destroy()
                    if self.load_workbook(path):
                        self.workbook_path=None;self._saved_signature=None
                        for state in self._tabs.values():state['modified']=True
                        self.modified=True;self._update_title()
            def delete():
                path=selected()
                if path and messagebox.askyesno('Recovery','Permanently delete the selected recovery snapshot?',parent=w):
                    try:path.unlink();tree.delete(tree.selection()[0])
                    except OSError as exc:messagebox.showerror('Recovery',str(exc),parent=w)
            ttk.Button(w,text='Open selected',command=recover).pack(side='left',padx=8,pady=8);ttk.Button(w,text='Delete selected',command=delete).pack(side='left',padx=8,pady=8);ttk.Button(w,text='Close',command=w.destroy).pack(side='right',padx=8,pady=8)
    return BackgroundApp
