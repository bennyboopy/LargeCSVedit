"""Read-only numerical chart snapshots and bounded, viewport-dependent display reduction."""
import csv
import json
import math
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

MAX_ROWS = 2_000_000
MAX_CELLS = 8_000_000
MAX_GRID = 250_000


def snapshot(path, columns, first, last, cancel=None):
    """Read all requested channels in a single consistent SQLite statement.

    Blank cells are NaN; other non-numeric/non-finite cells fail explicitly.
    None denotes a 1-based base-row X coordinate. No spreadsheet evaluation.
    """
    import numpy as np
    n = last - first + 1
    if first < 1 or not 2 <= n <= MAX_ROWS or not columns or n * len(columns) > MAX_CELLS:
        raise ValueError('Select 2–2,000,000 rows and at most 8 million numeric cells per chart.')
    if any(c is not None and (not isinstance(c, int) or c < 0) for c in columns):
        raise ValueError('Invalid channel index')
    out = np.empty((len(columns), n), dtype=float)
    uri = Path(path).resolve().as_uri() + '?mode=ro'
    seen = 0
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        for i, (raw,) in enumerate(conn.execute('SELECT data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?', (n, first-1))):
            if cancel is not None and cancel.is_set():
                raise InterruptedError('Cancelled')
            vals = json.loads(raw)
            for j,c in enumerate(columns):
                if c is None:
                    out[j,i] = first+i
                    continue
                v = vals[c] if c < len(vals) else ''
                try:
                    if v is None or str(v).strip() == '':
                        out[j,i] = np.nan
                    else:
                        value = float(v)
                        if not math.isfinite(value): raise ValueError()
                        out[j,i] = value
                except (TypeError, ValueError, OverflowError):
                    raise ValueError(f'Non-numeric or non-finite value at base row {first+i:,}, column {c+1}; use raw numeric channels.') from None
            seen += 1
    if seen != n: raise ValueError('Incomplete row range')
    out.flags.writeable = False
    return out


def validate_xy(x, ys, line=True):
    import numpy as np
    if len(x) < 2 or not np.isfinite(x).all(): raise ValueError('X channel must contain finite numeric values without blanks.')
    if line and np.any(x[1:] < x[:-1]): raise ValueError('Line chart X must be nondecreasing. Use XY scatter for unordered X.')
    if any(not np.isfinite(y).any() for y in ys): raise ValueError('Each Y channel must contain at least one finite value.')


def line_display(x, y, limits=None, buckets=1400):
    """Reduce each contiguous sample bucket to first/last/min/max in original order.

    Include adjacent boundary samples; insert a NaN separator whenever omitted
    data contains a gap, so no rendered line bridges missing source data.
    """
    import numpy as np
    if buckets < 1: raise ValueError('Invalid display budget')
    a,b = 0,len(x)
    if limits is not None:
        lo,hi = sorted(limits)
        a = max(0,int(np.searchsorted(x,lo,'left'))-1)
        b = min(len(x),int(np.searchsorted(x,hi,'right'))+1)
    if b <= a: return np.array([]),np.array([])
    if b-a <= buckets*4: return x[a:b], y[a:b]
    step = math.ceil((b-a)/buckets)
    ix = []
    for i in range(a,b,step):
        j=min(b,i+step); v=y[i:j]; good=np.flatnonzero(np.isfinite(v))
        keep={i,j-1}
        if good.size:
            w=v[good];keep.update((i+int(good[np.argmin(w)]),i+int(good[np.argmax(w)])))
        ix.extend(sorted(keep))
    ix=np.asarray(ix,dtype=int)
    # At most one separator per pair of retained points; may omit small finite
    # islands but never interpolate across a blank interval.
    prefix=np.r_[0,np.cumsum(~np.isfinite(y[a:b]),dtype=np.int64)]
    gaps=prefix[ix[1:]-a]-prefix[ix[:-1]-a+1]
    dx=[];dy=[]
    for k,i in enumerate(ix):
        if k and gaps[k-1]>0: dx.append(float(x[i]));dy.append(float('nan'))
        dx.append(float(x[i]));dy.append(float(y[i]))
    return np.asarray(dx),np.asarray(dy)


def scatter_display(x,y,limits=None,budget=30000):
    """Deterministic visible point subsample; not an extrema guarantee."""
    import numpy as np
    if budget < 1: raise ValueError('Invalid scatter budget')
    mask=np.isfinite(y)&np.isfinite(x)
    if limits is not None:
        lo,hi=sorted(limits);mask &= (x>=lo)&(x<=hi)
    idx=np.flatnonzero(mask)
    if len(idx)>budget: idx=idx[np.linspace(0,len(idx)-1,budget,dtype=int)]
    return x[idx],y[idx]


class CursorIndex:
    """Nearest original X, ties choose smaller X; duplicate X chooses first base row."""
    def __init__(self,x):
        import numpy as np
        self.order=None if np.all(x[1:]>=x[:-1]) else np.argsort(x,kind='stable')
        self.x=x if self.order is None else x[self.order]
    def nearest(self,value):
        import numpy as np
        if not math.isfinite(value) or value<self.x[0] or value>self.x[-1]:return None
        i=int(np.searchsorted(self.x,value,'left'))
        if i==len(self.x) or (i>0 and value-self.x[i-1]<=self.x[i]-value):i-=1
        i=int(np.searchsorted(self.x,self.x[i],'left'))
        return i if self.order is None else int(self.order[i])


def rectangular_grid(x,y,z):
    """Pivot exact coordinate pairs. Duplicate pairs rejected; holes remain NaN."""
    import numpy as np
    if not (len(x)==len(y)==len(z)) or not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError('Grid X and Y coordinates must be finite.')
    ux,ix=np.unique(x,return_inverse=True); uy,iy=np.unique(y,return_inverse=True)
    if min(len(ux),len(uy))<2 or len(ux)*len(uy)>MAX_GRID:
        raise ValueError('Surface/contour needs at least 2 distinct X and Y coordinates and at most 250,000 grid cells.')
    flat=iy*len(ux)+ix
    if len(np.unique(flat))!=len(flat):raise ValueError('Duplicate X/Y coordinate pairs; aggregate explicitly first.')
    grid=np.full((len(uy),len(ux)),np.nan);grid[iy,ix]=z
    # Require at least one complete quadrilateral to avoid a blank surface.
    valid=np.isfinite(grid)
    if not (valid[:-1,:-1]&valid[1:,:-1]&valid[:-1,1:]&valid[1:,1:]).any():
        raise ValueError('Grid needs at least one complete finite 2×2 cell; no automatic triangulation or interpolation.')
    return ux,uy,grid


def export_samples(path,labels,data,first,cancel=None):
    """Atomic export of full-resolution selected channels, including blank values."""
    dest=Path(path);fd,tmp=tempfile.mkstemp(prefix='.chart-',suffix='.tmp',dir=dest.parent);os.close(fd)
    try:
        with open(tmp,'w',newline='',encoding='utf-8') as f:
            writer=csv.writer(f);writer.writerow(['Base row',*labels])
            for i,row in enumerate(data.T):
                if cancel is not None and cancel.is_set():raise InterruptedError('Cancelled')
                writer.writerow([first+i,*[float(v) if math.isfinite(v) else '' for v in row]])
        os.replace(tmp,dest)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
