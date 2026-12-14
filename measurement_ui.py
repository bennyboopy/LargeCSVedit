"""Measurement imports stage a new sheet; failures leave the open workspace alone."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from measurement_io import open_channels, parquet_input, parquet_export, can_input, LONG_HEADERS, channel_inventory, channel_alignment_groups, extract_channel
from measurement_units import UNITS, convert
from measurement_alignment import csv_header, csv_groups, aligned_rows, concatenate_csv, time_diagnostics


def install(Base, DB):
    class MeasurementApp(Base):
        def _build_ui(self):
            super()._build_ui()
            bar=self.nametowidget(self.cget('menu'))
            menu=tk.Menu(bar,tearoff=False)
            bar.add_cascade(label='Acquisition',menu=menu)
            for label,fn in [('Import MDF / MF4 / TDMS channels…',self.import_channels),('Import Parquet…',self.import_parquet),('Export Parquet (text cells)…',self.export_parquet),('Import CAN ASC / BLF (optional DBC)…',self.import_can),('Align CSV measurements…',self.align_csv),('Align imported MDF / TDMS channels…',self.align_imported_channels),('Extract / stride-decimate channel…',self.extract_imported_channel),('Convert units to new sheet…',self.convert_units),('Concatenate CSV runs…',self.concatenate_runs),('Timestamp diagnostics…',self.diagnose_clock)]:
                menu.add_command(label=label,command=fn)

        def import_measurement_rows(self, label, headers, rows):
            if not self.can_switch(): return False
            staged=DB(); tab=None; old=self._tab
            try:
                self.set_busy(True,'Importing measurement…')
                def progress(n):
                    self.status_var.set(f'Importing {n:,} measurement rows…'); self.update_idletasks()
                count=staged.import_matrix_rows(rows,headers,progress=progress)
                state=self._state_for(staged,{})
                state['modified']=True
                self.store_tab(); self._switching=True
                tab=self.make_tab(); self._tabs[tab]=state; self.sheet_names[tab]=label
                self.notebook.select(tab); self.restore_tab(tab)
                self.status_var.set(f'Imported {count:,} rows into new worksheet: {label}')
                staged=None
                return True
            except Exception:
                if tab is not None:
                    self._tabs.pop(tab,None); self.sheet_names.pop(tab,None)
                    self.notebook.forget(tab); self.nametowidget(tab).destroy()
                    self.notebook.select(old); self.restore_tab(old)
                raise
            finally:
                self._switching=False
                if staged is not None: staged.close()
                if hasattr(rows,'close'): rows.close()
                self.set_busy(False)

        def pick_channels(self, inventory):
            w=tk.Toplevel(self); w.title('Select measurement channels'); w.geometry('780x540'); w.transient(self); w.grab_set()
            ttk.Label(w,text='One record per channel sample; clocks are preserved independently. No automatic alignment.',wraplength=730,padding=8).pack(fill='x')
            frame=ttk.Frame(w);frame.pack(fill='both',expand=True,padx=8)
            lb=tk.Listbox(frame,selectmode='extended',exportselection=False)
            scroll=ttk.Scrollbar(frame,command=lb.yview); lb.configure(yscrollcommand=scroll.set)
            scroll.pack(side='right',fill='y'); lb.pack(fill='both',expand=True)
            for name in inventory: lb.insert('end',name)
            result=[]
            def accept():
                selected=lb.curselection()
                if selected: result.extend(selected);w.destroy()
            buttons=ttk.Frame(w);buttons.pack(fill='x',pady=8)
            ttk.Button(buttons,text='Select all',command=lambda:lb.selection_set(0,'end')).pack(side='left',padx=5)
            ttk.Button(buttons,text='Import selected',command=accept).pack(side='right',padx=5)
            ttk.Button(buttons,text='Cancel',command=w.destroy).pack(side='right')
            self.wait_window(w)
            return result

        def import_channels(self):
            if not self.can_switch():return
            path=filedialog.askopenfilename(parent=self,filetypes=[('Measurement channels','*.mdf *.mf4 *.dat *.tdms')])
            if not path:return
            try:
                with open_channels(path) as (inventory,read):
                    if not inventory: raise ValueError('No channels found.')
                    picks=self.pick_channels(inventory)
                    if picks:self.import_measurement_rows(Path(path).name,LONG_HEADERS,read(picks))
            except Exception as exc:messagebox.showerror('Measurement import',str(exc),parent=self)

        def import_parquet(self):
            if not self.can_switch():return
            path=filedialog.askopenfilename(parent=self,filetypes=[('Parquet','*.parquet')])
            if not path:return
            try:
                with parquet_input(path) as (headers,rows):self.import_measurement_rows(Path(path).name,headers,rows)
            except Exception as exc:messagebox.showerror('Parquet import',str(exc),parent=self)

        def export_parquet(self):
            if not self.can_switch() or not self.db.conn:return
            path=filedialog.asksaveasfilename(parent=self,defaultextension='.parquet',filetypes=[('Parquet','*.parquet')])
            if not path:return
            try:
                self.set_busy(True,'Exporting all raw cells as Parquet strings…')
                parquet_export(path,self.db.headers,(json.loads(row[0]) for row in self.db.conn.execute('SELECT data FROM rows ORDER BY sort_key,id')))
                self.status_var.set('Parquet export saved (raw text cells, all rows).')
            except Exception as exc:messagebox.showerror('Parquet export',str(exc),parent=self)
            finally:self.set_busy(False)

        def import_can(self):
            if not self.can_switch():return
            path=filedialog.askopenfilename(parent=self,filetypes=[('Recorded CAN log','*.asc *.blf')])
            if not path:return
            dbc=None
            if messagebox.askyesno('CAN import','Apply one DBC to this log? Use only when it matches every selected bus/channel. Raw frames will remain in the result.',parent=self):
                dbc=filedialog.askopenfilename(parent=self,filetypes=[('DBC','*.dbc')])
                if not dbc:return
            try:
                with can_input(path,dbc) as (headers,rows):self.import_measurement_rows(Path(path).name,headers,rows)
            except Exception as exc:messagebox.showerror('CAN import',str(exc),parent=self)

        def selected_long_channels(self):
            keys=channel_inventory(self.db)
            labels=[f'{name} | group {g}, index {i} | {unit} | origin {origin or "unknown"} | {source}' for name,g,i,unit,origin,source in keys]
            picks=self.pick_channels(labels)
            return [keys[i] for i in picks]

        def align_imported_channels(self):
            if not self.can_switch() or not self.db.conn:return
            try:
                keys=self.selected_long_channels()
                if not keys:return
                offsets=[]
                for name,g,i,unit,origin,source in keys:
                    offset=simpledialog.askstring('Assign common clock',f'{name} ({source})\nRecorded origin: {origin or "unknown"}\nSeconds added to local Time_s to reach common origin:',initialvalue='0',parent=self)
                    if offset is None:return
                    offsets.append(offset)
                config=self.alignment_dialog([f'{k[0]} [g{k[1]} c{k[2]}]' for k in keys])
                if config is None:return
                headers,groups=channel_alignment_groups(self.db,keys,offsets)
                self.import_measurement_rows('Aligned channels — '+config['method'],headers,aligned_rows(groups,**config))
            except Exception as exc:messagebox.showerror('Channel alignment',str(exc),parent=self)

        def extract_imported_channel(self):
            if not self.can_switch() or not self.db.conn:return
            try:
                keys=self.selected_long_channels()
                if not keys:return
                if len(keys)!=1:raise ValueError('Select one channel for extraction.')
                stride=simpledialog.askinteger('Extract channel','Keep every Nth record (1 = all original samples):',initialvalue=1,minvalue=1,parent=self)
                if stride is None:return
                if stride>1 and not messagebox.askyesno('Stride decimation','No anti-alias filtering is applied. Peaks may be lost. Do not use decimated data for original rainflow damage. Continue?',parent=self):return
                self.import_measurement_rows(f'{keys[0][0]} — stride {stride}',LONG_HEADERS,extract_channel(self.db,keys[0],stride))
            except Exception as exc:messagebox.showerror('Channel extraction',str(exc),parent=self)

        def convert_units(self):
            if not self.can_switch() or not self.db.conn or not self.db.headers:return
            c=simpledialog.askinteger('Unit conversion','Numeric column number (all raw rows):',initialvalue=self.active_col+1,minvalue=1,maxvalue=len(self.db.headers),parent=self)
            if c is None:return
            w=tk.Toplevel(self);w.title('Unit conversion');w.transient(self);w.grab_set()
            kind=tk.StringVar(value='Torque');source=tk.StringVar();target=tk.StringVar();result={}
            ttk.Label(w,text='Choose the physical quantity and units explicitly. A derived two-column sheet preserves original sample numbers.',wraplength=420,padding=8).grid(row=0,columnspan=2)
            a=ttk.Combobox(w,textvariable=kind,values=list(UNITS),state='readonly');a.grid(row=1,column=1,padx=8,pady=4)
            b=ttk.Combobox(w,textvariable=source,state='readonly');b.grid(row=2,column=1,padx=8,pady=4)
            d=ttk.Combobox(w,textvariable=target,state='readonly');d.grid(row=3,column=1,padx=8,pady=4)
            for i,label in enumerate(['Quantity','Source unit','Target unit'],1):ttk.Label(w,text=label).grid(row=i,column=0,padx=8)
            def update(event=None):
                units=list(UNITS[kind.get()]);b.configure(values=units);d.configure(values=units);source.set(units[0]);target.set(units[1])
            a.bind('<<ComboboxSelected>>',update);update()
            def accept():result.update(kind=kind.get(),source=source.get(),target=target.get());w.destroy()
            ttk.Button(w,text='Convert',command=accept).grid(row=4,column=1,pady=8);ttk.Button(w,text='Cancel',command=w.destroy).grid(row=4,column=0)
            self.wait_window(w)
            if not result:return
            try:
                source_db=self.db
                def rows():
                    for i,(raw,) in enumerate(source_db.conn.execute('SELECT data FROM rows ORDER BY sort_key,id'),1):
                        values=json.loads(raw);v=values[c-1] if c<=len(values) else '';yield [i,convert(v,**result)]
                self.import_measurement_rows('Unit conversion', ['Source_row',f'{source_db.headers[c-1]} [{result["target"]}]'],rows())
            except Exception as exc:messagebox.showerror('Unit conversion',str(exc),parent=self)

        def align_csv(self):
            if not self.can_switch():return
            paths=filedialog.askopenfilenames(parent=self,title='Select CSV sources (header required)',filetypes=[('CSV','*.csv')])
            if not paths:return
            try:
                clocks=[]; offsets=[]
                for path in paths:
                    names=csv_header(path)
                    choices='\n'.join(f'{i+1}: {n}' for i,n in enumerate(names[:40]))
                    clock=simpledialog.askinteger('Clock column',f'{Path(path).name}\nChoose the seconds timestamp column by number:\n{choices}',minvalue=1,maxvalue=len(names),parent=self)
                    if clock is None:return
                    offset=simpledialog.askstring('Clock offset',f'{Path(path).name}\nSeconds added to every timestamp (common origin required):',initialvalue='0',parent=self)
                    if offset is None:return
                    clocks.append(clock-1); offsets.append(offset)
                config=self.alignment_dialog(paths)
                if config is None:return
                headers,groups=csv_groups(paths,clocks,offsets)
                self.import_measurement_rows('Aligned CSV — '+config['method'],headers,aligned_rows(groups,**config))
            except Exception as exc:messagebox.showerror('CSV alignment',str(exc),parent=self)

        def alignment_dialog(self,paths):
            w=tk.Toplevel(self);w.title('Timestamp synchronization');w.transient(self);w.grab_set()
            method=tk.StringVar(value='exact'); grid=tk.StringVar(value='union'); ref=tk.StringVar(value='1'); tol=tk.StringVar();start=tk.StringVar();stop=tk.StringVar();step=tk.StringVar()
            result={}
            ttk.Label(w,text='All clocks must use seconds and a common origin after offsets.\nNo extrapolation. Missing matches remain blank.\nLinear interpolation requires numeric data; nearest/hold preserve cell text.\nThese are derived samples; do not substitute them for raw rainflow data.',padding=8,justify='left').grid(row=0,columnspan=2,sticky='w')
            for row,label,var,values in [(1,'Method',method,('exact','nearest','linear','hold')),(2,'Target time grid',grid,('union','reference','fixed'))]:
                ttk.Label(w,text=label).grid(row=row,column=0,sticky='w',padx=8)
                ttk.Combobox(w,textvariable=var,values=values,state='readonly').grid(row=row,column=1,padx=8,pady=3,sticky='ew')
            for i,(label,var) in enumerate([('Reference file number',ref),('Tolerance (seconds)',tol),('Fixed grid start (s)',start),('Fixed grid stop (s)',stop),('Fixed grid step (s)',step)],3):
                ttk.Label(w,text=label).grid(row=i,column=0,sticky='w',padx=8);ttk.Entry(w,textvariable=var).grid(row=i,column=1,padx=8,pady=3,sticky='ew')
            ttk.Label(w,text='Reference files:\n'+'\n'.join(f'{i+1}: {Path(p).name}' for i,p in enumerate(paths)),wraplength=500,padding=8).grid(row=8,columnspan=2,sticky='w')
            def accept():
                try:
                    r=int(ref.get())-1 if grid.get()=='reference' else 0
                    if grid.get()=='reference' and not 0<=r<len(paths):raise ValueError('Invalid reference file.')
                    result.update(method=method.get(),grid=grid.get(),reference=r,tolerance=tol.get(),start=start.get(),stop=stop.get(),step=step.get());w.destroy()
                except Exception as exc:messagebox.showerror('Alignment',str(exc),parent=w)
            ttk.Button(w,text='Align into new sheet',command=accept).grid(row=9,column=1,pady=8)
            ttk.Button(w,text='Cancel',command=w.destroy).grid(row=9,column=0)
            self.wait_window(w);return result or None

        def concatenate_runs(self):
            if not self.can_switch():return
            paths=filedialog.askopenfilenames(parent=self,title='Select runs with identical headers',filetypes=[('CSV','*.csv')])
            if not paths:return
            if not messagebox.askyesno('Concatenate','Append in the file selection order? Timestamps will not be shifted. Source file and sample columns will be added.',parent=self):return
            try:
                headers,rows=concatenate_csv(paths);self.import_measurement_rows('Concatenated CSV runs',headers,rows)
            except Exception as exc:messagebox.showerror('Concatenate',str(exc),parent=self)

        def diagnose_clock(self):
            if not self.can_switch() or not self.db.conn or not self.db.headers:return
            c=simpledialog.askinteger('Timestamp diagnostics','Timestamp column number (seconds; scans all raw rows):',initialvalue=self.active_col+1,minvalue=1,maxvalue=len(self.db.headers),parent=self)
            if c is None:return
            nominal=simpledialog.askstring('Timestamp diagnostics','Expected sample interval in seconds:',parent=self)
            if nominal is None:return
            try:
                self.set_busy(True,'Checking timebase…')
                def rows():
                    for (raw,) in self.db.conn.execute('SELECT data FROM rows ORDER BY sort_key,id'):
                        values=json.loads(raw);yield (values[c-1] if c<=len(values) else ''),()
                stats=time_diagnostics(rows(),nominal)
                messagebox.showinfo('Timestamp diagnostics','Gap threshold = 1.5 × expected interval.\n'+'\n'.join(f'{k}: {v}' for k,v in stats.items()),parent=self)
            except Exception as exc:messagebox.showerror('Timestamp diagnostics',str(exc),parent=self)
            finally:self.set_busy(False)
    return MeasurementApp
