"""Independent Matplotlib chart windows; link groups share numeric X, not data."""
import queue
import threading
import tkinter as tk
import weakref
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from chart_tools import snapshot, validate_xy, line_display, scatter_display, CursorIndex, rectangular_grid, export_samples


class LinkHub:
    def __init__(self): self.windows=weakref.WeakSet()
    def broadcast(self,sender,kind,value):
        group=sender.group.get().strip()
        if not group:return
        for peer in list(self.windows):
            if peer is not sender and peer.alive and peer.group.get().strip()==group:
                peer.receive(kind,value)


class ChartWindow:
    def __init__(self, app, data, labels, first, mode, nleft, title, xlabel, leftlabel, rightlabel, group='', grid=None):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        import numpy as np
        self.app=app;self.data=data;self.labels=labels;self.first=first;self.mode=mode;self.alive=True
        self.window=w=tk.Toplevel(app);w.title(title or 'Engineering chart');w.geometry('1050x760');w.minsize(720,470)
        self.group=tk.StringVar(w,value=group);self.cursor_x=None;self._sync=False;self._redraw_job=None;self._cursor_job=None;self._pending_x=None;self.markers=[]
        self.fig=Figure(figsize=(9,6),layout='constrained');self.fig.suptitle(title or 'Engineering chart')
        self.ax=self.fig.add_subplot(111,projection='3d' if mode=='3D surface' else None)
        self.right=None;self.artists=[];self.cursor=None;self.index=None;self._cid=None
        self.status=tk.StringVar(w,value=f'Snapshot: {data.shape[1]:,} base rows. Original sheet unchanged.')
        tools=ttk.Frame(w,padding=5);tools.pack(fill='x')
        if grid is None:
            self.index=CursorIndex(data[0]);self.right=self.ax.twinx() if nleft<len(labels)-1 else None
            self.ax.set_xlabel(xlabel or labels[0]);self.ax.set_ylabel(leftlabel or ' / '.join(labels[1:nleft+1]))
            if self.right:self.right.set_ylabel(rightlabel or ' / '.join(labels[nleft+1:]))
            for i,y in enumerate(data[1:]):
                ax=self.ax if i<nleft else self.right
                color=f'C{i%10}'
                if mode=='Line':
                    x,yshow=line_display(data[0],y);artist,=ax.plot(x,yshow,color=color,label=labels[i+1],linewidth=.9)
                else:
                    x,yshow=scatter_display(data[0],y);artist=ax.scatter(x,yshow,s=5,color=color,label=labels[i+1])
                self.artists.append(artist)
            # Full-data bounds, not reduced scatter bounds. Add 3% margin.
            def padded(lo,hi):
                pad=(hi-lo)*.03 or max(1,abs(lo)*.03);return lo-pad,hi+pad
            self.ax.set_xlim(*padded(float(np.min(data[0])),float(np.max(data[0]))))
            for axis,ys in ((self.ax,data[1:nleft+1]),(self.right,data[nleft+1:])):
                if axis is not None:axis.set_ylim(*padded(float(np.nanmin(ys)),float(np.nanmax(ys))))
            self.ax.grid(True,alpha=.25);self.ax.legend(self.artists,labels[1:],loc='upper left',fontsize=8)
            self.cursor=self.ax.axvline(0,color='0.3',lw=.8,ls='--',visible=False)
            ttk.Label(tools,text='Link group (same X units/origin):').pack(side='left');ttk.Entry(tools,textvariable=self.group,width=14).pack(side='left',padx=4)
            ttk.Button(tools,text='Add event at cursor',command=self.add_event).pack(side='left',padx=3)
            ttk.Button(tools,text='Clear events',command=self.clear_events).pack(side='left',padx=3)
        else:
            x,y,z=grid;X,Y=np.meshgrid(x,y);Z=np.ma.masked_invalid(z)
            self.ax.set_xlabel(xlabel or labels[0]);self.ax.set_ylabel(leftlabel or labels[1])
            if mode=='3D surface':
                surface=self.ax.plot_surface(X,Y,Z,cmap='viridis',rstride=1,cstride=1,linewidth=0,antialiased=True);self.ax.set_zlabel(rightlabel or labels[2])
            else:surface=self.ax.contourf(X,Y,Z,levels=20,cmap='viridis',corner_mask=False)
            self.fig.colorbar(surface,ax=self.ax,label=rightlabel or labels[2],shrink=.75)
        ttk.Button(tools,text='Export figure',command=self.export_figure).pack(side='right',padx=4)
        ttk.Button(tools,text='Export samples',command=self.export_csv).pack(side='right',padx=4)
        ttk.Label(w,textvariable=self.status,wraplength=1000,padding=5).pack(side='bottom',fill='x')
        self.canvas=FigureCanvasTkAgg(self.fig,master=w);self.toolbar=NavigationToolbar2Tk(self.canvas,w,pack_toolbar=False);self.toolbar.update();self.toolbar.pack(side='bottom',fill='x')
        self.canvas.get_tk_widget().pack(fill='both',expand=True);self.canvas.draw()
        if self.index is not None:
            self._cid=self.ax.callbacks.connect('xlim_changed',self.limits_changed)
            self.canvas.mpl_connect('motion_notify_event',self.motion)
            app.chart_hub.windows.add(self)
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.bind('<Destroy>',self.destroyed,add='+')

    def destroyed(self,event):
        if event.widget is self.window:self.dispose()
    def dispose(self):
        if not self.alive:return
        self.alive=False;self.app.chart_hub.windows.discard(self)
        if getattr(self.app,'last_chart',None) is self:self.app.last_chart=None
        for job in (self._redraw_job,self._cursor_job):
            if job is not None:
                try:self.window.after_cancel(job)
                except tk.TclError:pass
        if self._cid is not None:self.ax.callbacks.disconnect(self._cid)
        # TkAgg may have an idle draw scheduled on its canvas.
        idle=getattr(self.canvas,'_idle_draw_id',None)
        if idle is not None:
            try:self.canvas.get_tk_widget().after_cancel(idle)
            except tk.TclError:pass
            self.canvas._idle_draw_id=None
    def close(self):
        self.dispose();self.window.destroy()
    def limits_changed(self,ax):
        if not self.alive:return
        if self._redraw_job is None:self._redraw_job=self.window.after(80,self.redraw)
        if not self._sync:self.app.chart_hub.broadcast(self,'limits',tuple(ax.get_xlim()))
    def redraw(self):
        import numpy as np
        self._redraw_job=None
        if not self.alive:return
        lim=self.ax.get_xlim()
        for artist,y in zip(self.artists,self.data[1:]):
            if self.mode=='Line':artist.set_data(*line_display(self.data[0],y,lim))
            else:
                x,z=scatter_display(self.data[0],y,lim);artist.set_offsets(np.column_stack((x,z)))
        self.canvas.draw_idle()
    def motion(self,event):
        if event.inaxes not in (self.ax,self.right) or event.xdata is None:return
        self._pending_x=float(event.xdata)
        if self._cursor_job is None:self._cursor_job=self.window.after(50,self.flush_cursor)
    def flush_cursor(self):
        self._cursor_job=None
        if self.alive and self._pending_x is not None:
            value=self._pending_x;self._pending_x=None;self.set_cursor(value);self.app.chart_hub.broadcast(self,'cursor',value)
    def set_cursor(self,value):
        self.cursor_x=value;i=self.index.nearest(value)
        if i is None:
            self.cursor.set_visible(False);self.status.set('Cursor outside snapshot range.')
        else:
            self.cursor.set_xdata([value,value]);self.cursor.set_visible(True)
            values=' | '.join(f'{label}: {v:.7g}' for label,v in zip(self.labels,self.data[:,i]))
            self.status.set(f'Nearest original base row {self.first+i:,} | {values}')
        self.canvas.draw_idle()
    def receive(self,kind,value):
        if not self.alive or self.index is None:return
        self._sync=True
        try:
            if kind=='limits':self.ax.set_xlim(*value)
            else:self.set_cursor(value)
        finally:self._sync=False
    def add_event(self):
        if self.cursor_x is None or self.index.nearest(self.cursor_x) is None:return
        label=simpledialog.askstring('Event marker','Label:',parent=self.window)
        if label is not None:self.mark_event(self.cursor_x,label)
    def mark_event(self,x,label):
        line=self.ax.axvline(x,color='C3',lw=1.0,ls=':');text=self.ax.annotate(label,(x,.98),xycoords=self.ax.get_xaxis_transform(),rotation=90,va='top',ha='right',fontsize=8)
        self.markers.append((line,text));self.canvas.draw_idle()
    def clear_events(self):
        for line,text in self.markers:line.remove();text.remove()
        self.markers.clear();self.canvas.draw_idle()
    def export_figure(self):
        path=filedialog.asksaveasfilename(parent=self.window,defaultextension='.png',filetypes=[('PNG 300 dpi','*.png'),('SVG vector','*.svg'),('PDF vector','*.pdf')])
        if not path:return
        try:
            if self.index is not None:
                if self._redraw_job is not None:self.window.after_cancel(self._redraw_job)
                self.redraw()
            self.fig.savefig(path,dpi=300)
        except Exception as exc:messagebox.showerror('Chart export',str(exc),parent=self.window)
    def export_csv(self):
        path=filedialog.asksaveasfilename(parent=self.window,defaultextension='.csv',filetypes=[('CSV','*.csv')])
        if not path:return
        try:export_samples(path,self.labels,self.data,self.first)
        except Exception as exc:messagebox.showerror('Chart export',str(exc),parent=self.window)


