"""Advanced spreadsheet controls; raw values and formula evaluation stay unchanged."""
import tkinter as tk
from tkinter import ttk,messagebox
from collections import Counter
import app_preferences as prefs
from spreadsheet_tools import OPS,NUM_OPS,FORMATS,COLORS,condition,multi_clause,distinct_values,validate_style,present,number

def install(Base,DB):
    previous_clause=DB._filter_clause
    previous_new=DB.new_temp_db
    def new(db):
        previous_new(db);db.conn.create_function('lc_finite_number',1,number,deterministic=True);db.column_styles={}
    DB.new_temp_db=new
    def clause(db,spec):
        return multi_clause(spec) if spec and 'criteria' in spec else previous_clause(db,spec)
    DB._filter_clause=clause
    class SpreadsheetApp(Base):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self.preferences_path=prefs.settings_path()
            try:self.apply_preferences(prefs.load(self.preferences_path))
            except Exception as exc:self.status_var.set('Preferences ignored: '+str(exc))
        def apply_preferences(self,data):
            data=prefs.validate(data)
            self.show_formula_values_var.set(data['formula_results']);self.recovery_enabled=data['recovery_enabled']
            self.page_size_combo.set(data['page_size']);self.change_page_size()
        def save_preferences(self):
            try:
                prefs.save(self.preferences_path,dict(version=1,page_size=self.page_size_combo.get(),formula_results=self.show_formula_values_var.get(),recovery_enabled=self.recovery_enabled));self.status_var.set('Current preferences saved locally')
            except Exception as exc:messagebox.showerror('Preferences',str(exc),parent=self)
        def reset_preferences(self):
            try:prefs.save(self.preferences_path,prefs.DEFAULTS);self.apply_preferences(prefs.DEFAULTS);self.status_var.set('Default preferences restored')
            except Exception as exc:messagebox.showerror('Preferences',str(exc),parent=self)
        def _build_ui(self):
            super()._build_ui()
            bar=self.nametowidget(self.cget('menu'))
            view=next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')=='View')
            view.add_command(label='Column display format / highlighting…',command=self.format_column_dialog)
            view.add_command(label='Clear column display formats',command=self.clear_formats)
            view.add_command(label='Save current preferences',command=self.save_preferences)
            view.add_command(label='Reset preferences to defaults',command=self.reset_preferences)
        def cell_presentation(self,shown,col):
            if not 0<=col<len(self.db.headers):return shown,'white'
            name=self.db.headers[col]
            style=getattr(self.db,'column_styles',{}).get(name)
            if style and self.db.headers.count(name)==1:return present(shown,style)
            return shown,'white'
        def refresh_page(self):
            # Drop ambiguous/deleted header-bound formats rather than apply to the wrong channel.
            styles=getattr(self.db,'column_styles',{})
            if styles:
                counts=Counter(self.db.headers)
                self.db.column_styles={k:v for k,v in styles.items() if counts[k]==1}
            return super().refresh_page()
        def snapshot_sheets(self):
            sheets=super().snapshot_sheets()
            return [(name,db,{**view,'column_styles':dict(getattr(db,'column_styles',{}))}) for name,db,view in sheets]
        def _state_for(self,db,view):
            state=super()._state_for(db,view)
            styles=view.get('column_styles',{})
            if not isinstance(styles,dict) or len(styles)>1000:raise ValueError('Invalid column styles')
            counts=Counter(db.headers)
            db.column_styles={k:validate_style(v) for k,v in styles.items() if counts[k]==1}
            return state
        def set_column_style(self,col,style):
            key=self.db.headers[col]
            if self.db.headers.count(key)!=1:raise ValueError('Use a unique column header for formatting')
            if len(self.db.column_styles)>=1000 and key not in self.db.column_styles:raise ValueError('Maximum 1,000 formatted columns')
            self.db.column_styles[key]=validate_style(style);self.mark_modified();self.grid.render()
        def clear_formats(self):
            if self.db.conn and getattr(self.db,'column_styles',{}):
                self.db.column_styles={};self.mark_modified();self.grid.render()
        def format_column_dialog(self):
            if not self.db.conn or not self.db.headers:return
            col=self.active_col; key=self.db.headers[col]
            if self.db.headers.count(key)!=1:messagebox.showinfo('Format','Rename duplicate headers before formatting.',parent=self);return
            old=self.db.column_styles.get(key,{})
            w=tk.Toplevel(self);w.title('Format column: '+key);w.transient(self);w.grab_set()
            vars={k:tk.StringVar(value=str(old.get(k,default) if old.get(k,default) is not None else '')) for k,default in [('mode','general'),('precision',3),('op','none'),('value',''),('high',''),('color','red')]}
            for i,(key2,label,choices) in enumerate([('mode','Number format',FORMATS),('precision','Decimal places (0–12)',None),('op','Highlight if',('none',)+NUM_OPS),('value','Threshold / lower',None),('high','Upper (between)',None),('color','Highlight color',tuple(COLORS))]):
                ttk.Label(w,text=label).grid(row=i,column=0,sticky='w',padx=8,pady=4)
                widget=ttk.Combobox(w,textvariable=vars[key2],values=choices,state='readonly') if choices else ttk.Entry(w,textvariable=vars[key2]);widget.grid(row=i,column=1,padx=8,pady=4)
            ttk.Label(w,text='Display only. Raw cells and CSV/analysis exports are unchanged.').grid(row=6,column=0,columnspan=2,padx=8,pady=6)
            def apply():
                try:self.set_column_style(col,{k:v.get() for k,v in vars.items()});w.destroy()
                except Exception as exc:messagebox.showerror('Format',str(exc),parent=w)
            def clear():
                self.db.column_styles.pop(key,None);self.mark_modified();self.grid.render();w.destroy()
            ttk.Button(w,text='Apply',command=apply).grid(row=7,column=0,pady=8);ttk.Button(w,text='Clear this column',command=clear).grid(row=7,column=1,pady=8)
        def current_criteria(self):
            spec=self.filter_spec or {}
            if 'criteria' in spec:return list(spec['criteria'])
            return [dict(spec)] if 'col' in spec else []
        def apply_criteria(self,criteria):
            if (self.filter_spec or {}).get('hidden_ranges'):raise ValueError('Unhide rows before applying column filters')
            if any(not 0<=int(x['col'])<len(self.db.headers) for x in criteria):raise ValueError('Invalid filter column')
            if len({int(x['col']) for x in criteria})!=len(criteria):raise ValueError('One condition per column')
            spec={'criteria':criteria} if criteria else None
            if spec:multi_clause(spec)
            if not self.db.dense_keys:self.db.rebalance_sort_keys()
            first=self.db.filtered_base_index_at_view_position(0,spec) if spec else (0 if self.db.row_count() else None)
            self.filter_spec=spec;self.multi_ranges=[];self.page_offset=0;self.active_row=first
            self.sel_anchor=self.sel_end=(first,self.active_col) if first is not None else None
            self.refresh_page()
        def filter_dialog(self,col=None):
            if not self.db.conn or not self.db.headers:return
            if (self.filter_spec or {}).get('hidden_ranges'):
                messagebox.showinfo('Filter','Unhide rows before applying column filters.',parent=self);return
            col=self.active_col if col is None else col
            w=tk.Toplevel(self);w.title('Column filters — AND across columns');w.transient(self);w.grab_set()
            labels=[f'{i+1}: {h}' for i,h in enumerate(self.db.headers)]
            choice=ttk.Combobox(w,values=labels,state='readonly',width=36);choice.current(col);choice.grid(row=0,column=0,columnspan=2,sticky='ew',padx=8,pady=4)
            op=tk.StringVar(value='selected'); value=tk.StringVar(); high=tk.StringVar(); case=tk.BooleanVar(); search=tk.StringVar(); info=tk.StringVar()
            ttk.Combobox(w,textvariable=op,values=OPS,state='readonly',width=15).grid(row=1,column=0,padx=8,sticky='w');ttk.Entry(w,textvariable=value).grid(row=1,column=1,padx=8,sticky='ew')
            ttk.Label(w,text='Upper bound (between)').grid(row=2,column=0,sticky='w',padx=8);ttk.Entry(w,textvariable=high).grid(row=2,column=1,padx=8,sticky='ew')
            ttk.Checkbutton(w,text='Match case for text conditions',variable=case).grid(row=3,column=0,columnspan=2,sticky='w',padx=8)
            ttk.Entry(w,textvariable=search).grid(row=4,column=0,sticky='ew',padx=8);lst=tk.Listbox(w,selectmode='extended',exportselection=False,height=9,width=52);lst.grid(row=5,column=0,columnspan=2,sticky='nsew',padx=8,pady=4)
            vals=[]; criteria=self.current_criteria()
            def others():return [x for x in criteria if x['col']!=choice.current()]
            def load_values():
                nonlocal vals
                try:
                    vals,truncated=distinct_values(self.db,choice.current(),{'criteria':others()} if others() else None,search.get());lst.delete(0,'end')
                    for x in vals:lst.insert('end','(blank)' if x=='' else repr(x))
                    selected=next((x.get('values',[]) for x in criteria if x['col']==choice.current() and x['op']=='selected'),[])
                    for i,x in enumerate(vals):
                        if x in selected:lst.selection_set(i)
                    info.set(f'{len(vals)} distinct values'+(' (limited; refine search)' if truncated else '')+f' | {len(criteria)} applied column conditions')
                except Exception as exc:info.set(str(exc))
            def change(event=None):
                old=next((x for x in criteria if x['col']==choice.current()),{})
                op.set(old.get('op','selected'));value.set(old.get('value',''));high.set(old.get('high',''));case.set(old.get('case',False));search.set('');lst.delete(0,'end');vals.clear();info.set(f'{len(criteria)} applied conditions. Click Load distinct values.')
            def apply(remove=False):
                try:
                    new=others()
                    if not remove:
                        item=dict(col=choice.current(),op=op.get(),value=value.get(),high=high.get(),case=case.get())
                        if item['op']=='selected':
                            item['values']=[vals[i] for i in lst.curselection()]
                            if not item['values']:raise ValueError('Select at least one value, or remove this column filter.')
                        condition(item);new.append(item)
                    self.apply_criteria(new);w.destroy()
                except Exception as exc:messagebox.showerror('Filter',str(exc),parent=w)
            choice.bind('<<ComboboxSelected>>',change);ttk.Button(w,text='Load distinct values',command=load_values).grid(row=4,column=1,padx=8)
            ttk.Button(w,text='Select all listed',command=lambda:lst.selection_set(0,'end')).grid(row=6,column=0,pady=4);ttk.Button(w,text='Deselect all',command=lambda:lst.selection_clear(0,'end')).grid(row=6,column=1,pady=4)
            ttk.Label(w,textvariable=info,wraplength=440).grid(row=7,column=0,columnspan=2,padx=8,pady=4)
            ttk.Button(w,text='Apply column condition',command=apply).grid(row=8,column=0,pady=8);ttk.Button(w,text='Remove column condition',command=lambda:apply(True)).grid(row=8,column=1,pady=8)
            change()
    return SpreadsheetApp
