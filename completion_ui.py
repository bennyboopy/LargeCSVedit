"""Frozen leading rows and explicit literal-column validation rules."""
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox
from validation_tools import MODES, normalize_rule, install_guard, audit
from spreadsheet_tools import multi_clause


def install(Base,DB):
    previous=DB.new_temp_db
    def new(db):
        previous(db);db.frozen_rows=0;db.validation_rules={}
    DB.new_temp_db=new
    previous_dimensions=DB.ensure_dimensions
    def dimensions(db,rows_needed,cols_needed):
        if getattr(db,"validation_rules",{}) and db.conn.grouped and cols_needed>len(db.headers):
            raise ValueError("Clear validation rules before expanding columns")
        return previous_dimensions(db,rows_needed,cols_needed)
    DB.ensure_dimensions=dimensions
    class CompletionApp(Base):
        def _build_ui(self):
            super()._build_ui()
            bar=self.nametowidget(self.cget('menu'))
            def menu(label):
                return next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')==label)
            view=menu('View');view.add_command(label='Freeze top rows…',command=self.freeze_rows_dialog)
            view.add_command(label='Unfreeze rows',command=lambda:self.set_frozen_rows(0))
            view.add_command(label='Freeze panes at active cell',command=self.freeze_at_active)
            view.add_command(label='Unfreeze panes',command=self.unfreeze_panes)
            data=menu('Data');data.add_command(label='Column data validation…',command=self.validation_dialog)
            data.add_command(label='Audit validation rules…',command=self.audit_validation)
            data.add_command(label='Clear all validation rules…',command=self.clear_validation)
        def effective_frozen_rows(self,capacity=None,total=None):
            requested=getattr(self.db,'frozen_rows',0)
            if not requested or not self.virtual_mode or self.filter_spec or not self.db.conn:return 0
            if capacity is None:capacity=max(1,(self.grid.canvas.winfo_height()-self._freeze_header_height)//self._freeze_row_height)
            if total is None:total=getattr(self,"_view_total",0)
            return max(0,min(requested,capacity-1,total-1))
        def set_frozen_rows(self,count):
            if not self.db.conn:return
            if not 0<=count<=20:raise ValueError('Freeze between 0 and 20 rows')
            self.db.frozen_rows=count;self.mark_modified();self.refresh_page()
        def freeze_at_active(self):
            if self.active_row is None or not self.virtual_mode or self.filter_spec or self.hidden_cols:
                messagebox.showinfo("Freeze panes","Select a cell in All rows mode with no filter or hidden columns.",parent=self);return
            if self.active_row>20 or self.active_row>=(self.grid.canvas.winfo_height()-self._freeze_header_height)//self._freeze_row_height or self.column_left(self.active_col)>=self.grid.canvas.winfo_width()-45:
                messagebox.showinfo("Freeze panes","Select a cell with at most 20 preceding rows and leave room for scrolling.",parent=self);return
            self.freeze_cols=self.active_col;self.set_frozen_rows(self.active_row)
        def unfreeze_panes(self):
            self.freeze_cols=0;self.set_frozen_rows(0)
        def freeze_rows_dialog(self):
            if not self.db.conn:return
            if not self.virtual_mode or self.filter_spec:
                messagebox.showinfo('Freeze rows','Use All rows mode without filtering or hidden rows.',parent=self);return
            n=simpledialog.askinteger('Freeze rows','Number of leading data rows (0–20):',initialvalue=getattr(self.db,'frozen_rows',0),minvalue=0,maxvalue=20,parent=self)
            if n is not None:self.set_frozen_rows(n)
        def update_status_selection(self):
            super().update_status_selection()
            n=getattr(self.db,'frozen_rows',0)
            if n and self.db.conn:self.status_var.set(self.status_var.get()+f' | Frozen rows: {self.effective_frozen_rows()}/{n}')
        def snapshot_sheets(self):
            sheets=super().snapshot_sheets()
            result=[]
            for tab,(name,db,view) in zip(self.notebook.tabs(),sheets):
                spec=self._tabs[tab]['filter_spec'] or {}
                criteria=spec.get('criteria',[dict(spec)] if 'col' in spec else [])
                result.append((name,db,{**view,'frozen_rows':getattr(db,'frozen_rows',0),'validation_rules':getattr(db,'validation_rules',{}),'criteria':criteria}))
            return result
        def _state_for(self,db,view):
            state=super()._state_for(db,view)
            n=view.get('frozen_rows',0)
            if type(n) is not int or not 0<=n<=20:raise ValueError('Invalid frozen row count')
            rules=view.get('validation_rules',{})
            if not isinstance(rules,dict) or len(rules)>1000:raise ValueError('Invalid validation rules')
            db.frozen_rows=n;db.validation_rules={k:normalize_rule(v) for k,v in rules.items() if db.headers.count(k)==1};install_guard(db)
            criteria=view.get('criteria',[])
            if criteria:
                if state['filter_spec']:raise ValueError('Cannot combine hidden rows and column filters')
                multi_clause({'criteria':criteria})
                if any(type(x.get('col')) is not int or not 0<=x['col']<len(db.headers) for x in criteria) or len({x['col'] for x in criteria})!=len(criteria):raise ValueError('Invalid saved filter columns')
                spec={'criteria':criteria};first=db.filtered_base_index_at_view_position(0,spec)
                state['filter_spec']=spec;state['active_row']=first;state['sel_anchor']=state['sel_end']=(first,state['active_col']) if first is not None else None
            return state
        def set_validation_rule(self,col,rule):
            key=self.db.headers[col]
            if self.db.headers.count(key)!=1:raise ValueError('Rename duplicate headers before adding validation')
            if rule is None:self.db.validation_rules.pop(key,None)
            else:
                if key not in self.db.validation_rules and len(self.db.validation_rules)>=1000:raise ValueError('At most 1,000 rules')
                self.db.validation_rules[key]=normalize_rule(rule)
            install_guard(self.db);self.mark_modified()
        def clear_validation(self):
            if self.db.conn and self.db.validation_rules and messagebox.askyesno('Validation','Clear all column validation rules?',parent=self):
                self.db.validation_rules={};install_guard(self.db);self.mark_modified()
        def validation_dialog(self):
            if not self.db.conn or not self.db.headers:return
            col=self.active_col;key=self.db.headers[col];old=self.db.validation_rules.get(key,{})
            w=tk.Toplevel(self);w.title('Validate column: '+key);w.transient(self);w.grab_set()
            mode=tk.StringVar(value=old.get('mode','number'));lo=tk.StringVar(value=str(old.get('low',0)));hi=tk.StringVar(value=str(old.get('high',100)));blank=tk.BooleanVar(value=old.get('allow_blank',True))
            for i,(label,var) in enumerate([('Rule',mode),('Minimum',lo),('Maximum',hi)]):
                ttk.Label(w,text=label).grid(row=i,column=0,padx=8,pady=4,sticky='w')
                entry=ttk.Combobox(w,textvariable=var,values=MODES,state='readonly') if i==0 else ttk.Entry(w,textvariable=var)
                entry.grid(row=i,column=1,padx=8,pady=4,sticky='ew')
            ttk.Label(w,text='Allowed list values (one per line)').grid(row=3,column=0,columnspan=2,sticky='w',padx=8)
            values=tk.Text(w,height=5,width=42);values.grid(row=4,column=0,columnspan=2,padx=8);values.insert('1.0','\n'.join(old.get('choices',[])))
            ttk.Checkbutton(w,text='Allow blank cells',variable=blank).grid(row=5,column=0,columnspan=2,sticky='w',padx=8)
            ttk.Label(w,text='Literal edits only. Existing/imported data and undo can contain invalid values; run Audit. Structural edits are blocked while rules exist.',wraplength=360).grid(row=6,column=0,columnspan=2,padx=8,pady=8)
            def save(remove=False):
                try:self.set_validation_rule(col,None if remove else {'mode':mode.get(),'low':lo.get(),'high':hi.get(),'allow_blank':blank.get(),'choices':values.get('1.0','end-1c').splitlines()});w.destroy()
                except Exception as exc:messagebox.showerror('Validation',str(exc),parent=w)
            ttk.Button(w,text='Apply',command=save).grid(row=7,column=0,pady=8);ttk.Button(w,text='Remove rule',command=lambda:save(True)).grid(row=7,column=1,pady=8)
        def audit_validation(self):
            if not self.db.conn:return
            self.set_busy(True,'Auditing original cells…')
            try:n,examples=audit(self.db)
            finally:self.set_busy(False)
            w=tk.Toplevel(self);w.title('Validation audit');w.geometry('660x360')
            ttk.Label(w,text=f'{n:,} violations; showing first {len(examples)}. Source data unchanged.').pack(padx=8,pady=8)
            tree=ttk.Treeview(w,columns=('row','column','value'),show='headings');tree.pack(fill='both',expand=True)
            for k in ('row','column','value'):tree.heading(k,text=k.title())
            for row,col,v in examples:tree.insert('','end',values=(row,col,v[:200]))
        def structural_edit_allowed(self):
            if getattr(self.db,'validation_rules',{}):
                messagebox.showinfo('Validation','Clear validation rules before inserting or deleting rows or columns.',parent=self);return False
            return super().structural_edit_allowed()
        def delete_disjoint(self,axis):
            if getattr(self.db,"validation_rules",{}):
                messagebox.showinfo("Validation","Clear validation rules before deleting rows or columns.",parent=self);return
            return super().delete_disjoint(axis)
        def rename_column(self,col):
            if getattr(self.db,'validation_rules',{}):
                messagebox.showinfo('Validation','Clear validation rules before renaming columns.',parent=self);return
            return super().rename_column(col)
        def history_step(self,redo=False):
            # Structural history can shift a rule onto a different header; guard it.
            h=getattr(self.db,'history',None)
            if getattr(self.db,'validation_rules',{}) and h:
                op=self.db.conn.execute('SELECT id,before_meta,after_meta FROM history_ops WHERE applied=? ORDER BY id '+('ASC' if redo else 'DESC')+' LIMIT 1',(int(not redo),)).fetchone()
                if op and (op[1]!=op[2] or self.db.conn.execute('SELECT 1 FROM history_rows WHERE op=? AND (old_key IS NOT new_key) LIMIT 1',(op[0],)).fetchone()):
                    messagebox.showinfo('Validation','Clear validation rules before structural undo or redo.',parent=self);return
            return super().history_step(redo)
    return CompletionApp
