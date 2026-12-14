"""Workbook persistence and optional recovery for the multi-tab editor."""
import os
import uuid
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog
from workbook import write_workbook, read_workbook


def install(Base, DB):
    class WorkbookApp(Base):
        def __init__(self,*a,**kw):
            self.workbook_path=None
            self._saved_signature=None
            self.sheet_names={}
            self.recovery_enabled=True
            self.recovery_dir=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local'/'state')/'LargeCSVedit'/'recovery'
            self.recovery_path=self.recovery_dir/(uuid.uuid4().hex+'.lcwb')
            self._recovery_signature=None
            self._recovery_job=None
            super().__init__(*a,**kw)
            self._recovery_job=self.after(120000,self.autosave_tick)
        def _build_ui(self):
            super()._build_ui()
            bar=self.nametowidget(self.cget('menu'))
            menu=next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')=='File')
            analysis=next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')=='Analysis')
            from signal_tools import open_tool
            analysis.add_command(label='Signal processing toolbox…',command=lambda:open_tool(self))
            from advanced_signal_ui import open_tool as advanced_tool
            analysis.add_command(label='Advanced signal analysis / NVH…',command=lambda:advanced_tool(self))
            self.bind("<Control-Shift-S>",lambda e:(self.save_workbook(),"break")[1])
            menu.add_separator()
            for label,fn in [('Open workbook…',self.open_workbook),('Save workbook…',self.save_workbook),('Save workbook as…',lambda:self.save_workbook(as_new=True)),('Rename worksheet…',self.rename_sheet),('Duplicate worksheet',self.duplicate_sheet),('Recover workbook…',self.recover_workbook),('Write recovery snapshot now',self.autosave_now),('Toggle automatic recovery',self.toggle_recovery)]:
                menu.add_command(label=label,command=fn)
        def _update_title(self):
            super()._update_title()
            if self._tab in self.sheet_names:
                self.notebook.tab(self._tab,text=self.sheet_names[self._tab]+(' *' if self.modified else ''))
        def rename_sheet(self):
            label=simpledialog.askstring('Worksheet','Worksheet name:',initialvalue=self.sheet_names.get(self._tab,self.notebook.tab(self._tab,'text').rstrip(' *')),parent=self)
            if label and label.strip():
                self.sheet_names[self._tab]=label.strip(); self._update_title()
        def snapshot_sheets(self):
            self.store_tab()
            return [(self.sheet_names.get(t,self.notebook.tab(t,'text').rstrip(' *')),self._tabs[t]['db'],{'widths':self._tabs[t]['col_widths'],'freeze':self._tabs[t]['freeze_cols'],'hidden_cols':self._tabs[t]['hidden_cols'],'hidden_ranges':(self._tabs[t]['filter_spec'] or {}).get('hidden_ranges',[])}) for t in self.notebook.tabs()]
        def signature(self,sheets=None):
            if sheets is None: sheets=self.snapshot_sheets()
            return repr([(n,id(db),db.conn.total_changes if db.conn else 0,db.headers,db.has_header,v) for n,db,v in sheets])
        def save_workbook(self,as_new=False):
            if not self.can_switch(): return False
            path=self.workbook_path if not as_new else None
            if not path:
                path=filedialog.asksaveasfilename(parent=self,title='Save workbook',defaultextension='.lcwb',filetypes=[('LargeCSVedit workbook','*.lcwb')])
            if not path: return False
            try:
                self.set_busy(True,'Saving workbook snapshot…')
                sheets=self.snapshot_sheets(); write_workbook(path,sheets); self.workbook_path=str(path)
                self._saved_signature=self.signature(sheets)
                self.status_var.set('Workbook saved: '+Path(path).name)
                return True
            except Exception as exc:
                messagebox.showerror('Workbook',str(exc),parent=self); return False
            finally: self.set_busy(False)
        def _state_for(self,db,view):
            rows=db.row_count(); cols=len(db.headers)
            if not isinstance(view,dict): raise ValueError('Invalid worksheet view metadata')
            widths=[max(45,min(800,int(w))) for w in view.get('widths',[])[:cols]]
            widths.extend([132]*(cols-len(widths)))
            hidden={int(k):max(45,min(800,int(v))) for k,v in view.get('hidden_cols',{}).items() if 0<=int(k)<cols}
            # Preserve hidden column geometry without hiding the entire sheet.
            if len(hidden)==cols: hidden={}
            for col in hidden: widths[col]=0
            freeze=max(0,min(cols,int(view.get('freeze',0))))
            if hidden: freeze=min(freeze,min(hidden))
            ranges=[(int(lo),int(hi)) for lo,hi in view.get('hidden_ranges',[]) if 0<=int(lo)<=int(hi)<rows]
            if len(ranges)>256: raise ValueError('Too many hidden row ranges')
            filter_spec={'hidden_ranges':ranges} if ranges else None
            if filter_spec and not db.filtered_row_count(filter_spec): filter_spec=None
            active_row=(db.filtered_base_index_at_view_position(0,filter_spec) if filter_spec else 0) if rows and cols else None
            active_col=next((i for i in range(cols) if i not in hidden),0)
            selected=(active_row,active_col) if active_row is not None else None
            return dict(db=db,modified=False,page_offset=0,active_row=active_row,active_col=active_col,sel_anchor=selected,sel_end=selected,filter_spec=filter_spec,col_widths=widths,freeze_cols=freeze,hidden_cols=hidden,multi_ranges=[],undo_stack=[],redo_stack=[],find_state={'term':'','replacement':'','case':False,'whole':False},header=db.has_header)
        def load_workbook(self,path,confirm=True):
            if not self.can_switch(): return False
            staged=[]
            try:
                staged=read_workbook(path,DB)
                states=[(label,self._state_for(db,view)) for label,db,view in staged]
                self.store_tab()
                if confirm and self.workspace_dirty():
                    if not messagebox.askyesno('Workbook','Replace all open worksheets? Unsaved changes will be discarded. Save a workbook first if needed.',parent=self): return False
                old=self._tabs; oldtabs=list(self.notebook.tabs()); oldnames=self.sheet_names; oldactive=self._tab
                self._switching=True
                newtabs={}; newnames={}
                try:
                    for label,state in states:
                        t=self.make_tab(); newtabs[t]=state; newnames[t]=label
                        self.notebook.tab(t,text=label)
                    self._tabs=newtabs; self.sheet_names=newnames
                    t=next(iter(newtabs)); self.notebook.select(t); self.restore_tab(t)
                except Exception:
                    self._tabs=old; self.sheet_names=oldnames
                    for t in newtabs:
                        self.notebook.forget(t); self.nametowidget(t).destroy()
                    self.notebook.select(oldactive); self.restore_tab(oldactive)
                    raise
                for tab in oldtabs:
                    self.notebook.forget(tab); self.nametowidget(tab).destroy()
                for state in old.values(): state['db'].close()
                staged=[]; self.workbook_path=str(path); self._recovery_signature=None
                self._saved_signature=self.signature()
                return True
            except Exception as exc:
                messagebox.showerror('Workbook',str(exc),parent=self); return False
            finally:
                self._switching=False
                for _,db,_ in staged: db.close()
        def load_path(self,path):
            if Path(path).suffix.lower()=='.lcwb': return self.load_workbook(path)
            return super().load_path(path)
        def open_workbook(self):
            path=filedialog.askopenfilename(parent=self,filetypes=[('LargeCSVedit workbook','*.lcwb')])
            if path: self.load_workbook(path)
        def duplicate_sheet(self):
            if not self.can_switch() or not self.db.conn: return
            label=self.sheet_names.get(self._tab,self.notebook.tab(self._tab,'text').rstrip(' *'))+' copy'
            db=DB(); source=self.db
            try:
                import json
                db.import_matrix_rows((json.loads(r[0]) for r in source.conn.execute('SELECT data FROM rows ORDER BY sort_key,id')),source.headers)
                db.has_header=source.has_header
                view=self.snapshot_sheets()[list(self.notebook.tabs()).index(self._tab)][2]
                state=self._state_for(db,view); state['modified']=True
            except Exception as exc:
                db.close(); messagebox.showerror('Duplicate worksheet',str(exc),parent=self); return
            self.store_tab(); t=self.make_tab(); self._tabs[t]=state; self.sheet_names[t]=label
            self.notebook.select(t); self.restore_tab(t)
        def toggle_recovery(self):
            self.recovery_enabled=not self.recovery_enabled
            self.status_var.set('Automatic recovery '+('enabled' if self.recovery_enabled else 'disabled'))
        def autosave_now(self,quiet=False):
            if not self.can_switch(): return
            try:
                sheets=self.snapshot_sheets()
                signature=self.signature(sheets)
                if quiet and signature==self._recovery_signature: return
                if not any(db.conn for _,db,_ in sheets): return
                self.recovery_dir.mkdir(parents=True,exist_ok=True)
                write_workbook(self.recovery_path,sheets); self._recovery_signature=signature
                self.status_var.set('Recovery snapshot saved')
            except Exception as exc:
                self.status_var.set('Recovery snapshot failed: '+str(exc))
                if not quiet: messagebox.showerror('Recovery',str(exc),parent=self)
        def autosave_tick(self):
            try:
                if self.recovery_enabled: self.autosave_now(quiet=True)
            finally: self._recovery_job=self.after(120000,self.autosave_tick)
        def recover_workbook(self):
            self.recovery_dir.mkdir(parents=True,exist_ok=True)
            path=filedialog.askopenfilename(parent=self,initialdir=self.recovery_dir,filetypes=[('Recovery snapshot','*.lcwb')])
            if path and self.load_workbook(path):
                self.workbook_path=None; self._saved_signature=None
                for state in self._tabs.values(): state['modified']=True
                self.modified=True; self._update_title()
        def workspace_dirty(self):
            sig=self.signature()
            if self._saved_signature is not None: return sig!=self._saved_signature
            return any(s['modified'] for s in self._tabs.values()) or bool(self.sheet_names) or len(self._tabs)>1
        def on_close(self):
            if not self.can_switch(): return
            if self.workbook_path or len(self.notebook.tabs())>1 or self.sheet_names:
                if self.workspace_dirty():
                    choice=messagebox.askyesnocancel('Workbook','Save all worksheets as a workbook before closing?',parent=self)
                    if choice is None or (choice and not self.save_workbook()): return
                self.store_tab()
                for state in self._tabs.values(): state['db'].close()
                self.destroy()
            else: super().on_close()
        def close_sheet(self):
            old=self._tab
            super().close_sheet()
            if old not in self._tabs: self.sheet_names.pop(old,None)
        def destroy(self):
            if self._recovery_job is not None:
                self.after_cancel(self._recovery_job); self._recovery_job=None
            # Normal application teardown only; a crash leaves the last snapshot.
            try: self.recovery_path.unlink(missing_ok=True)
            except OSError: pass
            super().destroy()
    return WorkbookApp
