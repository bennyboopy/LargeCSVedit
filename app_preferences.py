"""Local, explicit user preference persistence (never stores measurement data)."""
import json
import os
import tempfile
from pathlib import Path

DEFAULTS={'version':1,'page_size':'All rows','formula_results':True,'recovery_enabled':True}
PAGE_SIZES=('All rows','100','250','500','1000')

def settings_path():
    return Path(os.environ.get('LARGECSVEDIT_SETTINGS_PATH') or (Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local'/'state')/'LargeCSVedit'/'settings.json'))

def validate(data):
    if not isinstance(data,dict) or data.get('version')!=1:raise ValueError('Unsupported preferences version')
    if data.get('page_size') not in PAGE_SIZES:raise ValueError('Invalid page size')
    if type(data.get('formula_results')) is not bool or type(data.get('recovery_enabled')) is not bool:raise ValueError('Invalid preference flags')
    return {k:data[k] for k in DEFAULTS}

def load(path):
    path=Path(path)
    if not path.exists():return dict(DEFAULTS)
    if path.stat().st_size>65536:raise ValueError('Preferences file too large')
    return validate(json.loads(path.read_text(encoding='utf-8')))

def save(path,data):
    data=validate(data);path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.settings-',suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(data,f,indent=2);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
