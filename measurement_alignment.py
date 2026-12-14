"""Streaming synchronization of independent, explicitly assigned seconds clocks.
The source streams are never mutated. No extrapolation outside source coverage.
"""
from decimal import Decimal, InvalidOperation
from itertools import zip_longest
import csv
from pathlib import Path


def decimal_value(value, label='value'):
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f'Invalid {label}: {value!r}') from None
    if not out.is_finite():
        raise ValueError(f'Nonfinite {label}: {value!r}')
    return out


def checked_stream(rows, width, offset=0):
    """Yield (Decimal seconds, tuple of raw cells). Reject bad clocks."""
    offset = decimal_value(offset, 'clock offset')
    previous = None
    for i, (t, values) in enumerate(rows, 1):
        stamp = decimal_value(t, f'timestamp at sample {i}') + offset
        if previous is not None and stamp <= previous:
            raise ValueError(f'Sample {i}: timestamps must strictly increase; duplicates and resets are not supported.')
        values = tuple(values)
        if len(values) != width:
            raise ValueError(f'Sample {i}: expected {width} data cells, got {len(values)}.')
        previous = stamp
        yield stamp, values


class Cursor:
    def __init__(self, stream, width):
        self.stream, self.width = iter(stream), width
        self.left = None
        self.right = next(self.stream, None)

    def advance(self, stamp):
        while self.right is not None and self.right[0] <= stamp:
            self.left = self.right
            self.right = next(self.stream, None)

    def value(self, stamp, method, tolerance):
        self.advance(stamp)
        blank = ('',) * self.width
        if self.left is not None and self.left[0] == stamp:
            return self.left[1]
        # No extrapolation, even for hold or nearest.
        if self.left is None or self.right is None or method == 'exact':
            return blank
        t0, a = self.left
        t1, b = self.right
        dl, dr = stamp-t0, t1-stamp
        if method == 'nearest':
            distance, values = (dl, a) if dl <= dr else (dr, b)
            return values if distance <= tolerance else blank
        if method == 'hold':
            return a if dl <= tolerance else blank
        if max(dl, dr) > tolerance:
            return blank
        out = []
        weight = dl / (t1-t0)
        for x, y in zip(a,b):
            if x is None or y is None or x == '' or y == '':
                out.append('')
            else:
                x, y = decimal_value(x, 'linear interpolation input'), decimal_value(y, 'linear interpolation input')
                out.append(str(x + (y-x)*weight))
        return tuple(out)


def aligned_rows(groups, method='exact', grid='union', reference=0,
                 start=None, stop=None, step=None, tolerance=None, max_grid_rows=10_000_000):
    """groups = iterable of (pairs of timestamp,data tuple, width, offset).
    Union grid emits every distinct source time; reference grid follows one
    source; fixed grid includes start and all start+n*step <= stop.
    Tolerance in seconds: nearest distance, hold age, or each linear bracket
    distance. All streams are validated, including unused tails.
    """
    if method not in ('exact','nearest','linear','hold') or grid not in ('union','reference','fixed'):
        raise ValueError('Unknown alignment method or target grid.')
    if method != 'exact':
        tolerance = decimal_value(tolerance, 'tolerance')
        if tolerance < 0:
            raise ValueError('Tolerance must be nonnegative.')
    groups = list(groups)
    if not groups or any(w < 1 for _,w,_ in groups):
        raise ValueError('Select at least one nonempty channel group.')
    if grid == 'reference' and not 0 <= reference < len(groups):
        raise ValueError('Invalid reference group.')
    if grid == 'fixed':
        start,stop,step = [decimal_value(v, label) for v,label in ((start,'start'),(stop,'stop'),(step,'step'))]
        if step <= 0 or stop < start:
            raise ValueError('Fixed grid requires positive step and stop >= start.')
        if (stop-start)//step + 1 > max_grid_rows:
            raise ValueError(f'Fixed grid exceeds {max_grid_rows:,} rows.')
    cursors = []
    try:
        for rows,width,offset in groups:
            cursors.append(Cursor(checked_stream(rows,width,offset),width))
        if any(c.right is None for c in cursors):
            raise ValueError('A source has no samples.')
        n = 0
        stamp = start if grid == 'fixed' else None
        while True:
            if grid == 'union':
                pending = [c.right[0] for c in cursors if c.right is not None]
                if not pending: break
                stamp = min(pending)
            elif grid == 'reference':
                if cursors[reference].right is None: break
                stamp = cursors[reference].right[0]
            elif stamp > stop:
                break
            n += 1
            if n > max_grid_rows:
                raise ValueError(f'Alignment exceeds {max_grid_rows:,} output rows.')
            yield [str(stamp)] + [v for c in cursors for v in c.value(stamp,method,tolerance)]
            if grid == 'fixed': stamp = start + n*step
        for c in cursors:
            for _ in c.stream: pass
    finally:
        for c in cursors:
            c.stream.close()
        for rows,_,_ in groups:
            if hasattr(rows,'close'): rows.close()


