"""Large-table sorting, regular-expression edits and arithmetic series."""
import json
import re
from decimal import Decimal, InvalidOperation


def sort_columns(db, keys):
    """Stable lexicographic sort, numeric before text, blanks last for every key."""
    if not keys or len({c for c,_ in keys})!=len(keys) or any(not 0<=c<len(db.headers) for c,_ in keys):raise ValueError('Invalid sort keys')
    order=[]
    for c,descending in keys:
        x=f"json_extract(data, '$[{c}]')";d='DESC' if descending else 'ASC'
        order.extend([f'csv_sort_class({x}) ASC',f'CASE WHEN csv_sort_class({x})=0 THEN csv_sort_num({x}) END {d}',f'CASE WHEN csv_sort_class({x})=1 THEN csv_sort_text({x}) END {d}'])
    order.append('sort_key ASC');order.append('id ASC')
    db.conn.execute('DROP TABLE IF EXISTS temp.multi_sort_order')
    db.conn.execute('CREATE TEMP TABLE multi_sort_order(id INTEGER PRIMARY KEY, new_key REAL NOT NULL)')
    db.conn.execute('INSERT INTO multi_sort_order SELECT id,ROW_NUMBER() OVER (ORDER BY '+','.join(order)+')-1 FROM rows')
    db.conn.execute('UPDATE rows SET sort_key=(SELECT new_key FROM multi_sort_order WHERE multi_sort_order.id=rows.id)')
    db.conn.execute('DROP TABLE multi_sort_order');db.dense_keys=True;db.conn.commit()


def regex_find(db, pattern, start_row=0, start_col=-1, case=False, whole=False):
    regex=re.compile(pattern,0 if case else re.IGNORECASE);match=regex.fullmatch if whole else regex.search
    total=db.row_count()
    if not total:return None
    start_row=max(0,min(total-1,start_row))
    for wrap in (False,True):
        offset,count=(0,start_row+1) if wrap else (start_row,total-start_row)
        cursor=db.conn.execute('SELECT data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?',(count,offset))
        for r,(raw,) in enumerate(cursor,offset):
            vals=json.loads(raw);a=start_col+1 if not wrap and r==start_row else 0;b=min(start_col+1,len(db.headers)) if wrap and r==start_row else len(db.headers)
            for c in range(max(0,a),max(0,b)):
                if match(vals[c] if c<len(vals) else ''):return r,c
    return None


def regex_replace(db, pattern, replacement, case=False, whole=False, progress=None):
    regex=re.compile(pattern,0 if case else re.IGNORECASE)
    # Validate replacement backreferences even for an empty dataset.
    regex.sub(replacement,'')
    n=0;scanned=0;cursor=db.conn.execute('SELECT id,data FROM rows ORDER BY id')
    while True:
        batch=cursor.fetchmany(1000)
        if not batch:break
        updates=[]
        for rid,raw in batch:
            vals=json.loads(raw);changed=False
            for i,v in enumerate(vals):
                if whole:
                    m=regex.fullmatch(v);new=m.expand(replacement) if m else v
                else:new=regex.sub(replacement,v)
                if new!=v:vals[i]=new;changed=True;n+=1
            if changed:updates.append((json.dumps(vals,ensure_ascii=False),rid))
        db.conn.executemany('UPDATE rows SET data=? WHERE id=?',updates);scanned+=len(batch)
        if progress:progress(scanned,n)
    db.conn.commit();return n


def series(start,step,count):
    start,step=Decimal(str(start)),Decimal(str(step))
    if not start.is_finite() or not step.is_finite() or count<1:raise ValueError('Invalid series parameters')
    for i in range(count):yield str(start+step*i)
