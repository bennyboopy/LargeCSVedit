"""Small UI dialogs for advanced spreadsheet operations."""
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
from data_tools import sort_columns,regex_find,regex_replace,series


def install(Base):
    class DataApp(Base):
        def _build_ui(self):
            super()._build_ui()
            bar=self.nametowidget(self.cget('menu'))
            def menu(name):return next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')==name)
            menu('Data').add_command(label='Multi-column sort…',command=self.multi_sort_dialog)
            menu('Edit').add_command(label='Regex find / replace…',command=self.regex_dialog)
            menu('Edit').add_command(label='Fill numeric series…',command=self.series_dialog)
        def multi_sort_dialog(self):
            if not self.db.conn or not self.db.headers or not self.structural_edit_allowed():return
            labels=[f'{i+1}: {h}' for i,h in enumerate(self.db.headers)]
            w=tk.Toplevel(self);w.title('Multi-column sort');w.transient(self);w.grab_set();rows=[]
            ttk.Label(w,text='Sort by priority (first key is primary)').grid(row=0,column=0,columnspan=2,padx=8,pady=8)
            for i in range(min(5,len(labels))):
                c=ttk.Combobox(w,values=['(none)']+labels,state='readonly',width=35);c.grid(row=i+1,column=0,padx=8,pady=3);c.set(labels[self.active_col] if i==0 else '(none)')
                d=tk.BooleanVar(value=False);ttk.Checkbutton(w,text='Descending',variable=d).grid(row=i+1,column=1);rows.append((c,d))
            def apply():
                keys=[(labels.index(c.get()),d.get()) for c,d in rows if c.get()!='(none)']
                if not keys or len({c for c,_ in keys})!=len(keys):messagebox.showerror('Sort','Choose distinct columns.',parent=w);return
                if not messagebox.askyesno('Sort','Reorder all rows? Formulas move with their rows; references remain coordinates.',parent=w):return
                w.destroy()
                def work():
                    self.set_busy(True,'Sorting…')
                    try:sort_columns(self.db,keys);return True
                    finally:self.set_busy(False)
                if self.history_edit('Multi-column sort',work):self.mark_modified();self.page_offset=0;self.goto_cell(0,keys[0][0]);self.refresh_page()
            ttk.Button(w,text='Sort',command=apply).grid(row=len(rows)+1,column=0,columnspan=2,pady=8)
        def regex_dialog(self):
            if not self.db.conn:return
            w=tk.Toplevel(self);w.title('Regular expression find / replace');w.transient(self);w.grab_set()
            pat=tk.StringVar();rep=tk.StringVar();case=tk.BooleanVar();whole=tk.BooleanVar();status=tk.StringVar(value='Searches raw cell text, including formulas.')
            for i,(label,var) in enumerate([('Regex pattern',pat),('Replacement (supports backreferences)',rep)]):
                ttk.Label(w,text=label).grid(row=i,column=0,sticky='w',padx=8);ttk.Entry(w,textvariable=var,width=45).grid(row=i,column=1,padx=8,pady=5)
            ttk.Checkbutton(w,text='Case sensitive',variable=case).grid(row=2,column=0);ttk.Checkbutton(w,text='Whole cell',variable=whole).grid(row=2,column=1)
            ttk.Label(w,textvariable=status).grid(row=3,column=0,columnspan=2,pady=4)
            def find():
                try:
                    if not pat.get():return
                    hit=regex_find(self.db,pat.get(),self.active_row or 0,self.active_col if self.active_row is not None else -1,case.get(),whole.get())
                    if hit:self.goto_cell(*hit);status.set(f'Found row {hit[0]+1:,}, column {hit[1]+1:,}')
                    else:status.set('No match')
                except Exception as exc:status.set(str(exc))
            def replace():
                if not pat.get() or not messagebox.askyesno('Regex replace','Replace matches across the entire sheet, including formula text? One undoable operation.',parent=w):return
                def work():
                    self.set_busy(True,'Replacing regex matches…')
                    try:return regex_replace(self.db,pat.get(),rep.get(),case.get(),whole.get())
                    finally:self.set_busy(False)
                n=self.history_edit('Regex replace all',work)
                if n:self.mark_modified();self.refresh_page()
                if n is not None:status.set(f'Changed {n:,} cells')
            ttk.Button(w,text='Find next',command=find).grid(row=4,column=0,pady=8);ttk.Button(w,text='Replace all',command=replace).grid(row=4,column=1,pady=8)
        def series_dialog(self):
            if not self.db.conn or not self.single_range_required() or self.filter_spec or self.hidden_cols:return
            rect=self.normalized_selection()
            if not rect:return
            r,c,R,C=rect
            if r!=R and c!=C:messagebox.showinfo('Numeric series','Select a single row or column range.',parent=self);return
            start=simpledialog.askstring('Numeric series','Starting value:',initialvalue=self.raw_cell_by_position(r,c),parent=self)
            if start is None:return
            step=simpledialog.askstring('Numeric series','Increment:',initialvalue='1',parent=self)
            if step is None:return
            try:
                count=max(R-r,C-c)+1; values=series(start,step,count); first=next(values)
                if count>100000 and not messagebox.askyesno('Numeric series',f'Fill {count:,} cells? This can use substantial disk space.',parent=self):return
                import itertools
                def work():
                    stream=itertools.chain([first],values);pos=0
                    while True:
                        batch=list(itertools.islice(stream,1000))
                        if not batch:break
                        self.db.set_rect(r+pos,c,[[v] for v in batch]) if C==c else self.db.set_rect(r,c+pos,[batch]);pos+=len(batch)
                    return True
                if self.history_edit('Numeric series',work):self.mark_modified();self.refresh_page()
            except Exception as exc:messagebox.showerror('Numeric series',str(exc),parent=self)
    return DataApp
