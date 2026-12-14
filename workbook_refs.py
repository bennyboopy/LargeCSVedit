"""Safe workbook formula references and named address ranges (no executable code)."""
import re
import math
import json
from tkinter import messagebox, simpledialog
from pathlib import Path

CELL=r'\$?[A-Za-z]+\$?[1-9][0-9]*'
SHEET=r"(?:'(?:[^']|'')+'|[A-Za-z_][A-Za-z0-9_]*)"
NAME=r'[A-Za-z_][A-Za-z0-9_]{0,63}'
TOKEN=re.compile(rf"(?<![A-Za-z0-9_.$])(?:(?P<sheet>{SHEET})!)?(?P<a>{CELL})(?::(?P<b>{CELL}))?(?![A-Za-z0-9_])|(?P<name>@{NAME})(?![A-Za-z0-9_])")
NAMED=re.compile(NAME)

def sheet_label(text):
    return text[1:-1].replace("''", "'") if text.startswith("'") else text

def shift_refs(formula,dr,dc,parse,colname):
    if not isinstance(formula,str) or not formula.startswith('='):return formula
    def one(ref):
        c,r,ca,ra=parse(ref)
        c+=0 if ca else dc;r+=0 if ra else dr
        return '#REF!' if min(c,r)<0 else ('$' if ca else '')+colname(c)+('$' if ra else '')+str(r+1)
    def sub(m):
        if m['name']:return m[0]
        return (m['sheet']+'!' if m['sheet'] else '')+one(m['a'])+(':'+one(m['b']) if m['b'] else '')
    return TOKEN.sub(sub,formula)

def validate_names(data,db,parse):
    if not isinstance(data,dict) or len(data)>256:raise ValueError('Invalid named ranges')
    out={}
    for name,rect in data.items():
        if not isinstance(name,str) or not NAMED.fullmatch(name) or not isinstance(rect,(list,tuple)) or len(rect)!=4 or any(type(x)!=int for x in rect):raise ValueError('Invalid named range')
        r,c,z,d=rect
        if not (0<=r<=z<db.row_count() and 0<=c<=d<len(db.headers)):raise ValueError('Named range outside worksheet')
        key=name.casefold()
        if key in out:raise ValueError('Duplicate named range')
        out[key]=list(rect)
    return out