def csv_header(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        headers = next(csv.reader(f), None)
    if not headers:
        raise ValueError(f'{Path(path).name}: missing header.')
    return headers


def csv_data(path, expected):
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        if next(reader,None) != expected:
            raise ValueError(f'{Path(path).name}: header changed.')
        for n,row in enumerate(reader,2):
            if len(row) != len(expected):
                raise ValueError(f'{Path(path).name}: row {n} has {len(row)} cells; expected {len(expected)}.')
            if any(v.startswith('=') for v in row):
                raise ValueError(f'{Path(path).name}: row {n} contains a formula; export measured values before alignment or concatenation.')
            yield row


def csv_groups(paths, clocks, offsets):
    if not paths or not len(paths)==len(clocks)==len(offsets):
        raise ValueError('Assign one clock and offset to every file.')
    headers=['Timestamp_s']; groups=[]
    for i,(path,clock,offset) in enumerate(zip(paths,clocks,offsets),1):
        names=csv_header(path)
        if not 0<=clock<len(names) or len(names)<2:
            raise ValueError('Each file needs a timestamp and at least one data column.')
        def rows(p=path,h=names,c=clock):
            for row in csv_data(p,h): yield row[c],row[:c]+row[c+1:]
        headers.extend(f'{i}:{Path(path).name}:{j+1}:{name}' for j,name in enumerate(names) if j!=clock)
        groups.append((rows(),len(names)-1,offset))
    return headers,groups


def concatenate_csv(paths):
    if not paths: raise ValueError('Select at least one CSV.')
    headers=csv_header(paths[0])
    for path in paths[1:]:
        if csv_header(path)!=headers: raise ValueError('Concatenation requires identical headers in identical order.')
    def rows():
        for i,path in enumerate(paths,1):
            for n,row in enumerate(csv_data(path,headers),1): yield [i,Path(path).name,n]+row
    return ['Source_file_index','Source_file','Source_sample']+headers,rows()


def time_diagnostics(stream, nominal, gap_factor=1.5):
    nominal=decimal_value(nominal,'nominal interval'); factor=decimal_value(gap_factor,'gap factor')
    if nominal<=0 or factor<=1: raise ValueError('Nominal interval > 0 and gap factor > 1 required.')
    previous=None; first=None; count=gaps=0; min_dt=max_dt=None
    for stamp,_ in checked_stream(stream,0):
        if first is None: first=stamp
        if previous is not None:
            dt=stamp-previous; min_dt=dt if min_dt is None else min(dt,min_dt); max_dt=dt if max_dt is None else max(dt,max_dt)
            gaps+=int(dt>nominal*factor)
        previous=stamp; count+=1
    return dict(samples=count,start=first,end=previous,min_interval=min_dt,max_interval=max_dt,gap_count=gaps)
