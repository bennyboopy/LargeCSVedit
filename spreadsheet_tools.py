"""Bounded, read-only spreadsheet presentation, column filters and series inference."""
import math
from decimal import Decimal, InvalidOperation, localcontext

OPS=('contains','equals','starts','ends','empty','not_empty','selected','>=','<=','>','<','between')
NUM_OPS=('>=','<=','>','<','between')
FORMATS=('general','fixed','scientific','percent','grouped')
COLORS={'none':'white','red':'#fce1e1','green':'#d9f1de','yellow':'#fff2c6','blue':'#dce9ff'}
MAX_VALUES=500

def number(value):
    try:
        v=float(str(value).strip())
        return v if math.isfinite(v) else None
    except (ValueError,TypeError,OverflowError):return None

def condition(spec):
    col=int(spec['col']); op=spec['op']
    if col<0 or op not in OPS:raise ValueError('Invalid column or condition')
    e=f"COALESCE(CAST(json_extract(data, '$[{col}]') AS TEXT), '')"
    if op=='selected':
        values=spec.get('values',[])
        if not isinstance(values,list) or len(values)>MAX_VALUES or not all(isinstance(x,str) for x in values):raise ValueError('Invalid selected values')
        return (f"{e} COLLATE BINARY IN ({','.join('?' for _ in values)})",values) if values else ('0',[])
    if op in NUM_OPS:
        low=number(spec.get('value'))
        if low is None:raise ValueError('Enter a finite numeric threshold')
        n=f'lc_finite_number({e})'
        if op=='between':
            high=number(spec.get('high'))
            if high is None or high<low:raise ValueError('Enter ordered finite bounds')
            return f'{n} BETWEEN ? AND ?',[low,high]
        return f'{n} {op} ?',[low]
    v=str(spec.get('value','')); case=bool(spec.get('case'))
    cmp=e if case else f'lower({e})'; v=v if case else v.lower()
    if op=='empty':return f'length(trim({e}))=0',[]
    if op=='not_empty':return f'length(trim({e}))>0',[]
    if op=='equals':return f'{cmp}=?',[v]
    if op=='starts':return f'substr({cmp},1,length(?))=?',[v,v]
    if op=='ends':return (f'substr({cmp},-length(?))=?',[v,v]) if v else ('1',[])
    return f'instr({cmp},?)>0',[v]

def multi_clause(spec):
    criteria=spec.get('criteria',[])
    if not isinstance(criteria,list) or len(criteria)>32:raise ValueError('At most 32 column conditions')
    parts=[]; params=[]
    for item in criteria:
        sql,args=condition(item);parts.append('('+sql+')');params.extend(args)
    if len(params)>900:raise ValueError('Too many selected values across filters (max 900 parameters)')
    return ' AND '.join(parts) or '1',params

def distinct_values(db,col,spec=None,search=''):
    if not 0<=col<len(db.headers):raise ValueError('Invalid column')
    e=f"COALESCE(CAST(json_extract(data, '$[{col}]') AS TEXT), '')"
    where,params=db._filter_clause(spec)
    rows=db.conn.execute(f'SELECT DISTINCT {e} AS v FROM rows WHERE ({where}) AND instr(lower({e}),lower(?))>0 ORDER BY v COLLATE BINARY LIMIT ?',params+[search,MAX_VALUES+1]).fetchall()
    return [r[0] for r in rows[:MAX_VALUES]],len(rows)>MAX_VALUES

def validate_style(style):
    mode=style.get('mode','general'); precision=int(style.get('precision',3)); color=style.get('color','none'); op=style.get('op','none')
    if mode not in FORMATS or not 0<=precision<=12 or color not in COLORS or op not in ('none',)+NUM_OPS:raise ValueError('Invalid display format')
    low=number(style.get('value')); high=number(style.get('high'))
    if op!='none' and (low is None or (op=='between' and (high is None or high<low))):raise ValueError('Invalid highlighting bounds')
    return dict(mode=mode,precision=precision,color=color,op=op,value=low,high=high)

def present(value,style):
    if not style:return value,'white'
    v=number(value)
    if v is None:return value,'white'
    p=style['precision']; mode=style['mode']; color='white'; op=style['op']; low=style['value']; high=style['high']
    if op!='none':
        match={'>=':lambda:v>=low,'<=':lambda:v<=low,'>':lambda:v>low,'<':lambda:v<low,'between':lambda:low<=v<=high}[op]()
        if match:color=COLORS[style['color']]
    if mode=='fixed':value=f'{v:.{p}f}'
    elif mode=='scientific':value=f'{v:.{p}e}'
    elif mode=='percent':value=f'{v:.{p}%}'
    elif mode=='grouped':value=f'{v:,.{p}f}'
    return value,color

def infer_series(values):
    if len(values)<2:return None
    try:
        # Bound decimal exponent and precision to prevent pathological input costs.
        nums=[Decimal(v.strip()) for v in values]
        if any(not v.is_finite() or abs(v.adjusted())>100 or len(v.as_tuple().digits)>30 for v in nums):return None
        with localcontext() as ctx:
            ctx.prec=256; step=nums[1]-nums[0]
            if any(b-a!=step for a,b in zip(nums,nums[1:])):return None
        return nums[0],step
    except (InvalidOperation,ValueError,AttributeError):return None

def series_value(seed,i):
    with localcontext() as ctx:
        ctx.prec=256
        return str(seed[0]+seed[1]*i)
