"""Exact timestamp outer join. No interpolation or implicit synchronization."""
from decimal import Decimal, InvalidOperation
import heapq


def timestamp_join(groups):
    """groups: (time iterator of singleton rows, data iterator, width).
    Output: timestamp followed by each channel's data, blank when absent.
    All timebases must be finite, strictly increasing and in common units.
    """
    streams = [(iter(t), iter(d), w) for t,d,w in groups]
    previous = [None]*len(streams)
    heap = []
    def advance(i):
        t,d,w = streams[i]
        sentinel = object()
        a,b = next(t,sentinel),next(d,sentinel)
        if a is sentinel and b is sentinel: return
        if a is sentinel or b is sentinel: raise ValueError(f'Channel {i+1}: time/data lengths differ.')
        if len(a)!=1 or len(b)!=w: raise ValueError(f'Channel {i+1}: invalid dimensions.')
        try: stamp=Decimal(str(a[0]))
        except (InvalidOperation,ValueError): raise ValueError(f'Channel {i+1}: invalid timestamp {a[0]!r}')
        if not stamp.is_finite() or (previous[i] is not None and stamp<=previous[i]):
            raise ValueError(f'Channel {i+1}: timestamps must be finite and strictly increasing (no duplicates).')
        previous[i]=stamp
        heapq.heappush(heap,(stamp,i,b))
    try:
        for i in range(len(streams)): advance(i)
        while heap:
            stamp=heap[0][0]; parts=[['']*w for _,_,w in streams]
            while heap and heap[0][0]==stamp:
                _,i,b=heapq.heappop(heap); parts[i]=b; advance(i)
            yield [str(stamp)]+[v for part in parts for v in part]
    finally:
        for t,d,_ in streams:
            for it in (t,d):
                if hasattr(it,'close'): it.close()
