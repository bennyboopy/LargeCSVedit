"""Searchable MATLAB variable list with stable selection across filters."""
import tkinter as tk
from tkinter import ttk


class MatlabVariablePicker(ttk.Frame):
    def __init__(self, master, variables, is_hdf5=False):
        super().__init__(master)
        self.variables = variables
        self._names = [str(v['name']).casefold() for v in variables]
        self._selected = set()
        self._visible = set()
        self.query = tk.StringVar(self)
        self.summary = tk.StringVar(self)
        bar = ttk.Frame(self)
        bar.pack(fill='x', pady=(0, 5))
        ttk.Label(bar, text='Search variables:').pack(side='left')
        self.entry = ttk.Entry(bar, textvariable=self.query)
        self.entry.pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(bar, text='Clear search', command=lambda: self.query.set('')).pack(side='left')
        body = ttk.Frame(self)
        body.pack(fill='both', expand=True)
        self.tree = tree = ttk.Treeview(body, columns=('name', 'size', 'type'),
                                       show='headings', selectmode='extended')
        for c, title, width in (('name', 'Variable / Dataset', 300),
                                 ('size', 'Dimensions', 180), ('type', 'Type', 130)):
            tree.heading(c, text=title)
            tree.column(c, width=width)
        scroll = ttk.Scrollbar(body, orient='vertical', command=tree.yview)
        scroll.pack(side='right', fill='y')
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side='left', fill='both', expand=True)
        for i, v in enumerate(variables):
            dims = ' × '.join(str(x) for x in v.get('dims', []))
            typ = v.get('kind') or v.get('dtype', 'numeric')
            if is_hdf5 and not v.get('simple', False):
                typ = f'{typ} (flatten)'
            tree.insert('', 'end', iid=str(i), values=(v['name'], dims, typ))
        self._visible = set(tree.get_children())
        ttk.Label(self, textvariable=self.summary).pack(anchor='w', pady=(4, 0))
        tree.bind('<<TreeviewSelect>>', self._selection_changed)
        tree.bind('<Control-a>', self.select_all)
        self.entry.bind('<Escape>', lambda e: (self.query.set(''), 'break')[1])
        self.query.trace_add('write', self._filter)
        self._update_summary()
        self.entry.focus_set()

    def _sync_selection(self):
        # Only visible rows may have been changed by a user gesture.
        self._selected.difference_update(self._visible)
        self._selected.update(set(self.tree.selection()) & self._visible)

    def _update_summary(self):
        hidden = len(self._selected - self._visible)
        self.summary.set(f'{len(self._visible):,} of {len(self.variables):,} variables shown | '
                         f'{len(self._selected):,} selected ({hidden:,} hidden by search)')

    def _selection_changed(self, event=None):
        self._sync_selection()
        self._update_summary()

    def _filter(self, *_):
        self._sync_selection()
        terms = self.query.get().casefold().split()
        ids = [str(i) for i, name in enumerate(self._names) if all(t in name for t in terms)]
        self.tree.set_children('', *ids)
        self._visible = set(ids)
        self.tree.selection_set([i for i in ids if i in self._selected])
        if ids:
            self.tree.yview_moveto(0)
        self._update_summary()

    def select_all(self, event=None):
        """Select visible matches, retaining earlier selections."""
        self.tree.selection_set(self.tree.get_children())
        self._selection_changed()
        return 'break'

    def clear_selection(self):
        """Clear all selections, including hidden matches."""
        self._selected.clear()
        self.tree.selection_remove(self.tree.selection())
        self._update_summary()

    def selected_indices(self):
        self._sync_selection()
        return sorted(map(int, self._selected))
