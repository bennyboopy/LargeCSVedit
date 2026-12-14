"""Literal-column validation; no formula result evaluation or mutation of source data."""
import json
import math
from decimal import Decimal, InvalidOperation

MODES=('number','integer','list','text length')


def normalize_rule(rule):
    if not isinstance(rule,dict) or rule.get('mode') not in MODES:
        raise ValueError('Invalid validation type')
    mode=rule['mode']; blank=rule.get('allow_blank',True)
    if type(blank) is not bool: raise ValueError('Invalid blank policy')
    result={'mode':mode,'allow_blank':blank}
    if mode=='list':
        choices=rule.get('choices')
        if not isinstance(choices,list) or not 1<=len(choices)<=1000 or any(not isinstance(x,str) or len(x)>4096 for x in choices):
            raise ValueError('Enter 1–1,000 permitted literal values')
        result['choices']=list(dict.fromkeys(choices))
    else:
        lo,hi=float(rule['low']),float(rule['high'])
        if not math.isfinite(lo) or not math.isfinite(hi) or lo>hi: raise ValueError('Enter finite ordered bounds')
        if mode=='text length' and (lo<0 or not lo.is_integer() or not hi.is_integer()): raise ValueError('Length bounds must be nonnegative integers')
        result.update(low=lo,high=hi)
    return result


def accepts(value,rule):
    if value=='':return rule['allow_blank']
    if value.startswith('='):return False
    mode=rule['mode']
    if mode=='list':return value in rule['choices']
    if mode=='text length':return rule['low']<=len(value)<=rule['high']
    try:n=Decimal(value)
    except (InvalidOperation,ValueError,TypeError,OverflowError):return False
    if not n.is_finite() or not Decimal(str(rule['low']))<=n<=Decimal(str(rule['high'])):return False
    return mode!='integer' or n==n.to_integral_value()


def validated_columns(db):
    rules=getattr(db,'validation_rules',{})
    return [(i,name,rules[name]) for i,name in enumerate(db.headers) if name in rules and db.headers.count(name)==1]


def install_guard(db):
    """Check changed literal cells during journaled edits. Undo and import are exempt."""
    db.conn.execute('DROP TRIGGER IF EXISTS validation_update')
    if not db.validation_rules:
        db.conn.commit();return
    columns=validated_columns(db)
    def check(old,new):
        if not db.conn.grouped:return 1
        before,after=json.loads(old),json.loads(new)
        for i,name,rule in columns:
            a=before[i] if i<len(before) else ''; b=after[i] if i<len(after) else ''
            if a!=b and not accepts(b,rule):return 0
        return 1
    db.conn.create_function('lc_validate_change',2,check)
    db.conn.execute("CREATE TEMP TRIGGER validation_update BEFORE UPDATE OF data ON rows WHEN lc_validate_change(OLD.data,NEW.data)=0 BEGIN SELECT RAISE(ABORT,'Cell violates column validation rule'); END")
    db.conn.commit()


def audit(db,limit=100):
    columns=validated_columns(db); count=0; examples=[]
    if not columns:return count,examples
    for pos,(raw,) in enumerate(db.conn.execute('SELECT data FROM rows ORDER BY sort_key,id')):
        cells=json.loads(raw)
        for i,name,rule in columns:
            v=cells[i] if i<len(cells) else ''
            if not accepts(v,rule):
                count+=1
                if len(examples)<limit:examples.append((pos+1,name,v))
    return count,examples