def install(Base,DB,api):
    parse=api['parse_cell_ref']; Error=api['FormulaError']; max_depth=api['MAX_FORMULA_DEPTH']; colname=api['excel_col_name']
    old_new=DB.new_temp_db
    def new(db):
        old_new(db);db.named_ranges={}
    DB.new_temp_db=new
    class ReferenceApp(Base):
        def _build_ui(self):
            super()._build_ui()
            bar=self.nametowidget(self.cget('menu'))
            menu=next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')=='Data')
            menu.add_separator();menu.add_command(label='Name selected range…',command=self.name_range_dialog);menu.add_command(label='Manage named ranges…',command=self.manage_names)
        def workbook_dbs(self):
            return [(t,self.sheet_names.get(t,self.notebook.tab(t,'text').rstrip(' *')),self.db if t==self._tab else state['db']) for t,state in self._tabs.items()]
        def target_db(self,label):
            matches=[db for t,name,db in self.workbook_dbs() if t in self.sheet_names and name.casefold()==label.casefold()]
            if len(matches)!=1:raise Error('Missing or ambiguous worksheet: '+label)
            return matches[0]
        def target_name(self,name):
            matches=[(db,db.named_ranges[name.casefold()]) for _,_,db in self.workbook_dbs() if name.casefold() in getattr(db,'named_ranges',{})]
            if len(matches)!=1:raise Error('Missing or ambiguous named range: '+name)
            return matches[0]
        def evaluate_formula(self,formula,visiting=None,depth=0):
            visited={(id(self.db),*k) if len(k)==2 else k for k in (visiting or set())}
            return self.eval_on_db(self.db,formula,visited,depth,[0])
        def eval_on_db(self,db,formula,visited,depth,budget):
            if depth>max_depth:raise Error('Formula dependency is too deep')
            if '#REF!' in formula:raise Error('Bad reference')
            def resolve(target,r,c,strict):
                budget[0]+=1
                if budget[0]>100000:raise Error('Formula reference limit exceeded (100,000 cells)')
                key=(id(target),r,c)
                if key in visited:raise Error('Circular reference')
                if not target.conn or c>=len(target.headers):
                    if strict:raise Error('Reference outside worksheet')
                    return '0'
                row=target.get_row_by_display_index(r)
                if row is None:
                    if strict:raise Error('Reference outside worksheet')
                    return '0'
                raw=row[2][c] if c<len(row[2]) else ''
                val=self.eval_on_db(target,raw,visited|{key},depth+1,budget) if isinstance(raw,str) and raw.startswith('=') else self.numeric_value(raw)
                if not isinstance(val,(int,float)) or not math.isfinite(val):raise Error('Non-finite formula value')
                return '('+str(val)+')'
            def sub(m):
                strict=bool(m['name'] or m['sheet'])
                if m['name']:
                    target,rect=self.target_name(m['name'][1:]);r,c,z,d=rect
                else:
                    target=self.target_db(sheet_label(m['sheet'])) if m['sheet'] else db
                    c,r,_,_=parse(m['a']);d,z,_,_=parse(m['b'] or m['a']);r,z=sorted((r,z));c,d=sorted((c,d))
                if (z-r+1)*(d-c+1)>100000-budget[0]:raise Error('Formula reference limit exceeded (100,000 cells)')
                return ','.join(resolve(target,i,j,strict) for i in range(r,z+1) for j in range(c,d+1))
            result=self.formula_engine.eval(TOKEN.sub(sub,formula[1:].strip()))
            if not isinstance(result,(int,float)) or not math.isfinite(result):raise Error('Non-finite formula result')
            return result
        def define_name(self,name,rect):
            if not NAMED.fullmatch(name):raise ValueError('Name must start with a letter or underscore, followed by up to 63 letters, digits or underscores')
            key=name.casefold();names=dict(getattr(self.db,'named_ranges',{}))
            if any(key in getattr(db,'named_ranges',{}) for _,_,db in self.workbook_dbs() if db is not self.db):raise ValueError('Name already belongs to another worksheet')
            if key in names:raise ValueError('Name already exists; remove it explicitly before redefining')
            names[key]=list(rect);self.db.named_ranges=validate_names(names,self.db,parse);self.mark_modified();self.grid.render()
        def name_range_dialog(self):
            rect=self.normalized_selection()
            if not rect or self.filter_spec or self.multi_ranges:return
            name=simpledialog.askstring('Named range','Name (reference in formulas as @name):',parent=self)
            if name:
                try:self.define_name(name,rect)
                except Exception as exc:messagebox.showerror('Named range',str(exc),parent=self)
        def manage_names(self):
            lines=[]
            for _,label,db in self.workbook_dbs():
                for key,(r,c,z,d) in getattr(db,'named_ranges',{}).items():lines.append(f'@{key}: {label}!{colname(c)}{r+1}:{colname(d)}{z+1}')
            if not lines:messagebox.showinfo('Named ranges','No named ranges defined.',parent=self);return
            key=simpledialog.askstring('Named ranges','\n'.join(lines[:50])+'\n\nEnter name to delete (or Cancel):',parent=self)
            if key:
                try:
                    db,_=self.target_name(key.lstrip('@'))
                    if messagebox.askyesno('Named ranges','Delete this name? Dependent formulas will show #ERR.',parent=self):
                        del db.named_ranges[key.lstrip('@').casefold()];self.mark_modified();self.grid.render()
                except Exception as exc:messagebox.showerror('Named ranges',str(exc),parent=self)
        def snapshot_sheets(self):
            return [(n,db,{**v,'named_ranges':dict(getattr(db,'named_ranges',{}))}) for n,db,v in super().snapshot_sheets()]
        def _state_for(self,db,view):
            state=super()._state_for(db,view);db.named_ranges=validate_names(view.get('named_ranges',{}),db,parse);return state
        def duplicate_sheet(self):
            old=set(self._tabs);super().duplicate_sheet()
            if self._tab not in old:self.db.named_ranges={}
        def has_workbook_links(self):
            # Conservative guard. Structural edits remain local transactions; never rewrite another sheet silently.
            for _,_,db in self.workbook_dbs():
                if getattr(db,'named_ranges',{}):return True
                if db.conn:
                    for (raw,) in db.conn.execute("SELECT data FROM rows WHERE data LIKE '%=%' AND (data LIKE '%!%' OR data LIKE '%@%')"):
                        if any(any(m['sheet'] or m['name'] for m in TOKEN.finditer(value)) for value in json.loads(raw) if isinstance(value,str) and value.startswith('=')):
                            return True
            return False
        def links_allow(self):
            if self.has_workbook_links():
                messagebox.showinfo('Workbook references','Structural changes, physical sorting and sheet replacement/rename are blocked while workbook links or named ranges exist. Remove the links/names first.',parent=self);return False
            return True
        def structural_edit_allowed(self):return super().structural_edit_allowed() and self.links_allow()
        def delete_disjoint(self,axis):
            if self.links_allow():return super().delete_disjoint(axis)
        def sort_active_column(self,descending=False):
            if self.links_allow():return super().sort_active_column(descending)
        def multi_sort_dialog(self):
            if self.links_allow():return super().multi_sort_dialog()
        def rename_sheet(self):
            if not self.links_allow():return
            label=simpledialog.askstring('Worksheet','Unique worksheet name:',initialvalue=self.sheet_names.get(self._tab,self.notebook.tab(self._tab,'text').rstrip(' *')),parent=self)
            if not label or not label.strip():return
            label=label.strip()
            if any(t!=self._tab and n.casefold()==label.casefold() for t,n,_ in self.workbook_dbs()):messagebox.showerror('Worksheet','Worksheet name already exists.',parent=self);return
            self.sheet_names[self._tab]=label;self._update_title()
        def close_sheet(self):
            if self.links_allow():return super().close_sheet()
        def load_path(self,path):
            if Path(path).suffix.lower()=='.lcwb' or self.links_allow():return super().load_path(path)
        def open_matlab(self):
            if self.links_allow():return super().open_matlab()
        def history_step(self,redo=False):
            # Check metadata and key changes, not merely the UI operation label.
            h=getattr(self.db,'history',None)
            if h and self.db.conn:
                op=self.db.conn.execute('SELECT id,before_meta,after_meta FROM history_ops WHERE applied=? ORDER BY id '+('ASC' if redo else 'DESC')+' LIMIT 1',(int(not redo),)).fetchone()
                if op and (op[1]!=op[2] or self.db.conn.execute('SELECT 1 FROM history_rows WHERE op=? AND (old_key IS NOT new_key) LIMIT 1',(op[0],)).fetchone()) and not self.links_allow():return
            return super().history_step(redo)
    return ReferenceApp
