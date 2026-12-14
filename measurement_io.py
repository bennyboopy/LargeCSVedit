"""Optional offline measurement-file adapters. No CAN bus access or implicit alignment."""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import tempfile
import importlib


LONG_HEADERS = ['Channel','Group','Index','Sample','Time_s','Value','Unit','Clock_origin','Valid','Source_file']
CAN_HEADERS = ['Timestamp_s','Channel','ID_hex','Extended','FD','Remote','Error','RX','DLC','Payload_hex','DBC_message','Decoded_signals_JSON','Decode_status']


def require(module, package=None):
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise RuntimeError(f'{package or module} unavailable. Install requirements-acquisition.txt in the source environment, or use a portable build with acquisition support.') from exc


def text(value):
    if value is None: return ''
    if isinstance(value,(bytes,bytearray,memoryview)): return '0x'+bytes(value).hex()
    if hasattr(value,'item') and getattr(value,'ndim',0)==0:
        try: value=value.item()
        except (ValueError,TypeError): pass
    if hasattr(value,'tolist'): value=value.tolist()
    if isinstance(value,(list,tuple,dict)):
        return json.dumps(value,ensure_ascii=False,default=str)
    return str(value)


@contextmanager
def open_channels(path):
    """Yield inventory, row reader. One channel at a time, no resampling.
    MDF channel index disambiguates duplicate names. TDMS clocks remain local
    to each waveform; absolute start is recorded, never assumed common.
    """
    path=Path(path); suffix=path.suffix.lower()
    if suffix=='.tdms':
        tdms=require('nptdms','npTDMS')
        with tdms.TdmsFile.open(path) as f:
            channels=[(g.name,c.name,c) for g in f.groups() for c in g.channels()]
            inventory=[f'{g} / {name} ({len(c):,} samples; {c.properties.get("unit_string", "")})' for g,name,c in channels]
            def rows(selection):
                from decimal import Decimal
                for i in selection:
                    g,name,c=channels[i]; p=c.properties
                    dt=p.get('wf_increment'); offset=p.get('wf_start_offset',0)
                    if dt is not None:
                        dt,offset=Decimal(str(dt)),Decimal(str(offset))
                        if not dt.is_finite() or not offset.is_finite() or dt<=0: raise ValueError(f'{name}: invalid waveform clock.')
                    origin=text(p.get('wf_start_time'))
                    for start in range(0,len(c),32768):
                        for j,v in enumerate(c[start:start+32768],start):
                            yield [name,g,i,j+1,str(offset+j*dt) if dt is not None else '',text(v),text(p.get('unit_string')),origin,'',path.name]
            yield inventory, rows
    elif suffix in ('.mdf','.mf4','.dat'):
        mod=require('asammdf')
        with mod.MDF(path) as f:
            channels=[]
            # channels_db includes aliases; deduplicate actual group/index.
            seen=set()
            for name,occurrences in f.channels_db.items():
                for g,i in occurrences:
                    if (g,i) not in seen:
                        seen.add((g,i)); channels.append((name,g,i))
            inventory=[f'{name} [group {g}, channel {i}]' for name,g,i in channels]
            def rows(selection):
                for pick in selection:
                    name,g,i=channels[pick]
                    # Record ranges bound per-channel working memory. Samples
                    # use the MDF physical conversion; retain invalidity flags.
                    count=int(f.groups[g].channel_group.cycles_nr)
                    origin=text(f.start_time)
                    for start in range(0,count,32768):
                        sig=f.get(group=g,index=i,raw=False,record_offset=start,record_count=min(32768,count-start),ignore_invalidation_bits=True)
                        samples,times=sig.samples,sig.timestamps
                        if len(samples)!=len(times): raise ValueError(f'{name}: sample/time length mismatch')
                        invalid=getattr(sig,'invalidation_bits',None)
                        if len(samples)!=min(32768,count-start): raise ValueError(f'{name}: record count mismatch; unsupported MDF layout')
                        for j,(t,v) in enumerate(zip(times,samples)):
                            yield [name,g,i,start+j+1,text(t),text(v),text(sig.unit),origin,'' if invalid is None else int(not bool(invalid[j])),path.name]
            yield inventory,rows
    else: raise ValueError('Unsupported channel file extension.')


@contextmanager
def parquet_input(path):
    pq=require('pyarrow.parquet','pyarrow')
    with pq.ParquetFile(path) as f:
        headers=f.schema_arrow.names
        if not headers or len(set(headers))!=len(headers): raise ValueError('Parquet requires distinct top-level field names.')
        def rows():
            for batch in f.iter_batches(batch_size=4096):
                cols=[batch.column(i).to_pylist() for i in range(batch.num_columns)]
                for values in zip(*cols): yield [text(v) for v in values]
        yield headers,rows()