def open_chart(app):
    if not app.db.conn or app.db.row_count()<2 or not app.db.headers:
        messagebox.showinfo('Engineering chart','Load at least two rows first.',parent=app);return
    try:
        import numpy
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    except ImportError:
        messagebox.showerror('Engineering chart','Install NumPy and Matplotlib or use the portable package.',parent=app);return
    w=tk.Toplevel(app);w.title('Create engineering chart');w.geometry('820x590');w.transient(app);w.grab_set()
    panel=ttk.Frame(w,padding=10);panel.pack(fill='both',expand=True);panel.columnconfigure(1,weight=1);panel.columnconfigure(3,weight=1)
    names=[f'{i+1}: {name}' for i,name in enumerate(app.db.headers)]; options=['Base row']+names
    fields={}
    def field(r,c,label,key,default,choices=None):
        ttk.Label(panel,text=label).grid(row=r,column=c,sticky='w',pady=3);v=tk.StringVar(w,value=default);fields[key]=v
        e=ttk.Combobox(panel,textvariable=v,values=choices,state='readonly') if choices else ttk.Entry(panel,textvariable=v)
        e.grid(row=r,column=c+1,sticky='ew',padx=4,pady=3);return e
    field(0,0,'Chart type','mode','Line',['Line','XY scatter','3D surface','Contour'])
    field(0,2,'X channel','x','Base row',options)
    rect=app.normalized_selection();field(1,0,'First base row','first',str(rect[0]+1 if rect else 1));field(1,2,'Last base row','last',str(rect[2]+1 if rect and rect[2]>rect[0] else app.db.row_count()))
    field(2,0,'Title','title',app.notebook.tab(app._tab,'text').rstrip(' *'));field(2,2,'X label','xlabel','')
    field(3,0,'Left / grid Y label','leftlabel','');field(3,2,'Right / grid Z label','rightlabel','')
    field(4,0,'Link group','group','');ttk.Label(panel,text='Use identical X units and origin for linked charts.',wraplength=260).grid(row=4,column=2,columnspan=2,sticky='w')
    for c,label in [(0,'Left Y channels (or grid Y)'),(2,'Right Y channels (or grid Z)')]:ttk.Label(panel,text=label).grid(row=5,column=c,columnspan=2,sticky='w',pady=(8,2))
    boxes=[]
    for c in (0,2):
        frame=ttk.Frame(panel);frame.grid(row=6,column=c,columnspan=2,sticky='nsew',padx=4);frame.columnconfigure(0,weight=1);frame.rowconfigure(0,weight=1)
        lb=tk.Listbox(frame,selectmode='extended',exportselection=False,height=10);bar=ttk.Scrollbar(frame,orient='vertical',command=lb.yview);lb.configure(yscrollcommand=bar.set);lb.grid(row=0,column=0,sticky='nsew');bar.grid(row=0,column=1,sticky='ns');boxes.append(lb)
        for name in names:lb.insert('end',name)
    panel.rowconfigure(6,weight=1);boxes[0].selection_set(max(0,min(app.active_col,len(names)-1)))
    ttk.Label(panel,text='Ctrl/Shift select channels. Surface/contour: one Y and one Z; exact rectangular coordinates; 3D requires a complete grid, no interpolation.\nBlank Y cells are gaps. X must be finite. Raw base rows include hidden/filtered rows; formulas are not evaluated.',wraplength=790,justify='left').grid(row=7,columnspan=4,sticky='w',pady=6)
    status=tk.StringVar(w,value='Ready.');ttk.Label(panel,textvariable=status,wraplength=780).grid(row=8,columnspan=4,sticky='w')
    bar=ttk.Frame(panel);bar.grid(row=9,columnspan=4,sticky='e',pady=5)
    state={'running':False,'closing':False};cancel=threading.Event();messages=queue.Queue()
    def close():
        if state['running']:cancel.set();state['closing']=True;status.set('Cancelling…')
        else:w.destroy()
    def run():
        try:
            config={k:v.get() for k,v in fields.items()};left=list(boxes[0].curselection());right=list(boxes[1].curselection());mode=config['mode'];gridmode=mode in ('3D surface','Contour')
            if not left or len(left)+len(right)>8 or set(left)&set(right):raise ValueError('Choose 1–8 distinct Y channels, including at least one left Y.')
            if gridmode and (len(left)!=1 or len(right)!=1 or config['x']=='Base row'):raise ValueError('Surface/contour requires a numeric X channel, one grid Y and one grid Z.')
            x=options.index(config['x'])-1;first,last=int(config['first']),int(config['last']);cols=[None if x<0 else x]+left+right
            if last>app.db.row_count():raise ValueError('Last row exceeds source range.')
            labels=[config['x']]+[names[i] for i in left+right];path=app.db.db_path
        except Exception as exc:messagebox.showerror('Chart',str(exc),parent=w);return
        cancel.clear();state['running']=True;button.configure(state='disabled');status.set('Reading chart snapshot…')
        def worker():
            try:
                data=snapshot(path,cols,first,last,cancel);grid=None
                if gridmode:
                    grid=rectangular_grid(*data)
                    if mode=='3D surface':
                        import numpy as np
                        if not np.isfinite(grid[2]).all():raise ValueError('3D surface requires a complete grid; use Contour for missing cells.')
                else:validate_xy(data[0],data[1:],mode=='Line')
                if cancel.is_set():raise InterruptedError('Cancelled')
                messages.put((True,(data,labels,first,mode,len(left),config['title'],config['xlabel'],config['leftlabel'],config['rightlabel'],config['group'],grid)))
            except Exception as exc:messages.put((False,str(exc)))
        def poll():
            try:ok,result=messages.get_nowait()
            except queue.Empty:w.after(60,poll);return
            state['running']=False
            if state['closing']:w.destroy();return
            button.configure(state='normal')
            if not ok:status.set(result);return
            try:
                app.last_chart=ChartWindow(app,*result)
                w.destroy()
            except Exception as exc:status.set(f'Plot failed: {exc}')
        threading.Thread(target=worker,daemon=True).start();w.after(60,poll)
    button=ttk.Button(bar,text='Create chart',command=run);button.pack(side='left',padx=4);ttk.Button(bar,text='Cancel / Close',command=close).pack(side='left')
    w.protocol('WM_DELETE_WINDOW',close);return w


def install(Base):
    class ChartApp(Base):
        def __init__(self,*args,**kw):
            self.chart_hub=LinkHub();super().__init__(*args,**kw)
        def _build_ui(self):
            super()._build_ui();bar=self.nametowidget(self.cget('menu'))
            menu=next(self.nametowidget(bar.entrycget(i,'menu')) for i in range(bar.index('end')+1) if bar.type(i)=='cascade' and bar.entrycget(i,'label')=='Analysis')
            menu.add_command(label='Interactive engineering chart…',command=lambda:open_chart(self))
    return ChartApp
