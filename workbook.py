"""Versioned workbook snapshots. Streaming, inert JSON rows, atomic replacement."""
import json
import os
import tempfile
import zipfile
from pathlib import Path

VERSION = 1
MAX_SHEETS = 256


def write_workbook(path, sheets, checkpoint=None):
    """sheets: sequence of (name, CsvDatabase, view metadata). No undo journal."""
    path = Path(path)
    if not 1 <= len(sheets) <= MAX_SHEETS:
        raise ValueError('Invalid sheet count')
    fd, temp = tempfile.mkstemp(prefix='.workbook-', suffix='.tmp', dir=path.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(temp, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True) as z:
            manifest = {'format': 'LargeCSVedit', 'version': VERSION, 'sheets': []}
            for i, (name, db, view) in enumerate(sheets):
                if db.conn is not None and db.conn.in_transaction:
                    raise ValueError('Cannot snapshot during an active transaction')
                entry = f'sheets/{i}.jsonl'
                count = 0
                with z.open(entry, 'w', force_zip64=True) as f:
                    if db.conn is not None:
                        for (data,) in db.conn.execute('SELECT data FROM rows ORDER BY sort_key,id'):
                            if checkpoint and count % 1000 == 0: checkpoint()
                            f.write(data.encode('utf-8') + b'\n')
                            count += 1
                manifest['sheets'].append({'name': str(name), 'entry': entry, 'headers': list(db.headers), 'has_header': bool(db.has_header), 'rows': count, 'view': view})
            z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False))
        with open(temp, 'rb+') as f:
            os.fsync(f.fileno())
        if checkpoint: checkpoint()
        os.replace(temp, path)
    finally:
        if os.path.exists(temp): os.unlink(temp)


def read_workbook(path, db_factory):
    """Stage all sheets into independent temporary DBs before replacing UI state."""
    result = []
    try:
        with zipfile.ZipFile(path) as z:
            if z.getinfo('manifest.json').file_size > 8_000_000:
                raise ValueError('Manifest too large')
            manifest = json.loads(z.read('manifest.json'))
            if manifest.get('format') != 'LargeCSVedit' or manifest.get('version') != VERSION:
                raise ValueError('Unsupported workbook format')
            sheets = manifest['sheets']
            if not isinstance(sheets,list) or not 1 <= len(sheets) <= MAX_SHEETS:
                raise ValueError('Invalid sheet count')
            for i, meta in enumerate(sheets):
                headers = meta['headers']; expected = meta['rows']
                if not isinstance(headers,list) or not all(isinstance(h,str) for h in headers) or not isinstance(expected,int) or expected < 0:
                    raise ValueError('Invalid sheet metadata')
                if meta['entry'] != f'sheets/{i}.jsonl': raise ValueError('Invalid sheet entry')
                db = db_factory()
                result.append((str(meta['name']), db, meta.get('view',{})))
                def rows():
                    n = 0
                    with z.open(meta['entry']) as f:
                        for line in f:
                            row = json.loads(line)
                            if not isinstance(row,list) or not all(isinstance(v,str) for v in row) or len(row)>len(headers):
                                raise ValueError('Invalid cell data')
                            n += 1
                            if n > expected: raise ValueError('Row count mismatch')
                            yield row
                    if n != expected: raise ValueError('Row count mismatch')
                db.import_matrix_rows(rows(), headers)
                db.has_header = bool(meta['has_header'])
        return result
    except BaseException:
        for _,db,_ in result: db.close()
        raise
