"""Excel-style UI layer, independent of the storage and analysis modules."""
import json
import csv
import io
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from types import SimpleNamespace
from pathlib import Path


def install(BaseApp, BaseGrid, api):
    RH, HH, CW, H = (api[k] for k in ('ROW_HEADER_WIDTH','HEADER_HEIGHT','COL_WIDTH','ROW_HEIGHT'))
    name = api['APP_NAME']; colname=api['excel_col_name']; shift=api['shift_formula_refs']
    limit=api['CLIPBOARD_CELL_LIMIT']; textlimit=api['CLIPBOARD_TEXT_LIMIT']
    DB=api['CsvDatabase']
    adjust_span=api['structural_adjust_formula']
    def subtract_rect(a,b):
        """Return disjoint rectangles for a minus b, without expanding cells."""
        r,c,R,C=a; x,y,X,Y=b
        i,j,I,J=max(r,x),max(c,y),min(R,X),min(C,Y)
        if i>I or j>J: return [a]
        candidates=[(r,c,i-1,C),(I+1,c,R,C),(i,c,I,j-1),(i,J+1,I,C)]
        return [q for q in candidates if q[0]<=q[2] and q[1]<=q[3]]
    # View-only row hiding uses the existing indexed row/filter machinery.
    original_clause=DB._filter_clause
    def clause(db,spec):
        if spec and spec.get('hidden_ranges'):
            parts=[]; params=[]
            for lo,hi in spec['hidden_ranges']:
                parts.append('NOT (sort_key BETWEEN ? AND ?)'); params.extend((lo,hi))
            return ' AND '.join(parts),params
        return original_clause(db,spec)
    DB._filter_clause=clause

    class Grid(BaseGrid):
        def __init__(self,*args):
            super().__init__(*args)
            self._mode=None; self._drag_job=None; self._drag_event=None; self._handle=None
            self.canvas.bind('<Button-3>',self.on_context_menu)
            self.canvas.bind('<ButtonRelease-1>',self.release_drag)
            self.canvas.bind('<Motion>',self.hover)
        def destroy(self):
            self.stop_drag()
            super().destroy()
        def stop_drag(self):
            if self._drag_job is not None:
                try: self.after_cancel(self._drag_job)
                except tk.TclError: pass
            self._drag_job=None; self._drag_event=None
        def visible_columns(self):
            return [i for i in super().visible_columns() if self.app.column_width(i)>0]
        def boundary(self,e):
            if e.y>=HH: return None
            left=self.canvas.canvasx(0)
            frozen_edge=RH+self.app.frozen_columns_width()
            for i in self.visible_columns():
                edge=self.visual_column_left(i)+self.app.column_width(i)-left
                if i>=self.app.freeze_cols and edge<=frozen_edge: continue
                if edge>=RH and abs(e.x-edge)<=5: return i
            return None
        def hover(self,e):
            if self._mode is None:
                self.canvas.configure(cursor='sb_h_double_arrow' if self.boundary(e) is not None else ('crosshair' if self.hit_handle(e) else ''))
        def hit_handle(self,e):
            if not self._handle: return False
            x,y=self._handle
            return abs(self.canvas.canvasx(e.x)-x)<=6 and abs(self.canvas.canvasy(e.y)-y)<=6
        def draw_selection(self):
            super().draw_selection(); self._handle=None
            a=self.app; rect=a.normalized_selection()
            if a.multi_ranges:
                for r1,c1,r2,c2 in a.multi_ranges:
                    visible=[i for i,item in enumerate(a.page_rows) if r1<=item[3]<=r2]
                    if not visible: continue
                    for lo,hi in ((c1,min(c2,a.freeze_cols-1)),(max(c1,a.freeze_cols),c2)):
                        if lo<=hi:
                            self.canvas.create_rectangle(self.visual_column_left(lo),HH+visible[0]*H,self.visual_column_left(hi)+a.column_width(hi),HH+(visible[-1]+1)*H,outline='#0078d7',width=2,tags='selection')
                return
            if a.filter_spec or a.hidden_cols or not rect or not a.page_rows: return
            r1,c1,r2,c2=rect
            # Avoid a handle on whole-sheet/header selections.
            if r2-r1+1==a.db.row_count() and c2-c1+1==len(a.db.headers): return
            bbox=self.cell_bbox(r2,c2)
            if bbox and c2 in self.visible_columns():
                x,y,w,h=bbox; x+=w; y+=h
                self._handle=(x,y)
                self.canvas.create_rectangle(x-5,y-5,x+1,y+1,fill='#0078d7',outline='white',tags='selection')
        def select_header(self,axis,target,extend=False):
            a=self.app
            if not a.db.conn or not a.db.headers: return
            rows=a.db.row_count()
            if not rows:
                if axis=='col': a.active_col=target
                return
            if a.filter_spec:
                r=target if axis=='row' else (a.page_rows[0][3] if a.page_rows else None)
                c=target if axis=='col' else a.first_visible_col()
                a.active_row,a.active_col=r,c; a.sel_anchor=a.sel_end=(r,c) if r is not None else None
            else:
                old=a.sel_anchor
                if axis=='row':
                    first=old[0] if extend and old else target
                    a.sel_anchor=(first,0); a.sel_end=(target,len(a.db.headers)-1)
                    a.active_row,a.active_col=target,a.first_visible_col()
                else:
                    first=old[1] if extend and old else target
                    a.sel_anchor=(0,first); a.sel_end=(rows-1,target)
                    a.active_row=a.page_rows[0][3] if a.page_rows else 0; a.active_col=target
            a.update_formula_bar(); self.draw_selection(); self.canvas.focus_set()
        def on_click(self,e):
            self.stop_drag(); self._mode=None
            a=self.app
            if a.cell_editor is not None or not a.db.conn: return
            edge=self.boundary(e)
            if edge is not None:
                self._mode='resize'; self._resize=(edge,e.x,a.column_width(edge)); return 'break'
            if e.y<HH:
                pos=self.coords_to_cell(e,allow_header=True)
                if pos and pos[0]<0 and pos[1]>=0:
                    col=pos[1]; right=self.visual_column_left(col)+a.column_width(col)-self.canvas.canvasx(0)
                    if right-24<=e.x<=right-7:
                        a.filter_dialog(col);return 'break'
            if self.hit_handle(e):
                self._mode='fill'; self._source=a.normalized_selection(); self._target=None; return 'break'
            pos=self.coords_to_cell(e,allow_header=True)
            if pos is None: return
            r,c=pos; extend=bool(e.state&1) and not a.filter_spec
            if e.state&4 and not a.filter_spec and not a.hidden_cols and a.db.headers and a.db.row_count() and pos!=(-1,-1):
                target=(0,c,a.db.row_count()-1,c) if r<0 else ((r,0,r,len(a.db.headers)-1) if c<0 else (r,c,r,c))
                a.toggle_range(target); self.canvas.focus_set(); return 'break'
            a.multi_ranges=[]
            if r<0 and c<0: a.select_all_cells()
            elif r<0: self._mode='col'; self.select_header('col',c,extend)
            elif c<0: self._mode='row'; self.select_header('row',r,extend)
            else:
                self._mode='cell'; super().on_click(e)
        def on_double_click(self,e):
            edge=self.boundary(e)
            if edge is not None:
                self._mode=None; self.app.active_col=edge; self.app.autofit_active_column(); return 'break'
            self.app.multi_ranges=[]
            return super().on_double_click(e)
        def on_drag(self,e):
            a=self.app; mode=self._mode
            if mode=='resize':
                col,x,w=self._resize; a.col_widths[col]=max(45,min(800,w+e.x-x)); self.render(); return 'break'
            if not mode or a.filter_spec: return
            self._drag_event=(e.x,e.y)
            self.drag_at(e.x,e.y)
            if self._drag_job is None: self._drag_job=self.after(90,self.drag_tick)
        def drag_at(self,x,y):
            a=self.app; mode=self._mode
            if not a.page_rows: return
            w=self.canvas.winfo_width(); h=self.canvas.winfo_height()
            x=max(1,min(w-2,x)); y=max(1,min(h-2,y))
            last_y=HH+len(a.page_rows)*H-1-self.canvas.canvasy(0)
            y=min(y,max(HH+1,last_y))
            if mode=='row': x=5; y=max(HH+1,y)
            elif mode=='col': y=5; x=max(RH+1,x)
            else: x=max(RH+1,x); y=max(HH+1,y)
            pos=self.coords_to_cell(SimpleNamespace(x=x,y=y),allow_header=mode in ('row','col'))
            if pos is None: return
            r,c=pos
            if mode in ('row','col'):
                target=r if mode=='row' else c
                if target>=0: self.select_header(mode,target,True)
            elif mode=='cell': super().on_drag(SimpleNamespace(x=x,y=y))
            elif mode=='fill':
                r1,c1,r2,c2=self._source
                vr=max(r1-r,0,r-r2); vc=max(c1-c,0,c-c2)
                if vr==vc==0: self._target=None
                elif vr>=vc: self._target=(min(r1,r),c1,max(r2,r),c2)
                else: self._target=(r1,min(c1,c),r2,max(c2,c))
                self.canvas.delete('fill_preview')
                if self._target:
                    lo,lc,hi,hc=self._target
                    visible=[i for i,item in enumerate(a.page_rows) if lo<=item[3]<=hi]
                    if visible:
                        self.canvas.create_rectangle(self.visual_column_left(lc),HH+visible[0]*H,self.visual_column_left(hc)+a.column_width(hc),HH+(visible[-1]+1)*H,outline='#0078d7',dash=(4,3),width=2,tags='fill_preview')
        def drag_tick(self):
            self._drag_job=None
            if not self._drag_event or self._mode not in ('row','col','cell','fill'): return
            x,y=self._drag_event; a=self.app
            changed=False
            if self._mode!='col' and a.virtual_mode:
                delta=-3 if y<HH else (3 if y>=self.canvas.winfo_height()-8 else 0)
                if delta:
                    a.page_offset=max(0,min(a.page_offset+delta,max(0,a._view_total-a.page_size))); a.refresh_page(); changed=True
            if self._mode!='row':
                dx=-1 if x<RH else (1 if x>=self.canvas.winfo_width()-8 else 0)
                if dx: self.on_xscroll('scroll',dx,'units'); changed=True
            if changed: self.drag_at(x,y)
            self._drag_job=self.after(90,self.drag_tick)
        def release_drag(self,e):
            self.stop_drag(); mode=self._mode; self._mode=None
            self.canvas.delete('fill_preview'); self.canvas.configure(cursor='')
            if mode=='fill' and self._target: self.app.fill_pattern(self._source,self._target)
        def on_context_menu(self,e):
            a=self.app
            if not a.db.conn or a.cell_editor is not None: return 'break'
            pos=self.coords_to_cell(e,allow_header=True)
            if pos is None or pos==(-1,-1): return 'break'
            r,c=pos; rect=a.normalized_selection()
            if a.multi_ranges:
                inside=any((r<0 or q[0]<=r<=q[2]) and (c<0 or q[1]<=c<=q[3]) for q in a.multi_ranges)
                if inside:
                    if getattr(self,'_context_menu',None): self._context_menu.destroy()
                    m=self._context_menu=tk.Menu(self.canvas,tearoff=False)
                    m.add_command(label='Clear selected cells',command=a.clear_selection)
                    if all(q[1]==0 and q[3]==len(a.db.headers)-1 for q in a.multi_ranges):
                        m.add_command(label='Delete selected rows',command=lambda:a.delete_disjoint('row'))
                    if all(q[0]==0 and q[2]==a.db.row_count()-1 for q in a.multi_ranges):
                        m.add_command(label='Delete selected columns',command=lambda:a.delete_disjoint('col'))
                    m.add_command(label='Select active cell only',command=lambda:a.goto_cell(a.active_row,a.active_col))
                    try: m.tk_popup(e.x_root,e.y_root)
                    finally: m.grab_release()
                    return 'break'
                a.multi_ranges=[]
                rect=None
            keep=rect and (r<0 or rect[0]<=r<=rect[2]) and (c<0 or rect[1]<=c<=rect[3])
            if not keep:
                if r<0: self.select_header('col',c)
                elif c<0: self.select_header('row',r)
                else:
                    a.active_row,a.active_col=r,c; a.sel_anchor=a.sel_end=(r,c)
            rect=a.normalized_selection()
            a.update_formula_bar(); self.draw_selection(); self.canvas.focus_set()
            if getattr(self,'_context_menu',None): self._context_menu.destroy()
            m=self._context_menu=tk.Menu(self.canvas,tearoff=False)
            state='disabled' if a.filter_spec or a.hidden_cols else 'normal'
            for label,fn in [('Cut',a.cut_selection),('Copy',a.copy_selection),('Paste',a.paste_selection),('Paste Special…',a.paste_special_dialog)]: m.add_command(label=label,command=fn)
            if r<0 and c>=0: m.add_command(label='Filter this column…',command=lambda:a.filter_dialog(c))
            m.add_separator()
            for axis,target in [('row',r),('col',c)]:
                if target<0: continue
                lo,hi=((rect[0],rect[2]) if axis=='row' else (rect[1],rect[3])) if rect else (target,target)
                n=hi-lo+1; noun='rows' if axis=='row' else 'columns'; singular=noun[:-1]
                first,last=(str(lo+1),str(hi+1)) if axis=='row' else (colname(lo),colname(hi))
                above,below=('above','below') if axis=='row' else ('left of','right of')
                labels=(f'Insert {singular} {above} {first}',f'Insert {singular} {below} {last}',f'Delete {singular} {first}') if n==1 else (f'Insert {n:,} {noun} {above} {first}',f'Insert {n:,} {noun} {below} {last}',f'Delete {noun} {first}–{last}')
                for label,i,op in zip(labels,(lo,hi+1,lo),('insert','insert','delete')):
                    m.add_command(label=label,state=state,command=lambda ax=axis,ix=i,k=n,o=op:a.edit_structure_span(ax,ix,k,o))
                for side,i in [(above,lo),(below,hi+1)]:
                    m.add_command(label=f'Insert N {noun} {side}…',state=state,command=lambda ax=axis,ix=i:a.insert_quantity(ax,index=ix))
                m.add_command(label=f'Hide selected {noun}',command=lambda ax=axis:a.hide_selection(ax)); m.add_separator()
            m.add_command(label='Unhide all rows',command=lambda:a.unhide('row')); m.add_command(label='Unhide all columns',command=lambda:a.unhide('col'))
            try: m.tk_popup(e.x_root,e.y_root)
            finally: m.grab_release()
            return 'break'

    class App(BaseApp):
        def __init__(self,*args,**kwargs):
            self.hidden_cols={}; self.multi_ranges=[]; self._tabs={}; self._tab=None; self._switching=False
            self._clip_values=None; self._clip_text=None
            super().__init__(*args,**kwargs)
        def _build_ui(self):
            super()._build_ui()
            for key,fn in [('Control-d',self.fill_down),('Control-r',self.fill_right),('Shift-space',self.select_entire_row),('Control-a',self.select_all_cells)]:
                self.grid.canvas.bind('<'+key+'>',lambda e,f=fn:(f(),'break')[1])
            menubar=self.nametowidget(self.cget('menu'))
            def menu(label):
                for i in range(menubar.index('end')+1):
                    if menubar.type(i)=='cascade' and menubar.entrycget(i,'label')==label:
                        return self.nametowidget(menubar.entrycget(i,'menu'))
            edit=menu('Edit'); edit.add_command(label='Paste Special…',command=self.paste_special_dialog)
            view=menu('View')
            for label,fn in [('Hide selected rows',lambda:self.hide_selection('row')),('Hide selected columns',lambda:self.hide_selection('col')),('Unhide all rows',lambda:self.unhide('row')),('Unhide all columns',lambda:self.unhide('col'))]: view.add_command(label=label,command=fn)
            structure=menu('Insert / Delete')
            for axis,side,before in [('row','above',True),('row','below',False),('col','left',True),('col','right',False)]:
                label=f'Insert N {"rows" if axis=="row" else "columns"} {side}…'
                existing=[structure.entrycget(i,'label') for i in range(structure.index('end')+1) if structure.type(i)=='command']
                if label not in existing: structure.add_command(label=label,command=lambda ax=axis,b=before:self.insert_quantity(ax,b))
            file=menu('File'); file.add_command(label='New worksheet',command=self.new_sheet); file.add_command(label='Close worksheet',command=self.close_sheet)
            bar=ttk.Frame(self); bar.pack(fill='x',before=self.grid)
            self.notebook=ttk.Notebook(bar,height=1); self.notebook.pack(side='left',fill='x',expand=True)
            ttk.Button(bar,text='+ Sheet',command=self.new_sheet).pack(side='left'); ttk.Button(bar,text='Close sheet',command=self.close_sheet).pack(side='left')
            self._tab=self.make_tab(); self.notebook.select(self._tab)
            self.notebook.bind('<<NotebookTabChanged>>',self.switch_sheet)
        def toggle_range(self,target):
            existing=self.multi_ranges or ([self.normalized_selection()] if self.normalized_selection() else [])
            # If the entire clicked target is covered, toggle it off; otherwise union it.
            uncovered=[target]
            for rect in existing:
                uncovered=[piece for q in uncovered for piece in subtract_rect(q,rect)]
            result=existing+uncovered if uncovered else [piece for q in existing for piece in subtract_rect(q,target)]
            if not result: result=[target]
            if len(result)>256:
                messagebox.showinfo(name,'At most 256 disjoint selection rectangles.',parent=self); return
            self.multi_ranges=result if len(result)>1 else []
            q=result[-1]; self.sel_anchor=(q[0],q[1]); self.sel_end=(q[2],q[3]); self.active_row,self.active_col=q[0],q[1]
            self.update_formula_bar(); self.grid.draw_selection()
        def selection_cell_count(self):
            return sum((r2-r1+1)*(c2-c1+1) for r1,c1,r2,c2 in self.multi_ranges) if self.multi_ranges else super().selection_cell_count()
        def update_status_selection(self):
            super().update_status_selection()
            if self.multi_ranges: self.status_var.set(f'{self.db.row_count():,} rows × {len(self.db.headers):,} columns | {len(self.multi_ranges)} disjoint ranges, {self.selection_cell_count():,} cells')
        def single_range_required(self):
            if self.multi_ranges:
                messagebox.showinfo(name,'This operation requires one contiguous selection. Ctrl+click again or select a single range.',parent=self); return False
            return True
        def hidden_edit_allowed(self):
            rect=self.normalized_selection()
            if rect and any(rect[1]<=c<=rect[3] for c in self.hidden_cols):
                messagebox.showinfo(name,'Selection includes hidden columns. Unhide them before editing this range.',parent=self); return False
            return True
        def clear_selection(self):
            if not self.hidden_edit_allowed(): return
            if not self.multi_ranges: return super().clear_selection()
            if not messagebox.askyesno(name,f'Clear {self.selection_cell_count():,} selected cells?',parent=self): return
            def apply():
                for r,c,R,C in self.multi_ranges:
                    cur=self.db.conn.execute('SELECT id,data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?',(R-r+1,r))
                    while True:
                        rows=cur.fetchmany(500)
                        if not rows: break
                        updates=[]
                        for rid,raw in rows:
                            vals=json.loads(raw); vals.extend(['']*max(0,C+1-len(vals))); vals[c:C+1]=['']*(C-c+1); updates.append((json.dumps(vals,ensure_ascii=False),rid))
                        self.db.conn.executemany('UPDATE rows SET data=? WHERE id=?',updates)
                    cur.close()
                return True
            if self.history_edit('Clear disjoint selection',apply): self.mark_modified(); self.refresh_page()
        def cut_selection(self):
            if self.single_range_required() and self.hidden_edit_allowed(): return super().cut_selection()
        def paste_selection(self):
            if self.hidden_cols:
                messagebox.showinfo(name,"Unhide columns before pasting.",parent=self); return
            if self.single_range_required(): return super().paste_selection()
        def fill_down(self):
            if self.single_range_required() and self.hidden_edit_allowed(): return super().fill_down()
        def fill_right(self):
            if self.single_range_required() and self.hidden_edit_allowed(): return super().fill_right()
        def begin_cell_edit(self):
            if self.single_range_required(): return super().begin_cell_edit()
        def begin_cell_edit_with_initial(self,initial):
            if self.single_range_required(): return super().begin_cell_edit_with_initial(initial)
        def apply_formula_bar(self):
            if self.single_range_required(): return super().apply_formula_bar()
        def first_visible_col(self): return next((i for i in range(len(self.db.headers)) if i not in self.hidden_cols),0)
        def select_entire_row(self):
            self.multi_ranges=[]
            if self.active_row is not None: self.grid.select_header('row',self.active_row)
        def select_all_cells(self):
            if not self.db.conn or not self.db.headers or not self.db.row_count() or self.filter_spec: return
            self.multi_ranges=[]
            self.sel_anchor=(0,0); self.sel_end=(self.db.row_count()-1,len(self.db.headers)-1)
            if self.active_row is None: self.active_row=0
            self.grid.draw_selection(); self.update_status_selection(); self.grid.canvas.focus_set()
        def select_entire_column(self):
            self.multi_ranges=[]
            self.grid.select_header('col',self.active_col)
        def structural_edit_allowed(self):
            if not self.single_range_required(): return False
            if self.hidden_cols:
                messagebox.showinfo(name,'Unhide columns before structural edits.',parent=self); return False
            return super().structural_edit_allowed()
        def filter_dialog(self):
            self.multi_ranges=[]
            return super().filter_dialog()
        def hide_selection(self,axis):
            if not self.single_range_required(): return
            rect=self.normalized_selection()
            if not rect or not self.db.conn: return
            if axis=='row':
                if self.filter_spec:
                    messagebox.showinfo(name,'Clear the filter or unhide rows before hiding another row range.',parent=self); return
                lo,hi=rect[0],rect[2]
                if hi-lo+1>=self.db.row_count(): return
                if not self.db.dense_keys: self.db.rebalance_sort_keys()
                self.filter_spec={'hidden_ranges':[(lo,hi)]}
                self.active_row=hi+1 if hi+1<self.db.row_count() else lo-1
                self.sel_anchor=self.sel_end=(self.active_row,self.active_col); self.page_offset=max(0,min(lo,self.active_row))
            else:
                lo,hi=rect[1],rect[3]
                if lo<self.freeze_cols:
                    messagebox.showinfo(name,'Unfreeze columns before hiding them.',parent=self); return
                if len(set(self.hidden_cols)|set(range(lo,hi+1)))>=len(self.db.headers): return
                self.ensure_column_widths()
                for i in range(lo,hi+1):
                    if i not in self.hidden_cols: self.hidden_cols[i]=self.col_widths[i]; self.col_widths[i]=0
                self.active_col=self.first_visible_col(); self.sel_anchor=self.sel_end=(self.active_row,self.active_col) if self.active_row is not None else None
            self.refresh_page()
        def unhide(self,axis):
            if axis=='row':
                if self.filter_spec and self.filter_spec.get('hidden_ranges'): self.clear_filter()
            else:
                for c,w in self.hidden_cols.items():
                    if c<len(self.col_widths): self.col_widths[c]=w
                self.hidden_cols.clear(); self.refresh_page()
        def freeze_columns_dialog(self):
            if self.hidden_cols:
                messagebox.showinfo(name,'Unhide columns before changing the frozen pane.',parent=self); return
            return super().freeze_columns_dialog()
        def move_active(self,dr,dc,extend=False):
            self.multi_ranges=[]
            if dc and self.hidden_cols:
                target=self.active_col+dc; step=1 if dc>0 else -1
                while target in self.hidden_cols: target+=step
                if not 0<=target<len(self.db.headers): return
                dc=target-self.active_col
            return super().move_active(dr,dc,extend)
        def goto_cell(self,row,col):
            self.multi_ranges=[]
            if col in self.hidden_cols: self.unhide('col')
            return super().goto_cell(row,col)
        def history_step(self,redo=False):
            self.multi_ranges=[]
            if self.hidden_cols: self.unhide("col")
            return super().history_step(redo)
        def sort_active_column(self,descending=False):
            if not self.single_range_required(): return
            if self.hidden_cols or (self.filter_spec and self.filter_spec.get('hidden_ranges')):
                messagebox.showinfo(name,'Unhide rows and columns before sorting.',parent=self); return
            return super().sort_active_column(descending)
        def clipboard_text_to_matrix(self,text):
            return [r or [''] for r in csv.reader(io.StringIO(text),delimiter='\t')] or [['']]
        def copy_selection(self):
            if not self.single_range_required(): return False
            result=super().copy_selection()
            if result:
                self._clip_text=self.internal_clipboard_source[3]; self._clip_values={}
                self._clip_origin=self.internal_clipboard_source[:2]
                # Snapshot evaluated values at copy time, not at paste time.
                # Store only formula cells; ordinary text is already in the clipboard.
                if '=' in self._clip_text:
                    sr,sc=self._clip_origin
                    for i,row in enumerate(self.clipboard_text_to_matrix(self._clip_text)):
                        for j,v in enumerate(row):
                            if v.startswith('='):
                                try: value=str(self.evaluate_formula(v,{(sr+i,sc+j)}))
                                except Exception: value='#ERR'
                                self._clip_values[i,j]=value
            return result
        def clip_values(self,matrix):
            return [[self._clip_values.get((i,j),v) for j,v in enumerate(row)] for i,row in enumerate(matrix)]
        def paste_special_dialog(self):
            if not self.single_range_required(): return
            dlg=tk.Toplevel(self); dlg.title('Paste Special'); dlg.transient(self); dlg.grab_set()
            mode=tk.StringVar(value='values'); transpose=tk.BooleanVar(value=False)
            for label,val in [('Values (evaluate copied formulas)','values'),('Formulas only (keep other destination cells)','formulas'),('All','all')]: ttk.Radiobutton(dlg,text=label,value=val,variable=mode).pack(anchor='w',padx=12,pady=3)
            ttk.Checkbutton(dlg,text='Transpose',variable=transpose).pack(anchor='w',padx=12,pady=5)
            def apply():
                m,t=mode.get(),transpose.get(); dlg.destroy(); self.paste_special(m,t)
            ttk.Button(dlg,text='Paste',command=apply).pack(pady=8)
        def paste_special(self,mode='all',transpose=False):
            if self.active_row is None or not self.single_range_required(): return
            if self.filter_spec or self.hidden_cols:
                messagebox.showinfo(name,'Unhide rows/columns and clear the filter before Paste Special.',parent=self); return
            try: text=self.clipboard_get()
            except tk.TclError: return
            if len(text)>textlimit: return
            matrix=self.clipboard_text_to_matrix(text); width=max(map(len,matrix),default=0)
            if not width or len(matrix)*width>limit:
                messagebox.showinfo(name,'Clipboard exceeds the cell limit.',parent=self); return
            internal=text==self._clip_text and self.internal_clipboard_source is not None
            if mode=='values':
                if internal:
                    matrix=self.clip_values(matrix)
                elif any(v.startswith('=') for row in matrix for v in row):
                    messagebox.showinfo(name,'External formula text has no cached values. Copy evaluated values from the source application.',parent=self); return
            sr,sc=self._clip_origin if internal else (0,0); dr,dc=self.active_row,self.active_col
            rows=len(matrix); nr,nc=(width,rows) if transpose else (rows,width)
            out=[['']*nc for _ in range(nr)]
            for i,row in enumerate(matrix):
                for j,v in enumerate(row):
                    r,c=(j,i) if transpose else (i,j)
                    if mode=='formulas' and not v.startswith('='): continue
                    if internal and mode!='values': v=shift(v,dr+r-sr-i,dc+c-sc-j)
                    out[r][c]=v
            if mode=='formulas':
                for i in range(nr):
                    for j in range(nc):
                        if not out[i][j].startswith('='): out[i][j]=self.raw_cell_by_position(dr+i,dc+j)
            self.replace_rect(dr,dc,out,label='Paste Special'); self.sel_anchor=(dr,dc); self.sel_end=(dr+nr-1,dc+nc-1); self.refresh_page()
        def fill_pattern(self,source,target):
            if not self.single_range_required(): return
            if self.filter_spec or self.hidden_cols: return
            r1,c1,r2,c2=source; a,b,z,d=target; nr,nc=r2-r1+1,c2-c1+1
            if nr*nc>limit: messagebox.showinfo(name,'Fill source exceeds the cell limit.',parent=self); return
            if (z-a+1)*(d-b+1)>100000 and not messagebox.askyesno(name,'Apply large fill with disk-backed undo?',parent=self): return
            pattern=self.db.get_rect(r1,c1,r2,c2)
            from spreadsheet_tools import infer_series,series_value
            vertical=nc==1 and nr>=2 and b==c1 and d==c2
            horizontal=nr==1 and nc>=2 and a==r1 and z==r2
            seed=infer_series([row[0] for row in pattern] if vertical else pattern[0]) if vertical or horizontal else None
            def apply():
                batch=[]; start=a; self.set_busy(True,'Filling pattern…')
                try:
                    for r in range(a,z+1):
                        pr=(r-r1)%nr; row=[]
                        for c in range(b,d+1):
                            pc=(c-c1)%nc
                            if seed and not (r1<=r<=r2 and c1<=c<=c2):row.append(series_value(seed,r-r1 if vertical else c-c1))
                            else:row.append(shift(pattern[pr][pc],r-r1-pr,c-c1-pc))
                        batch.append(row)
                        if len(batch)>=max(1,min(1000,100000//(d-b+1))): self.db.set_rect(start,b,batch); start=r+1; batch=[]
                    if batch: self.db.set_rect(start,b,batch)
                finally: self.set_busy(False)
                self.mark_modified(); self.sel_anchor=(a,b); self.sel_end=(z,d); self.refresh_page()
            self.history_edit('Fill pattern',apply)
        def insert_quantity(self,axis,before=True,index=None):
            if not self.db.conn or not self.structural_edit_allowed(): return
            rect=self.normalized_selection()
            if index is None:
                if rect:
                    lo,hi=(rect[0],rect[2]) if axis=='row' else (rect[1],rect[3]); index=lo if before else hi+1
                else: index=self.db.row_count() if axis=='row' else len(self.db.headers)
            count=simpledialog.askinteger(name,'Number to insert:',minvalue=1,parent=self)
            if count is not None: self.edit_structure_span(axis,index,count,'insert')
        def edit_structure_span(self,axis,index,count,operation):
            if not self.db.conn or not self.structural_edit_allowed(): return
            db=self.db; total=db.row_count() if axis=='row' else len(db.headers)
            if axis not in ('row','col') or operation not in ('insert','delete') or count<1 or index<0 or index>total or operation=='delete' and index+count>total: return
            if axis=='col' and operation=='delete' and count==total:
                messagebox.showinfo(name,'Keep at least one column.',parent=self); return
            label=None
            if axis=='col' and operation=='insert' and count==1:
                label=simpledialog.askstring(name,'New column name (blank = automatic):',parent=self)
                if label is None: return
            if (count>1 or (axis=='col' and operation=='delete')) and not messagebox.askyesno(name,f'{operation.title()} {count:,} {"rows" if axis=="row" else "columns"}? One undoable operation.',parent=self): return
            def apply():
                self.set_busy(True,'Updating matrix and formula references…')
                try:
                    self.mutate_structure(axis,index,count,operation,label)
                    return True
                finally: self.set_busy(False)
            if not self.history_edit(f'{operation.title()} {count} {axis}s',apply): return
            if axis=='col':
                if operation=='insert': self.col_widths[index:index]=[CW]*count
                else: del self.col_widths[index:index+count]
            self.active_row=min(index if axis=='row' else self.active_row or 0,db.row_count()-1) if db.row_count() else None
            self.active_col=min(index if axis=='col' else self.active_col,max(0,len(db.headers)-1)); self.sel_anchor=self.sel_end=(self.active_row,self.active_col) if self.active_row is not None and db.headers else None
            self.mark_modified(); self.refresh_page(); self.ensure_active_visible()
        def mutate_structure(self,axis,index,count,operation,label=None):
            db=self.db
            if axis=='row':
                if not db.dense_keys: db.rebalance_sort_keys()
                if operation=='insert':
                    db.conn.execute('UPDATE rows SET sort_key=sort_key+? WHERE sort_key>=?',(count,index))
                    blank=json.dumps(['']*len(db.headers)); db.conn.executemany('INSERT INTO rows(sort_key,data) VALUES (?,?)',((float(i),blank) for i in range(index,index+count)))
                else:
                    db.conn.execute('DELETE FROM rows WHERE sort_key>=? AND sort_key<?',(index,index+count)); db.conn.execute('UPDATE rows SET sort_key=sort_key-? WHERE sort_key>=?',(count,index+count))
                db.dense_keys=True
            else:
                width=len(db.headers); cur=db.conn.execute('SELECT id,data FROM rows ORDER BY id')
                while True:
                    chunk=cur.fetchmany(500)
                    if not chunk: break
                    updates=[]
                    for rid,raw in chunk:
                        vals=json.loads(raw); vals.extend(['']*max(0,width-len(vals)))
                        if operation=='insert': vals[index:index]=['']*count
                        else: del vals[index:index+count]
                        updates.append((json.dumps(vals,ensure_ascii=False),rid))
                    db.conn.executemany('UPDATE rows SET data=? WHERE id=?',updates)
                cur.close()
                if operation=='insert': db.headers[index:index]=[(label or '').strip() or colname(index+i) for i in range(count)]
                else: del db.headers[index:index+count]
            cur=db.conn.execute("SELECT id,data FROM rows WHERE data LIKE '%=%' ORDER BY id")
            while True:
                chunk=cur.fetchmany(1000)
                if not chunk: break
                changes=[]
                for rid,raw in chunk:
                    vals=json.loads(raw); new=[adjust_span(v,axis,index,operation,count) for v in vals]
                    if new!=vals: changes.append((json.dumps(new,ensure_ascii=False),rid))
                db.conn.executemany('UPDATE rows SET data=? WHERE id=?',changes)
            cur.close()

        def delete_disjoint(self,axis):
            if not self.multi_ranges or self.filter_spec or self.hidden_cols: return
            total=self.db.row_count() if axis=='row' else len(self.db.headers)
            full=all(q[1]==0 and q[3]==len(self.db.headers)-1 for q in self.multi_ranges) if axis=='row' else all(q[0]==0 and q[2]==self.db.row_count()-1 for q in self.multi_ranges)
            if not full: return
            spans=sorted((q[0],q[2]) if axis=='row' else (q[1],q[3]) for q in self.multi_ranges)
            count=sum(hi-lo+1 for lo,hi in spans)
            if axis=='col' and count>=total:
                messagebox.showinfo(name,'Keep at least one column.',parent=self); return
            if not messagebox.askyesno(name,f'Delete {count:,} selected {"rows" if axis=="row" else "columns"}? One undoable operation.',parent=self): return
            def apply():
                self.set_busy(True,'Deleting selected spans…')
                try:
                    for lo,hi in reversed(spans): self.mutate_structure(axis,lo,hi-lo+1,'delete')
                    return True
                finally: self.set_busy(False)
            if not self.history_edit('Delete disjoint spans',apply): return
            if axis=='col':
                for lo,hi in reversed(spans): del self.col_widths[lo:hi+1]
            self.multi_ranges=[]; self.active_row=min(self.active_row or 0,self.db.row_count()-1) if self.db.row_count() else None
            self.active_col=min(self.active_col,len(self.db.headers)-1); self.sel_anchor=self.sel_end=(self.active_row,self.active_col) if self.active_row is not None else None
            self.mark_modified(); self.refresh_page(); self.ensure_active_visible()
        # Tabs are independent CSV documents; no cross-sheet formula references.
        _state_keys=('db','modified','page_offset','active_row','active_col','sel_anchor','sel_end','filter_spec','col_widths','freeze_cols','hidden_cols','multi_ranges','undo_stack','redo_stack','find_state')
        def make_tab(self):
            frame=ttk.Frame(self.notebook,height=1); self.notebook.add(frame,text='Untitled'); return str(frame)
        def store_tab(self):
            self._tabs[self._tab]={k:getattr(self,k) for k in self._state_keys}; self._tabs[self._tab]['header']=self.has_header_var.get()
        def restore_tab(self,tab):
            self._tab=tab; state=self._tabs[tab]
            for k in self._state_keys: setattr(self,k,state[k])
            self.has_header_var.set(state['header']); self.page_rows=[]; self._view_total=0; self.grid.stop_drag(); self.grid._mode=None
            if self.grid._scroll_job is not None:
                self.grid.after_cancel(self.grid._scroll_job); self.grid._scroll_job=None; self.grid._pending_offset=None
            self.grid.canvas.xview_moveto(0); self.grid.canvas.yview_moveto(0)
            if self.db.conn: self.refresh_page()
            else: self.grid.render(); self.page_var.set('0 rows'); self.update_formula_bar(); self.update_status_selection()
            self._update_title()
        def can_switch(self): return self.cell_editor is None and not any(isinstance(w,tk.Toplevel) and w.winfo_exists() for w in self.winfo_children())
        def switch_sheet(self,event=None):
            tab=self.notebook.select()
            if self._switching or not tab or tab==self._tab: return
            if not self.can_switch(): self.notebook.select(self._tab); return
            if tab not in self._tabs: return
            self.store_tab(); self.restore_tab(tab)
        def new_sheet(self):
            if not self.can_switch(): return
            self.store_tab(); tab=self.make_tab(); self._tabs[tab]={
                'db':DB(),'modified':False,'page_offset':0,'active_row':None,'active_col':0,'sel_anchor':None,'sel_end':None,'filter_spec':None,'col_widths':[],'freeze_cols':0,'hidden_cols':{},'multi_ranges':[],'undo_stack':[],'redo_stack':[],'find_state':{'term':'','replacement':'','case':False,'whole':False},'header':True}
            self._tabs[tab]['db'].import_matrix_rows([['']],['A']); self._tabs[tab].update(active_row=0,sel_anchor=(0,0),sel_end=(0,0))
            self.notebook.select(tab); self.restore_tab(tab)
        def close_sheet(self):
            if not self.can_switch() or not self._confirm_discard(): return
            self.store_tab()
            if len(self.notebook.tabs())==1:
                self.new_sheet()
                old=next(t for t in self.notebook.tabs() if t!=self._tab)
            else:
                old=self._tab; tab=next(t for t in self.notebook.tabs() if t!=old); self.notebook.select(tab); self.restore_tab(tab)
            state=self._tabs.pop(old,None)
            if state: state['db'].close()
            self.notebook.forget(old); self.nametowidget(old).destroy()
        def _update_title(self):
            super()._update_title()
            if self._tab and hasattr(self,'notebook'):
                self.notebook.tab(self._tab,text=(Path(self.db.source_path).name if self.db.source_path else 'Untitled')+(' *' if self.modified else ''))
        def load_path(self,path):
            self.hidden_cols={}; self.multi_ranges=[]; return super().load_path(path)
        def open_matlab(self):
            old=self.db; saved=self.hidden_cols; self.hidden_cols={}; self.multi_ranges=[]
            try: return super().open_matlab()
            finally:
                if self.db is old: self.hidden_cols=saved
        def on_close(self):
            if not self.can_switch(): return
            start=self._tab; self.store_tab()
            for tab in list(self.notebook.tabs()):
                if tab!=self._tab: self.notebook.select(tab); self.restore_tab(tab)
                if not self._confirm_discard(): self.store_tab(); self.notebook.select(start); self.restore_tab(start); return
                self.store_tab()
            for state in self._tabs.values(): state['db'].close()
            self.destroy()
    return App,Grid