def parquet_export(path,headers,rows):
    """Export raw grid strings (including formulas). No guessed column dtype."""
    pa=require('pyarrow'); pq=require('pyarrow.parquet','pyarrow')
    from itertools import islice
    headers=list(headers)
    if not headers or len(headers)!=len(set(headers)): raise ValueError('Parquet export requires unique headers.')
    schema=pa.schema([(h,pa.string()) for h in headers]); path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent); os.close(fd)
    try:
        with pq.ParquetWriter(tmp,schema,compression='snappy') as out:
            rows=iter(rows)
            while True:
                batch=list(islice(rows,4096))
                if not batch: break
                columns=[[text(row[i]) if i<len(row) else '' for row in batch] for i in range(len(headers))]
                out.write_table(pa.Table.from_arrays([pa.array(col,type=pa.string()) for col in columns],schema=schema))
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


@contextmanager
def can_input(path,dbc=None):
    can=require('can','python-can'); messages={}
    if dbc:
        cantools=require('cantools'); db=cantools.database.load_file(str(dbc))
        for msg in db.messages:
            key=(msg.frame_id,msg.is_extended_frame)
            if key in messages: raise ValueError(f'DBC has ambiguous message ID {key}; use a single-bus database.')
            messages[key]=msg
    def rows(reader):
        for m in reader:
            name=decoded=''; status='not requested'
            if dbc:
                msg=messages.get((m.arbitration_id,m.is_extended_id))
                if m.is_error_frame or m.is_remote_frame: status='non-data frame'
                elif msg is None: status='unknown ID'
                else:
                    name=msg.name
                    try:
                        decoded=json.dumps(msg.decode(m.data,decode_choices=False,scaling=True),default=str,ensure_ascii=False)
                        status='decoded'
                    except Exception as exc: status='decode error: '+str(exc)
            yield [text(m.timestamp),text(m.channel),f'0x{m.arbitration_id:X}',int(m.is_extended_id),int(m.is_fd),int(m.is_remote_frame),int(m.is_error_frame),int(m.is_rx),m.dlc,bytes(m.data).hex().upper(),name,decoded,status]
    # LogReader opens a recorded file only; no live bus is created.
    with can.LogReader(str(path)) as reader:
        yield CAN_HEADERS,rows(reader)


def channel_inventory(db):
    """Discover original channel identities in a long-format import."""
    if list(db.headers)!=LONG_HEADERS: raise ValueError('Select a long-form MDF/TDMS measurement worksheet.')
    keys=(0,1,2,6,7,9)
    expr=', '.join(f"json_extract(data,'$[{i}]')" for i in keys)
    rows=db.conn.execute(f'SELECT DISTINCT {expr} FROM rows LIMIT 10001').fetchall()
    if len(rows)>10000:raise ValueError('Channel inventory exceeds 10,000 entries.')
    return rows


def channel_rows(db, key):
    # Sort in current raw base-row order, not by time, so clock resets are not hidden.
    keys=(0,1,2,6,7,9)
    where=' AND '.join(f"json_extract(data,'$[{i}]') IS ?" for i in keys)
    cursor=db.conn.execute(f'SELECT data FROM rows WHERE {where} ORDER BY sort_key,id',key)
    try:
        for raw, in cursor:
            values=json.loads(raw)
            if len(values)!=len(LONG_HEADERS):raise ValueError('Malformed long-form measurement row.')
            yield values
    finally:cursor.close()


def channel_alignment_groups(db,keys,offsets):
    if not keys or len(keys)!=len(offsets):raise ValueError('Select and assign each channel clock.')
    headers=['Timestamp_s'];groups=[]
    for i,(key,offset) in enumerate(zip(keys,offsets),1):
        name,g,c,unit,origin,source=key
        headers.append(f'{i}:{source}:{g}/{name} [{unit}]')
        def rows(k=key):
            for row in channel_rows(db,k):
                if row[5].startswith('='):raise ValueError('Formula cells cannot be aligned as measurement values.')
                # Keep invalid samples as missing on their original clock.
                yield row[4], ['' if row[8]=='0' else row[5]]
        groups.append((rows(),1,offset))
    return headers,groups


def extract_channel(db,key,stride=1):
    """Raw channel rows, including sample number and validity; optional stride.
    Decimation does not filter; never use the result for original fatigue peaks.
    """
    if stride<1:raise ValueError('Stride must be positive.')
    for i,row in enumerate(channel_rows(db,key)):
        if i%stride==0:yield row
