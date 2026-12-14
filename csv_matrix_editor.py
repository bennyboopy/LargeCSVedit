from disk_history import DiskHistory, WorkingConnection
import ast
import bisect
import csv
import io
from itertools import zip_longest
import json
import math
import operator
import os
import re
import sqlite3
import struct
import zlib
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk


APP_NAME = "Large CSV Matrix Editor"
APP_VERSION = "0.13"
PAGE_SIZE_DEFAULT = 250
MAX_FORMULA_DEPTH = 30
UNDO_CELL_LIMIT = 100_000
CLIPBOARD_CELL_LIMIT = 1_000_000
CLIPBOARD_TEXT_LIMIT = 64_000_000
UNDO_STRUCT_CHANGE_LIMIT = 20_000

ROW_HEADER_WIDTH = 72
COL_WIDTH = 132
HEADER_HEIGHT = 28
ROW_HEIGHT = 24


def excel_col_name(index_zero_based: int) -> str:
    n = index_zero_based + 1
    s = ""
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def excel_col_index(name: str) -> int:
    result = 0
    for ch in name.upper():
        if not ("A" <= ch <= "Z"):
            raise ValueError("Invalid column reference")
        result = result * 26 + (ord(ch) - 64)
    return result - 1


# $A$1, A$1, $A1, A1
CELL_RE = re.compile(r"(?<![A-Za-z0-9_])(?P<col_abs>\$?)(?P<col>[A-Za-z]+)(?P<row_abs>\$?)(?P<row>[1-9][0-9]*)(?![A-Za-z0-9_])")
RANGE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<a>\$?[A-Za-z]+\$?[1-9][0-9]*):(?P<b>\$?[A-Za-z]+\$?[1-9][0-9]*)(?![A-Za-z0-9_])"
)


def parse_cell_ref(ref: str):
    m = CELL_RE.fullmatch(ref)
    if not m:
        raise ValueError(f"Bad cell reference: {ref}")
    return (
        excel_col_index(m.group("col")),
        int(m.group("row")) - 1,
        bool(m.group("col_abs")),
        bool(m.group("row_abs")),
    )


def shift_formula_refs(formula: str, row_delta: int, col_delta: int) -> str:
    """Shift A1 references while preserving $ absolute row/column anchors."""
    if not isinstance(formula, str) or not formula.startswith("="):
        return formula

    def repl(m):
        col = excel_col_index(m.group("col"))
        row = int(m.group("row")) - 1
        if not m.group("col_abs"):
            col += col_delta
        if not m.group("row_abs"):
            row += row_delta
        if col < 0 or row < 0:
            return "#REF!"
        return (
            ("$" if m.group("col_abs") else "")
            + excel_col_name(col)
            + ("$" if m.group("row_abs") else "")
            + str(row + 1)
        )

    return CELL_RE.sub(repl, formula)


def structural_adjust_formula(formula: str, axis: str, index: int, operation: str, count=1) -> str:
    """Adjust A1 references for inserted/deleted rows or columns.

    Structural edits ignore $ anchors, matching spreadsheet behavior. Ranges are
    handled before scalar references so deleting a row inside A1:A10 shrinks the
    range rather than producing a broken endpoint.
    """
    if not isinstance(formula, str) or not formula.startswith("="):
        return formula
    if axis not in ("row", "col") or operation not in ("insert", "delete"):
        raise ValueError("Bad structural adjustment")

    if count < 1:
        raise ValueError("Count must be positive")
    placeholders = {}

    def format_ref(col, row, col_abs, row_abs):
        if col < 0 or row < 0:
            return "#REF!"
        return (
            ("$" if col_abs else "")
            + excel_col_name(col)
            + ("$" if row_abs else "")
            + str(row + 1)
        )

    def adjust_range(m):
        a = parse_cell_ref(m.group("a"))
        b = parse_cell_ref(m.group("b"))
        c1, r1, ca1, ra1 = a
        c2, r2, ca2, ra2 = b

        if axis == "row":
            x1, x2 = r1, r2
        else:
            x1, x2 = c1, c2
        forward = x1 <= x2
        lo, hi = sorted((x1, x2))

        invalid = False
        if operation == "insert":
            if index <= lo:
                lo += count
                hi += count
            elif lo < index <= hi:
                hi += count
        else:
            end = index + count
            overlap = max(0, min(hi + 1, end) - max(lo, index))
            if overlap == hi - lo + 1:
                invalid = True
            else:
                lo = lo - count if lo >= end else min(lo, index)
                hi = hi - count if hi >= end else (index - 1 if hi >= index else hi)

        if invalid:
            replacement = "#REF!"
        else:
            nx1, nx2 = (lo, hi) if forward else (hi, lo)
            if axis == "row":
                r1n, r2n = nx1, nx2
                c1n, c2n = c1, c2
            else:
                c1n, c2n = nx1, nx2
                r1n, r2n = r1, r2
            replacement = (
                format_ref(c1n, r1n, ca1, ra1)
                + ":"
                + format_ref(c2n, r2n, ca2, ra2)
            )

        token = f"__RANGE_TOKEN_{len(placeholders)}__"
        placeholders[token] = replacement
        return token

    out = RANGE_RE.sub(adjust_range, formula)

    def adjust_cell(m):
        col = excel_col_index(m.group("col"))
        row = int(m.group("row")) - 1
        coord = row if axis == "row" else col
        if operation == "insert":
            if coord >= index:
                coord += count
        else:
            if index <= coord < index + count:
                return "#REF!"
            if coord >= index + count:
                coord -= count
        if axis == "row":
            row = coord
        else:
            col = coord
        return format_ref(col, row, bool(m.group("col_abs")), bool(m.group("row_abs")))

    out = CELL_RE.sub(adjust_cell, out)
    for token, value in placeholders.items():
        out = out.replace(token, value)
    return out


class FormulaError(Exception):
    pass


class SafeArithmetic:
    BIN_OPS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }
    UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
    FUNCS = {
        "SUM": lambda *x: sum(x),
        "MIN": lambda *x: min(x),
        "MAX": lambda *x: max(x),
        "AVG": lambda *x: sum(x) / len(x) if x else 0.0,
        "AVERAGE": lambda *x: sum(x) / len(x) if x else 0.0,
        "ABS": abs,
        "ROUND": round,
        "SQRT": math.sqrt,
    }

    def eval(self, expression: str):
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise FormulaError("Formula syntax error") from exc
        return self._node(tree.body)

    def _node(self, node):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)):
                return node.value
            raise FormulaError("Only numeric constants are supported")

        if isinstance(node, ast.BinOp) and type(node.op) in self.BIN_OPS:
            return self.BIN_OPS[type(node.op)](self._node(node.left), self._node(node.right))

        if isinstance(node, ast.UnaryOp) and type(node.op) in self.UNARY_OPS:
            return self.UNARY_OPS[type(node.op)](self._node(node.operand))

        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name = node.func.id.upper()
            if name not in self.FUNCS:
                raise FormulaError(f"Function {name} is not supported")
            args = [self._node(arg) for arg in node.args]
            return self.FUNCS[name](*args)

        raise FormulaError("Unsupported formula expression")



class MatlabMatError(Exception):
    pass


def _try_import_h5py():
    try:
        import h5py
        return h5py
    except Exception:
        return None


def _h5_decode_scalar(value):
    if hasattr(value, "item"):
        try:
            value = value.item()
        except Exception:
            pass
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def _h5_char_dataset_to_string(ds):
    try:
        arr = ds[()]
        flat = arr.flatten() if hasattr(arr, "flatten") else arr
        vals = []
        for x in flat:
            x = _h5_decode_scalar(x)
            if isinstance(x, int):
                vals.append(chr(x))
            elif isinstance(x, str):
                vals.append(x)
        return "".join(vals).rstrip("\\x00")
    except Exception:
        return None


def _h5_is_reference_dtype(dtype, h5py):
    try:
        return h5py.check_dtype(ref=dtype) is not None
    except Exception:
        return False


def matlab_hdf5_object_rows(path, root_name, max_depth=8, max_items=200000):
    """Flatten nested MATLAB v7.3/HDF5 objects to hierarchy-preserving long form."""
    h5py = _try_import_h5py()
    if h5py is None:
        raise MatlabMatError("Optional h5py package is required for MATLAB v7.3.")
    rows=[]
    seen=set()
    with h5py.File(path,"r") as f:
        if root_name not in f:
            raise MatlabMatError(f"HDF5 object {root_name!r} was not found.")
        def add(path_txt,index_txt,field_txt,value,typ):
            if len(rows) < max_items:
                rows.append([str(path_txt),str(index_txt),str(field_txt),"" if value is None else str(value),str(typ)])
        def walk(obj,path_txt,depth=0,field_name=""):
            if len(rows)>=max_items: return
            if depth>max_depth:
                add(path_txt,"",field_name,"<max depth reached>","limit"); return
            try: oid=int(obj.id.__hash__())
            except Exception: oid=None
            if oid is not None and oid in seen and depth>0:
                add(path_txt,"",field_name,"<reference already visited>","reference"); return
            if oid is not None: seen.add(oid)
            if isinstance(obj,h5py.Group):
                mc=obj.attrs.get("MATLAB_class",b"")
                if isinstance(mc,bytes): mc=mc.decode("utf-8","replace")
                add(path_txt,"",field_name,"",f"group:{mc or 'group'}")
                for key,child in obj.items():
                    if key=="#refs#": continue
                    walk(child,f"{path_txt}/{key}",depth+1,key)
                return
            if not isinstance(obj,h5py.Dataset):
                add(path_txt,"",field_name,repr(obj),type(obj).__name__); return
            mc=obj.attrs.get("MATLAB_class",b"")
            if isinstance(mc,bytes): mc=mc.decode("utf-8","replace")
            if mc=="char":
                add(path_txt,"",field_name,_h5_char_dataset_to_string(obj),"char"); return
            if _h5_is_reference_dtype(obj.dtype,h5py):
                refs=obj[()]
                try: flat=refs.flatten()
                except Exception: flat=[refs]
                for i,ref in enumerate(flat):
                    try: target=f[ref]
                    except Exception:
                        add(path_txt,i,field_name,"<null/unresolved reference>","reference"); continue
                    walk(target,f"{path_txt}[{i}]",depth+1,field_name)
                return
            if getattr(obj.dtype,"names",None):
                data=obj[()]
                try: flat=data.flatten()
                except Exception: flat=[data]
                for i,rec in enumerate(flat):
                    for name in obj.dtype.names:
                        try: add(path_txt,i,name,_h5_decode_scalar(rec[name]),f"compound:{obj.dtype[name]}")
                        except Exception as exc: add(path_txt,i,name,f"<error: {exc}>","error")
                return
            data=obj[()]
            shape=getattr(data,"shape",())
            if shape==():
                add(path_txt,"",field_name,_h5_decode_scalar(data),f"{mc or obj.dtype}"); return
            try: flat=data.flatten()
            except Exception: flat=[data]
            for i,v in enumerate(flat):
                add(path_txt,i,field_name,_h5_decode_scalar(v),f"{mc or obj.dtype}")
                if len(rows)>=max_items: break
        walk(f[root_name],root_name)
    if len(rows)>=max_items:
        rows.append([root_name,"","","<truncated>",f"limit:{max_items}"])
    return rows


def matlab_hdf5_inventory(path):
    """Inventory MATLAB v7.3/HDF5 variables, including nested/reference objects."""
    h5py=_try_import_h5py()
    if h5py is None:
        raise MatlabMatError("MATLAB v7.3/HDF5 file detected. v0.6 can import it when the optional 'h5py' package is installed. Classic MAT v5/v6/v7 remains dependency-free.")
    out=[]
    with h5py.File(path,"r") as f:
        for name,obj in f.items():
            if name=="#refs#": continue
            if isinstance(obj,h5py.Dataset):
                shape=tuple(int(x) for x in obj.shape)
                dtype=str(obj.dtype)
                mc=obj.attrs.get("MATLAB_class",b"")
                if isinstance(mc,bytes): mc=mc.decode("utf-8","replace")
                simple=(len(shape)<=2 and obj.dtype.kind in "biufcSU" and not _h5_is_reference_dtype(obj.dtype,h5py))
                out.append({"name":name,"dims":list(shape),"dtype":dtype,"supported":True,"simple":simple,
                            "kind":mc or ("reference" if _h5_is_reference_dtype(obj.dtype,h5py) else "dataset")})
            elif isinstance(obj,h5py.Group):
                mc=obj.attrs.get("MATLAB_class",b"")
                if isinstance(mc,bytes): mc=mc.decode("utf-8","replace")
                out.append({"name":name,"dims":[],"dtype":"group","supported":True,"simple":False,"kind":mc or "group"})
    return out


def matlab_hdf5_rows(path, name):
    h5py = _try_import_h5py()
    if h5py is None:
        raise MatlabMatError("Optional h5py package is required for MATLAB v7.3.")
    with h5py.File(path, "r") as f:
        ds=f[name]
        arr=ds[()]
        shape=arr.shape
        # MATLAB HDF5 datasets commonly appear transposed relative to MATLAB display.
        if len(shape)==0:
            return [[arr.item()]]
        if len(shape)==1:
            return [[x.item() if hasattr(x,"item") else x] for x in arr]
        if len(shape)==2:
            # transpose to MATLAB row/column orientation
            arr=arr.T
            rows=[]
            for r in arr:
                row=[]
                for x in r:
                    if hasattr(x,"item"): x=x.item()
                    if isinstance(x, bytes): x=x.decode("utf-8","replace")
                    row.append(x)
                rows.append(row)
            return rows
        raise MatlabMatError(f"{name} is {shape}; select a 1-D or 2-D dataset.")


class MatlabV5Reader:
    """Small dependency-free reader for MATLAB Level-5 MAT files (v5/v6/v7, including miCOMPRESSED).

    Supported import targets: real numeric/logical matrices and character arrays.
    Complex, sparse, cell, object and struct arrays are detected but not imported as a flat matrix.
    MATLAB v7.3 files use HDF5 and are intentionally reported separately.
    """
    MI_INT8=1; MI_UINT8=2; MI_INT16=3; MI_UINT16=4; MI_INT32=5; MI_UINT32=6
    MI_SINGLE=7; MI_DOUBLE=9; MI_INT64=12; MI_UINT64=13; MI_MATRIX=14
    MI_COMPRESSED=15; MI_UTF8=16; MI_UTF16=17; MI_UTF32=18

    MX_CELL=1; MX_STRUCT=2; MX_OBJECT=3; MX_CHAR=4; MX_SPARSE=5
    MX_DOUBLE=6; MX_SINGLE=7; MX_INT8=8; MX_UINT8=9; MX_INT16=10
    MX_UINT16=11; MX_INT32=12; MX_UINT32=13; MX_INT64=14; MX_UINT64=15

    _fmts = {
        MI_INT8:("b",1), MI_UINT8:("B",1), MI_INT16:("h",2), MI_UINT16:("H",2),
        MI_INT32:("i",4), MI_UINT32:("I",4), MI_SINGLE:("f",4), MI_DOUBLE:("d",8),
        MI_INT64:("q",8), MI_UINT64:("Q",8)
    }

    def __init__(self, path):
        self.path = str(path)
        self.endian = "<"
        self.variables = []

    @staticmethod
    def _pad8(n):
        return (8 - (n % 8)) % 8

    def _tag(self, buf, pos):
        if pos + 4 > len(buf):
            return None
        a = struct.unpack_from(self.endian+"I", buf, pos)[0]
        small_type = a & 0xffff
        small_n = (a >> 16) & 0xffff
        if small_n and small_n <= 4 and small_type:
            if pos + 8 > len(buf): return None
            return small_type, small_n, pos+4, pos+8
        if pos + 8 > len(buf): return None
        typ, n = struct.unpack_from(self.endian+"II", buf, pos)
        data_pos = pos + 8
        return typ, n, data_pos, data_pos + n + self._pad8(n)

    def _numeric(self, typ, raw):
        if typ not in self._fmts:
            raise MatlabMatError(f"Unsupported MATLAB numeric storage type {typ}")
        fmt, size = self._fmts[typ]
        n = len(raw)//size
        if not n: return []
        return list(struct.unpack(self.endian + fmt*n, raw[:n*size]))

    def _parse_matrix(self, payload):
        pos=0
        parts=[]
        while pos < len(payload):
            t=self._tag(payload,pos)
            if not t: break
            typ,n,dp,np=t
            parts.append((typ,payload[dp:dp+n]))
            pos=np
        if len(parts) < 4:
            return None
        flags = self._numeric(parts[0][0], parts[0][1])
        if not flags: return None
        mxclass = int(flags[0]) & 0xff
        is_complex = bool(int(flags[0]) & 0x0800)
        dims = [int(x) for x in self._numeric(parts[1][0], parts[1][1])]
        name = parts[2][1].decode("utf-8","replace").rstrip("\x00")
        if not name: name="unnamed"
        supported = mxclass in {self.MX_CHAR,self.MX_DOUBLE,self.MX_SINGLE,self.MX_INT8,self.MX_UINT8,
                                self.MX_INT16,self.MX_UINT16,self.MX_INT32,self.MX_UINT32,self.MX_INT64,self.MX_UINT64}
        info={"name":name,"dims":dims,"class":mxclass,"complex":is_complex,"supported":supported and not is_complex,
              "values":None,"kind":"char" if mxclass==self.MX_CHAR else "numeric"}
        if info["supported"] and len(parts)>=4:
            if mxclass == self.MX_CHAR:
                typ, raw = parts[3]
                if typ == self.MI_UTF8:
                    vals=list(raw.decode("utf-8","replace"))
                elif typ in (self.MI_UINT16,self.MI_UTF16):
                    enc="utf-16-le" if self.endian=="<" else "utf-16-be"
                    vals=list(raw.decode(enc,"replace"))
                else:
                    vals=[chr(int(v)) for v in self._numeric(typ,raw)]
                info["values"]=vals
            else:
                info["values"]=self._numeric(parts[3][0],parts[3][1])
        return info

    def _scan_elements(self, buf):
        pos=0
        found=[]
        while pos < len(buf):
            t=self._tag(buf,pos)
            if not t: break
            typ,n,dp,np=t
            payload=buf[dp:dp+n]
            if typ == self.MI_MATRIX:
                v=self._parse_matrix(payload)
                if v: found.append(v)
            elif typ == self.MI_COMPRESSED:
                try:
                    found.extend(self._scan_elements(zlib.decompress(payload)))
                except zlib.error as e:
                    raise MatlabMatError(f"Could not decompress MAT element: {e}")
            pos=dp+n if typ == self.MI_COMPRESSED else np
        return found

    def read(self):
        with open(self.path, "rb") as probe:
            raw=probe.read(4104)
        if raw.startswith(b"MATLAB 7.3 MAT-file") or any(raw[o:o+8] == b"\x89HDF\r\n\x1a\n" for o in (0,512,1024,2048,4096)):
            raise MatlabMatError("MATLAB v7.3/HDF5")
        if len(raw)<128 or b"MATLAB" not in raw[:116]:
            raise MatlabMatError("Not a MATLAB Level-5 MAT file.")
        marker=raw[126:128]
        if marker==b"IM": self.endian="<"
        elif marker==b"MI": self.endian=">"
        else: raise MatlabMatError("MAT-file endian marker is invalid.")
        self.variables=self._scan_elements(Path(self.path).read_bytes()[128:])
        return self.variables

    @staticmethod
    def to_rows(var):
        dims=var.get("dims") or []
        vals=var.get("values")
        if vals is None:
            raise MatlabMatError("Selected variable cannot be flattened into the matrix editor.")
        if not dims: dims=[1,1]
        if len(dims)==1: dims=[dims[0],1]
        if len(dims)>2 and any(d != 1 for d in dims[2:]):
            raise MatlabMatError(f"{var['name']} is {dims}; only 1-D/2-D arrays are imported in v0.4.")
        rows=max(0,int(dims[0])); cols=max(1,int(dims[1]))
        out=[]
        # MATLAB storage is column-major.
        for r in range(rows):
            row=[]
            for c in range(cols):
                i=r + c*rows
                v=vals[i] if i < len(vals) else ""
                row.append(v)
            out.append(row)
        return out


def matlab_layout(var, is_hdf5, column_vectors=True):
    """Return logical row/column dimensions, optionally normalize numeric row vectors."""
    dims = list(var.get("dims") or [])
    if is_hdf5:
        if not var.get("simple", False):
            raise MatlabMatError("Nested objects must be imported individually.")
        if len(dims) == 2:
            dims.reverse()
    if len(dims) > 2 and any(d != 1 for d in dims[2:]):
        raise MatlabMatError(f"{var['name']}: only 1-D/2-D matrices are supported.")
    r, c = (dims + [1, 1])[:2]
    numeric = var.get("kind") != "char"
    if is_hdf5:
        import numpy as np  # available with h5py
        numeric = numeric and np.dtype(var["dtype"]).kind in "biufc"
    transpose_vector = bool(column_vectors and numeric and r == 1 and c > 1)
    return (c, 1, True) if transpose_vector else (r, c, False)


def matlab_variable_rows(path, var, is_hdf5, column_vectors=True):
    r, c, transposed = matlab_layout(var, is_hdf5, column_vectors)
    if not is_hdf5:
        vals = var["values"]
        if len(vals) != r*c:
            raise MatlabMatError(f"{var['name']}: data length does not match dimensions.")
        for i in range(r):
            yield [vals[i+j*r] for j in range(c)]
        return
    h5py = _try_import_h5py()
    if h5py is None:
        raise MatlabMatError("Optional h5py package is required for MATLAB v7.3.")
    with h5py.File(path, "r") as f:
        ds = f[var["name"]]
        if ds.ndim == 0:
            yield [_h5_decode_scalar(ds[()])]
        else:
            block = max(1, min(4096, 262144 // max(1, c)))
            for i in range(0, r, block):
                if ds.ndim == 1:
                    arr = ds[i:i+block].reshape(-1, 1)
                elif transposed:
                    arr = ds[i:i+block, :]
                else:
                    arr = ds[:, i:i+block].T
                for row in arr:
                    yield [_h5_decode_scalar(v) for v in row]


def matlab_combined_rows(path, variables, is_hdf5, column_vectors=True):
    """Horizontal concatenation by sample index; missing tails stay blank."""
    layouts = [matlab_layout(v, is_hdf5, column_vectors) for v in variables]
    headers = []
    for v, (_, c, _) in zip(variables, layouts):
        name = v["name"]
        headers.extend([name] if c == 1 else [f"{name}_{excel_col_name(j)}" for j in range(c)])
    if not headers:
        raise MatlabMatError("Selected variables have no columns.")
    streams = [matlab_variable_rows(path, v, is_hdf5, column_vectors) for v in variables]
    def combined():
        try:
            for parts in zip_longest(*streams, fillvalue=None):
                row = []
                for part, (_, c, _) in zip(parts, layouts):
                    row.extend(part if part is not None else [""]*c)
                yield row
        finally:
            for stream in streams:
                stream.close()
    return headers, combined(), [r for r, _, _ in layouts]


def matlab_timestamp_rows(path, variables, clocks, is_hdf5, normalize=True):
    from matlab_alignment import timestamp_join
    headers = ["Timestamp"]
    groups = []
    for v, clock in zip(variables, clocks):
        r,c,_ = matlab_layout(v,is_hdf5,normalize)
        tr,tc,_ = matlab_layout(clock,is_hdf5,True)
        if tc != 1 or tr != r or not r:
            raise MatlabMatError(f"{v['name']}: timebase must be a vector with {r} samples.")
        headers.extend([v['name']] if c==1 else [f"{v['name']}_{excel_col_name(j)}" for j in range(c)])
        groups.append((matlab_variable_rows(path,clock,is_hdf5,True),matlab_variable_rows(path,v,is_hdf5,normalize),c))
    return headers,timestamp_join(groups)


class CsvDatabase:
    """SQLite-backed working store. Only the current page is rendered in the GUI."""

    def __init__(self):
        self.db_path = None
        self.conn = None
        self.headers = []
        self.has_header = True
        self.source_path = None
        self.dense_keys = False

    def new_temp_db(self):
        self.close()
        self.dense_keys = True
        fd, path = tempfile.mkstemp(prefix="large_csv_editor_", suffix=".sqlite3")
        os.close(fd)
        self.db_path = path
        self.conn = sqlite3.connect(path, factory=WorkingConnection)

        def _sort_class(value):
            if value is None or str(value).strip() == "":
                return 2
            try:
                float(str(value).replace(",", ""))
                return 0
            except ValueError:
                return 1

        def _sort_num(value):
            try:
                return float(str(value).replace(",", ""))
            except (TypeError, ValueError):
                return 0.0

        def _sort_text(value):
            return "" if value is None else str(value).casefold()

        self.conn.create_function("csv_sort_class", 1, _sort_class)
        self.conn.create_function("csv_sort_num", 1, _sort_num)
        self.conn.create_function("csv_sort_text", 1, _sort_text)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA temp_store=FILE")
        self.conn.execute(
            """CREATE TABLE rows (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sort_key REAL NOT NULL,
                data TEXT NOT NULL
            )"""
        )
        self.conn.execute("CREATE INDEX idx_rows_sort ON rows(sort_key)")
        self.conn.commit()

    def close(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None
        if self.db_path:
            for suffix in ("", "-wal", "-shm"):
                try:
                    os.remove(self.db_path + suffix)
                except OSError:
                    pass
        self.db_path = None
        self.history = None

    def import_csv(self, path, has_header=True, progress=None):
        self.new_temp_db()
        self.source_path = str(path)
        self.has_header = bool(has_header)
        row_count = 0
        max_cols = 0

        with open(path, "r", encoding="utf-8-sig", newline="", errors="replace") as f:
            reader = csv.reader(f)
            try:
                first = next(reader)
            except StopIteration:
                first = []

            if self.has_header:
                self.headers = [str(x) if str(x) else excel_col_name(i) for i, x in enumerate(first)]
                max_cols = len(first)
            else:
                self.headers = [excel_col_name(i) for i in range(len(first))]
                if first:
                    self.conn.execute(
                        "INSERT INTO rows(sort_key, data) VALUES (?, ?)",
                        (0.0, json.dumps(first, ensure_ascii=False)),
                    )
                    row_count = 1
                    max_cols = len(first)

            batch = []
            sort_key = float(row_count)
            for row in reader:
                max_cols = max(max_cols, len(row))
                batch.append((sort_key, json.dumps(row, ensure_ascii=False)))
                sort_key += 1.0
                row_count += 1
                if len(batch) >= 5000:
                    self.conn.executemany("INSERT INTO rows(sort_key, data) VALUES (?, ?)", batch)
                    self.conn.commit()
                    batch.clear()
                    if progress:
                        progress(row_count)

            if batch:
                self.conn.executemany("INSERT INTO rows(sort_key, data) VALUES (?, ?)", batch)
                self.conn.commit()

        if max_cols > len(self.headers):
            for i in range(len(self.headers), max_cols):
                self.headers.append(excel_col_name(i))
        if not self.headers and max_cols:
            self.headers = [excel_col_name(i) for i in range(max_cols)]

        if progress:
            progress(row_count)
        return row_count

    def import_matrix_rows(self, rows, headers, source_path=None, progress=None):
        self.new_temp_db()
        self.source_path = str(source_path) if source_path else None
        self.has_header = True
        self.headers = [str(h) for h in headers]
        batch=[]
        count=0
        for row in rows:
            clean=[]
            for v in row:
                if isinstance(v, float):
                    clean.append(repr(v))
                else:
                    clean.append(str(v))
            batch.append((float(count), json.dumps(clean, ensure_ascii=False)))
            count += 1
            if len(batch) >= 5000:
                self.conn.executemany("INSERT INTO rows(sort_key, data) VALUES (?, ?)", batch)
                self.conn.commit(); batch.clear()
                if progress: progress(count)
        if batch:
            self.conn.executemany("INSERT INTO rows(sort_key, data) VALUES (?, ?)", batch)
            self.conn.commit()
        if progress: progress(count)
        return count

    def row_count(self):
        if not self.conn:
            return 0
        return int(self.conn.execute("SELECT COUNT(*) FROM rows").fetchone()[0])

    def fetch_page(self, offset, limit):
        if self.dense_keys:
            cur = self.conn.execute("SELECT id,sort_key,data FROM rows WHERE sort_key>=? ORDER BY sort_key,id LIMIT ?",(int(offset),int(limit)))
        else:
            cur = self.conn.execute("SELECT id,sort_key,data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?",(int(limit),int(offset)))
        out = []
        for rid, sort_key, data in cur:
            values = json.loads(data)
            if len(values) < len(self.headers):
                values.extend([""] * (len(self.headers) - len(values)))
            out.append((rid, sort_key, values))
        return out

    def get_row_by_display_index(self, index_zero_based):
        if index_zero_based < 0: return None
        if self.dense_keys:
            row=self.conn.execute("SELECT id,sort_key,data FROM rows WHERE sort_key=?",(int(index_zero_based),)).fetchone()
        else:
            row=self.conn.execute("SELECT id,sort_key,data FROM rows ORDER BY sort_key,id LIMIT 1 OFFSET ?",(int(index_zero_based),)).fetchone()
        if not row:
            return None
        rid, sort_key, data = row
        values = json.loads(data)
        if len(values) < len(self.headers):
            values.extend([""] * (len(self.headers) - len(values)))
        return rid, sort_key, values

    def get_rows_by_display_range(self, start, count):
        if count <= 0:
            return []
        if self.dense_keys:
            cur=self.conn.execute("SELECT id,sort_key,data FROM rows WHERE sort_key>=? ORDER BY sort_key,id LIMIT ?",(int(start),int(count)))
        else:
            cur=self.conn.execute("SELECT id,sort_key,data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?",(int(count),int(start)))
        result = []
        for rid, sk, data in cur:
            vals = json.loads(data)
            if len(vals) < len(self.headers):
                vals.extend([""] * (len(self.headers) - len(vals)))
            result.append((rid, sk, vals))
        return result

    def display_index_for_id(self, row_id):
        row = self.conn.execute("SELECT sort_key, id FROM rows WHERE id=?", (int(row_id),)).fetchone()
        if not row:
            return None
        sort_key, rid = row
        if self.dense_keys: return int(sort_key)
        count = self.conn.execute(
            "SELECT COUNT(*) FROM rows WHERE sort_key < ? OR (sort_key = ? AND id < ?)",
            (sort_key, sort_key, rid),
        ).fetchone()[0]
        return int(count)

    def ensure_dimensions(self, rows_needed, cols_needed):
        while len(self.headers) < cols_needed:
            self.headers.append(excel_col_name(len(self.headers)))
        current = self.row_count()
        if rows_needed > current:
            self.append_rows(rows_needed - current)

    def append_rows(self, count):
        if count <= 0:
            return
        last = self.conn.execute("SELECT sort_key FROM rows ORDER BY sort_key DESC, id DESC LIMIT 1").fetchone()
        start_key = float(last[0] + 1.0) if last else 0.0
        blank = json.dumps([""] * len(self.headers))
        self.conn.executemany("INSERT INTO rows(sort_key, data) VALUES (?, ?)", ((start_key+i,blank) for i in range(count)))
        self.conn.commit()

    def update_cell_by_display_index(self, row_idx, col_idx, value):
        row = self.get_row_by_display_index(row_idx)
        if not row:
            return
        rid, _, values = row
        if len(values) <= col_idx:
            values.extend([""] * (col_idx + 1 - len(values)))
        values[col_idx] = value
        self.conn.execute("UPDATE rows SET data=? WHERE id=?", (json.dumps(values, ensure_ascii=False), rid))
        self.conn.commit()

    def get_rect(self, r1, c1, r2, c2):
        rlo, rhi = sorted((r1, r2))
        clo, chi = sorted((c1, c2))
        rows = self.get_rows_by_display_range(rlo, rhi - rlo + 1)
        matrix = []
        for _, _, vals in rows:
            if len(vals) <= chi:
                vals.extend([""] * (chi + 1 - len(vals)))
            matrix.append(vals[clo : chi + 1])
        return matrix

    def set_rect(self, start_row, start_col, matrix):
        if not matrix:
            return
        width = max((len(r) for r in matrix), default=0)
        self.ensure_dimensions(start_row + len(matrix), start_col + width)
        rows = self.get_rows_by_display_range(start_row, len(matrix))
        batch = []
        for i, (rid, _, vals) in enumerate(rows):
            source = matrix[i]
            if len(vals) < len(self.headers):
                vals.extend([""] * (len(self.headers) - len(vals)))
            for j, value in enumerate(source):
                vals[start_col + j] = value
            batch.append((json.dumps(vals, ensure_ascii=False), rid))
        self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
        self.conn.commit()

    def append_row(self):
        last = self.conn.execute("SELECT sort_key FROM rows ORDER BY sort_key DESC, id DESC LIMIT 1").fetchone()
        sort_key = (last[0] + 1.0) if last else 0.0
        values = [""] * len(self.headers)
        cur = self.conn.execute(
            "INSERT INTO rows(sort_key, data) VALUES (?, ?)",
            (sort_key, json.dumps(values)),
        )
        self.conn.commit()
        return cur.lastrowid

    def insert_row_after_display_index(self, display_index):
        self.dense_keys = False
        row = self.get_row_by_display_index(display_index)
        if not row:
            rid = self.append_row()
            return self.display_index_for_id(rid)
        _, current_key, _ = row
        nxt = self.conn.execute(
            "SELECT sort_key FROM rows WHERE sort_key > ? ORDER BY sort_key, id LIMIT 1",
            (current_key,),
        ).fetchone()
        if nxt:
            next_key = float(nxt[0])
            new_key = (float(current_key) + next_key) / 2.0
            if abs(new_key - float(current_key)) < 1e-12:
                self.rebalance_sort_keys()
                return self.insert_row_after_display_index(display_index)
        else:
            new_key = float(current_key) + 1.0
        cur = self.conn.execute(
            "INSERT INTO rows(sort_key, data) VALUES (?, ?)",
            (new_key, json.dumps([""] * len(self.headers))),
        )
        self.conn.commit()
        return self.display_index_for_id(cur.lastrowid)

    def insert_row_snapshot_at(self, display_index, values):
        self.dense_keys = False
        total = self.row_count()
        if total == 0 or display_index >= total:
            rid = self.append_row()
            self.set_rect(self.row_count() - 1, 0, [values])
            return self.row_count() - 1
        if display_index <= 0:
            first = self.get_row_by_display_index(0)
            new_key = float(first[1]) - 1.0
        else:
            prev = self.get_row_by_display_index(display_index - 1)
            curr = self.get_row_by_display_index(display_index)
            new_key = (float(prev[1]) + float(curr[1])) / 2.0
            if abs(new_key - float(prev[1])) < 1e-12:
                self.rebalance_sort_keys()
                return self.insert_row_snapshot_at(display_index, values)
        cur = self.conn.execute(
            "INSERT INTO rows(sort_key, data) VALUES (?, ?)",
            (new_key, json.dumps(values, ensure_ascii=False)),
        )
        self.conn.commit()
        return self.display_index_for_id(cur.lastrowid)

    def delete_row_by_display_index(self, display_index):
        self.dense_keys = False
        row = self.get_row_by_display_index(display_index)
        if not row:
            return None
        rid, _, values = row
        self.conn.execute("DELETE FROM rows WHERE id=?", (rid,))
        self.conn.commit()
        return values

    def rebalance_sort_keys(self):
        self.conn.execute("DROP TABLE IF EXISTS temp.rank_map")
        self.conn.execute("CREATE TEMP TABLE rank_map(id INTEGER PRIMARY KEY, rank INTEGER)")
        self.conn.execute("INSERT INTO rank_map SELECT id, ROW_NUMBER() OVER (ORDER BY sort_key,id)-1 FROM rows")
        self.conn.execute("UPDATE rows SET sort_key=(SELECT rank FROM rank_map WHERE rank_map.id=rows.id) WHERE sort_key != (SELECT rank FROM rank_map WHERE rank_map.id=rows.id)")
        self.conn.execute("DROP TABLE rank_map")
        self.dense_keys = True
        self.conn.commit()

    def add_column(self, name=None):
        idx = len(self.headers)
        self.headers.append((name or "").strip() or excel_col_name(idx))
        return idx

    def rename_column(self, col_index, name):
        if 0 <= col_index < len(self.headers) and name.strip():
            self.headers[col_index] = name.strip()

    def delete_column(self, col_index, progress=None):
        if not (0 <= col_index < len(self.headers)):
            return
        cur = self.conn.execute("SELECT id, data FROM rows ORDER BY id")
        batch = []
        done = 0
        for rid, data in cur:
            values = json.loads(data)
            if col_index < len(values):
                values.pop(col_index)
                batch.append((json.dumps(values, ensure_ascii=False), rid))
            done += 1
            if len(batch) >= 5000:
                self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
                self.conn.commit()
                batch.clear()
                if progress:
                    progress(done)
        if batch:
            self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
            self.conn.commit()
        self.headers.pop(col_index)
        if progress:
            progress(done)

    def insert_column(self, col_index, name=None, progress=None):
        col_index = max(0, min(int(col_index), len(self.headers)))
        cur = self.conn.execute("SELECT id, data FROM rows ORDER BY id")
        batch = []
        done = 0
        for rid, data in cur:
            values = json.loads(data)
            if len(values) < len(self.headers):
                values.extend([""] * (len(self.headers) - len(values)))
            values.insert(col_index, "")
            batch.append((json.dumps(values, ensure_ascii=False), rid))
            done += 1
            if len(batch) >= 5000:
                self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
                self.conn.commit()
                batch.clear()
                if progress:
                    progress(done)
        if batch:
            self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
            self.conn.commit()
        label = (name or "").strip() or excel_col_name(col_index)
        self.headers.insert(col_index, label)
        if progress:
            progress(done)
        return col_index

    def rewrite_formulas(self, axis, index, operation, progress=None, capture=False, count=1):
        """Rewrite formula references after a structural edit.

        Returns (changes, changed_formula_count). changes is a list of
        (row_id, before_json, after_json), or None when the capture limit was
        exceeded. Formula rewriting still completes in that case.
        """
        cur = self.conn.execute("SELECT id, data FROM rows WHERE data LIKE '%=%' ORDER BY id")
        batch = []
        captured = [] if capture else None
        capture_ok = bool(capture)
        changed_formulas = 0
        scanned = 0
        for rid, data in cur:
            scanned += 1
            values = json.loads(data)
            changed = False
            for i, value in enumerate(values):
                if isinstance(value, str) and value.startswith("="):
                    new_value = structural_adjust_formula(value, axis, int(index), operation, count)
                    if new_value != value:
                        values[i] = new_value
                        changed = True
                        changed_formulas += 1
            if changed:
                new_data = json.dumps(values, ensure_ascii=False)
                batch.append((new_data, rid))
                if capture_ok:
                    captured.append((rid, data, new_data))
                    if len(captured) > UNDO_STRUCT_CHANGE_LIMIT:
                        captured = None
                        capture_ok = False
            if len(batch) >= 3000:
                self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
                self.conn.commit()
                batch.clear()
                if progress:
                    progress(scanned, changed_formulas)
        if batch:
            self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
            self.conn.commit()
        if progress:
            progress(scanned, changed_formulas)
        return captured, changed_formulas

    def restore_row_data_changes(self, changes, use_after=False):
        if not changes:
            return
        idx = 2 if use_after else 1
        batch = [(item[idx], item[0]) for item in changes]
        self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
        self.conn.commit()

    def _filter_clause(self, spec):
        if not spec:
            return "1", []
        col = max(0, int(spec.get("col", 0)))
        op = spec.get("op", "contains")
        value = str(spec.get("value", ""))
        match_case = bool(spec.get("case", False))
        expr = f"COALESCE(CAST(json_extract(data, '$[{col}]') AS TEXT), '')"
        cmp_expr = expr if match_case else f"lower({expr})"
        cmp_value = value if match_case else value.lower()
        if op == "equals":
            return f"{cmp_expr} = ?", [cmp_value]
        if op == "starts":
            return f"substr({cmp_expr}, 1, length(?)) = ?", [cmp_value, cmp_value]
        if op == "ends":
            return f"substr({cmp_expr}, -length(?)) = ?", [cmp_value, cmp_value]
        if op == "not_empty":
            return f"length(trim({expr})) > 0", []
        if op == "empty":
            return f"length(trim({expr})) = 0", []
        return f"instr({cmp_expr}, ?) > 0", [cmp_value]

    def filtered_row_count(self, spec):
        where, params = self._filter_clause(spec)
        return int(self.conn.execute(f"SELECT COUNT(*) FROM rows WHERE {where}", params).fetchone()[0])

    def fetch_filtered_page(self, offset, limit, spec):
        where, params = self._filter_clause(spec)
        cur = self.conn.execute(
            f"SELECT id, sort_key, data FROM rows WHERE {where} ORDER BY sort_key, id LIMIT ? OFFSET ?",
            params + [int(limit), int(offset)],
        )
        result = []
        for rid, sk, data in cur:
            vals = json.loads(data)
            if len(vals) < len(self.headers):
                vals.extend([""] * (len(self.headers) - len(vals)))
            result.append((rid, sk, vals, int(round(sk))))
        return result

    def filtered_view_position_for_base_index(self, base_index, spec):
        row = self.get_row_by_display_index(base_index)
        if not row:
            return None
        rid, sk, vals = row
        where, params = self._filter_clause(spec)
        matches = self.conn.execute(
            f"SELECT 1 FROM rows WHERE id=? AND {where}", [rid] + params
        ).fetchone()
        if not matches:
            return None
        count = self.conn.execute(
            f"SELECT COUNT(*) FROM rows WHERE {where} AND (sort_key < ? OR (sort_key = ? AND id < ?))",
            params + [sk, sk, rid],
        ).fetchone()[0]
        return int(count)

    def filtered_base_index_at_view_position(self, view_index, spec):
        where, params = self._filter_clause(spec)
        row = self.conn.execute(
            f"SELECT sort_key FROM rows WHERE {where} ORDER BY sort_key, id LIMIT 1 OFFSET ?",
            params + [int(view_index)],
        ).fetchone()
        return None if row is None else int(round(row[0]))

    def sort_by_column(self, col_index, descending=False):
        self.dense_keys = False
        col_index = max(0, min(int(col_index), max(0, len(self.headers) - 1)))
        direction = "DESC" if descending else "ASC"
        expr = f"json_extract(data, '$[{col_index}]')"
        self.conn.execute("DROP TABLE IF EXISTS temp.csv_sort_order")
        self.conn.execute("CREATE TEMP TABLE csv_sort_order(id INTEGER PRIMARY KEY, new_key REAL NOT NULL)")
        self.conn.execute(
            f"""INSERT INTO csv_sort_order(id, new_key)
                SELECT id,
                       ROW_NUMBER() OVER (
                           ORDER BY csv_sort_class({expr}) ASC,
                                    CASE WHEN csv_sort_class({expr})=0 THEN csv_sort_num({expr}) END {direction},
                                    CASE WHEN csv_sort_class({expr})=1 THEN csv_sort_text({expr}) END {direction},
                                    id ASC
                       ) - 1
                FROM rows"""
        )
        self.conn.execute(
            "UPDATE rows SET sort_key=(SELECT new_key FROM csv_sort_order WHERE csv_sort_order.id=rows.id)"
        )
        self.conn.execute("DROP TABLE csv_sort_order")
        self.dense_keys = True
        self.conn.commit()

    @staticmethod
    def _like_pattern(term):
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"%{escaped}%"

    @staticmethod
    def _cell_contains(value, term, match_case=False, whole_cell=False):
        text = "" if value is None else str(value)
        if not match_case:
            text = text.casefold()
            term = term.casefold()
        return text == term if whole_cell else term in text

    def find_next(self, term, start_row=0, start_col=-1, match_case=False, whole_cell=False):
        if not term or self.row_count() == 0:
            return None
        pattern = self._like_pattern(term)
        start_row = max(0, min(self.row_count() - 1, int(start_row)))

        def scan(sql, params, first_row_limit=None):
            first = True
            for sk, data in self.conn.execute(sql, params):
                vals = json.loads(data)
                begin = (start_col + 1) if first and first_row_limit else 0
                for col in range(max(0, begin), len(self.headers)):
                    value = vals[col] if col < len(vals) else ""
                    if self._cell_contains(value, term, match_case, whole_cell):
                        return int(round(sk)), col
                first = False
            return None

        found = scan(
            "SELECT sort_key,data FROM rows WHERE sort_key>=? AND data LIKE ? ESCAPE '\\' ORDER BY sort_key,id",
            [float(start_row), pattern],
            True,
        )
        if found:
            return found
        # Wrap to the beginning. The start row is included so columns before the
        # starting cell can be found on wrap.
        for sk, data in self.conn.execute(
            "SELECT sort_key,data FROM rows WHERE sort_key<=? AND data LIKE ? ESCAPE '\\' ORDER BY sort_key,id",
            [float(start_row), pattern],
        ):
            vals = json.loads(data)
            limit = start_col if int(round(sk)) == start_row else len(self.headers) - 1
            for col in range(0, min(limit + 1, len(self.headers))):
                value = vals[col] if col < len(vals) else ""
                if self._cell_contains(value, term, match_case, whole_cell):
                    return int(round(sk)), col
        return None

    def replace_all(self, term, replacement, match_case=False, whole_cell=False, progress=None):
        if not term:
            return 0, []
        pattern = self._like_pattern(term)
        cur = self.conn.execute(
            "SELECT id,data FROM rows WHERE data LIKE ? ESCAPE '\\' ORDER BY id", [pattern]
        )
        changes = None
        capture_ok = False
        changed_cells = 0
        scanned = 0
        batch = []
        regex = None if match_case else re.compile(re.escape(term), re.IGNORECASE)
        for rid, data in cur:
            scanned += 1
            vals = json.loads(data)
            changed = False
            for i, value in enumerate(vals):
                text = "" if value is None else str(value)
                if not self._cell_contains(text, term, match_case, whole_cell):
                    continue
                if whole_cell:
                    new_value = replacement
                elif match_case:
                    new_value = text.replace(term, replacement)
                else:
                    new_value = regex.sub(lambda _m: replacement, text)
                if new_value != text:
                    vals[i] = new_value
                    changed = True
                    changed_cells += 1
            if changed:
                new_data = json.dumps(vals, ensure_ascii=False)
                batch.append((new_data, rid))
                if capture_ok:
                    changes.append((rid, data, new_data))
                    if len(changes) > UNDO_STRUCT_CHANGE_LIMIT:
                        changes = None
                        capture_ok = False
            if len(batch) >= 3000:
                self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
                self.conn.commit()
                batch.clear()
                if progress:
                    progress(scanned, changed_cells)
        if batch:
            self.conn.executemany("UPDATE rows SET data=? WHERE id=?", batch)
            self.conn.commit()
        if progress:
            progress(scanned, changed_cells)
        return changed_cells, changes

    def save_csv(self, path, progress=None):
        written = 0
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            if self.has_header:
                writer.writerow(self.headers)
            cur = self.conn.execute("SELECT data FROM rows ORDER BY sort_key, id")
            pulse = 0
            for (data,) in cur:
                row = json.loads(data)
                if len(row) < len(self.headers):
                    row.extend([""] * (len(self.headers) - len(row)))
                elif len(row) > len(self.headers):
                    row = row[: len(self.headers)]
                writer.writerow(row)
                written += 1
                pulse += 1
                if pulse >= 5000:
                    pulse = 0
                    if progress:
                        progress(written)
        if progress:
            progress(written)
        self.source_path = str(path)
        return written


class SpreadsheetCanvas(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.canvas = tk.Canvas(self, highlightthickness=0, background="white")
        self.xbar = ttk.Scrollbar(self, orient="horizontal", command=self.on_xscroll)
        self.ybar = ttk.Scrollbar(self, orient="vertical", command=self.on_yscroll)
        self.canvas.configure(xscrollcommand=self.on_xview_changed, yscrollcommand=self.on_yview_changed)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.ybar.grid(row=0, column=1, sticky="ns")
        self.xbar.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<Button-3>", self.on_context_menu)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<Double-1>", self.on_double_click)
        self.canvas.bind("<MouseWheel>", self.on_mousewheel)
        self.canvas.bind("<Shift-MouseWheel>", self.on_shift_mousewheel)
        self.canvas.bind("<Configure>", self.on_resize)
        self.canvas.bind("<Button-4>", lambda e: self.scroll_virtual(-3) if self.app.virtual_mode else self.on_yscroll("scroll",-3,"units"))
        self.canvas.bind("<Button-5>", lambda e: self.scroll_virtual(3) if self.app.virtual_mode else self.on_yscroll("scroll",3,"units"))
        self._resize_job = None
        self._scroll_job = None
        self._pending_offset = None

    def destroy(self):
        for attr in ("_resize_job", "_scroll_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        super().destroy()

    def on_xview_changed(self, first, last):
        self.xbar.set(first, last)
        if not self.app.virtual_mode: self.after_idle(self.redraw_overlays)

    def on_yview_changed(self, first, last):
        if self.app.virtual_mode: self.update_virtual_bar()
        else:
            self.ybar.set(first, last)
            self.after_idle(self.redraw_overlays)

    def on_xscroll(self, *args):
        if self.app.cell_editor is not None: return
        self.canvas.xview(*args)
        self.render() if self.app.virtual_mode else self.redraw_overlays()

    def on_yscroll(self, *args):
        if self.app.cell_editor is not None: return
        if self.app.virtual_mode:
            if args[0] == "moveto":
                self.queue_offset(int(float(args[1])*self.app._view_total))
            elif args[0] == "scroll":
                self.scroll_virtual(int(args[1])*(self.app.page_size if args[2]=="pages" else 1))
            return
        self.canvas.yview(*args)
        self.redraw_overlays()

    def on_resize(self, event):
        if not self.app.virtual_mode:
            self.redraw_overlays(); return
        if self._resize_job is not None: self.after_cancel(self._resize_job)
        self._resize_job = self.after(80,self.resize_virtual)

    def resize_virtual(self):
        self._resize_job = None
        if self.app.virtual_mode and self.app.db.conn and self.app.cell_editor is None:
            self.app.refresh_page()

    def update_virtual_bar(self):
        total = getattr(self.app,"_view_total",0)
        if not total: self.ybar.set(0,1); return
        self.ybar.set(self.app.page_offset/total,min(1,(self.app.page_offset+len(self.app.page_rows))/total))

    def queue_offset(self, offset):
        if self.app.cell_editor is not None or not self.app.db.conn: return
        self._pending_offset = max(0,min(offset,max(0,self.app._view_total-self.app.page_size)))
        if self._scroll_job is None: self._scroll_job=self.after(25,self.flush_offset)

    def flush_offset(self):
        self._scroll_job=None
        offset=self._pending_offset; self._pending_offset=None
        if self.app.virtual_mode and offset is not None and self.app.cell_editor is None:
            self.app.page_offset=offset
            self.app.refresh_page()

    def scroll_virtual(self, delta):
        self.queue_offset((self._pending_offset if self._pending_offset is not None else self.app.page_offset)+delta)

    def visible_columns(self):
        if not self.app.virtual_mode: return range(len(self.app.db.headers))
        left=self.canvas.canvasx(0); right=left+self.canvas.winfo_width()
        result=[]; x=ROW_HEADER_WIDTH
        for i in range(len(self.app.db.headers)):
            w=self.app.column_width(i)
            if i<self.app.freeze_cols or (x+w>left and x<right): result.append(i)
            x+=w
        return result

    def dimensions(self):
        rows = len(self.app.page_rows)
        return ROW_HEADER_WIDTH + self.app.total_columns_width(), HEADER_HEIGHT + rows * ROW_HEIGHT

    def render(self):
        c = self.canvas
        if self.app.cell_editor is not None: return
        c.delete("all")
        width, height = self.dimensions()
        c.configure(scrollregion=(0, 0, max(width, c.winfo_width()), max(height, c.winfo_height())))

        if self.app.virtual_mode: c.yview_moveto(0)
        columns=self.visible_columns()
        # Base cells. Headers/row numbers are redrawn as frozen overlays.
        for local_row, (_, _, vals, base_row) in enumerate(self.app.page_rows):
            y1 = HEADER_HEIGHT + local_row * ROW_HEIGHT
            y2 = y1 + ROW_HEIGHT
            for col in columns:
                x1 = self.app.column_left(col)
                x2 = x1 + self.app.column_width(col)
                c.create_rectangle(x1, y1, x2, y2, fill="white", outline="#e0e0e0")
                raw = vals[col] if col < len(vals) else ""
                shown = self.app.display_value(raw, base_row, col)
                text = str(shown).replace("\n", " ↵ ")
                if len(text) > 100:
                    text = text[:97] + "..."
                c.create_text(x1 + 4, (y1 + y2) / 2, text=text, anchor="w", font=("Segoe UI", 9))

        self.redraw_overlays()

    def redraw_overlays(self):
        if not self.canvas.winfo_exists():
            return
        self.draw_frozen_overlay()
        self.draw_selection()

    def draw_frozen_overlay(self):
        c = self.canvas
        c.delete("frozen")
        left = c.canvasx(0)
        top = c.canvasy(0)
        frozen_n = min(self.app.freeze_cols, len(self.app.db.headers))

        # Frozen top header row. Non-frozen headers move horizontally; frozen
        # headers are anchored to the left pane.
        for col in self.visible_columns():
            header = self.app.db.headers[col]
            if col < frozen_n:
                x1 = left + ROW_HEADER_WIDTH + self.app.frozen_offset(col)
            else:
                x1 = self.app.column_left(col)
            x2 = x1 + self.app.column_width(col)
            c.create_rectangle(x1, top, x2, top + HEADER_HEIGHT, fill="#ececec", outline="#bdbdbd", tags="frozen")
            label = f"{excel_col_name(col)}  {header}"
            c.create_text(x1 + 5, top + HEADER_HEIGHT / 2, text=label, anchor="w", font=("Segoe UI", 9, "bold"), tags="frozen")

        # Frozen row-number gutter and corner.
        for local_row, (_, _, _, base_row) in enumerate(self.app.page_rows):
            y1 = HEADER_HEIGHT + local_row * ROW_HEIGHT
            y2 = y1 + ROW_HEIGHT
            c.create_rectangle(left, y1, left + ROW_HEADER_WIDTH, y2, fill="#f4f4f4", outline="#d0d0d0", tags="frozen")
            c.create_text(left + ROW_HEADER_WIDTH - 7, (y1 + y2) / 2, text=f"{base_row + 1:,}", anchor="e", font=("Segoe UI", 9), tags="frozen")

        c.create_rectangle(left, top, left + ROW_HEADER_WIDTH, top + HEADER_HEIGHT, fill="#ececec", outline="#bdbdbd", tags="frozen")

        # Frozen data columns are duplicated over the scrolling sheet.
        for col in range(frozen_n):
            x1 = left + ROW_HEADER_WIDTH + self.app.frozen_offset(col)
            x2 = x1 + self.app.column_width(col)
            for local_row, (_, _, vals, base_row) in enumerate(self.app.page_rows):
                y1 = HEADER_HEIGHT + local_row * ROW_HEIGHT
                y2 = y1 + ROW_HEIGHT
                c.create_rectangle(x1, y1, x2, y2, fill="white", outline="#e0e0e0", tags="frozen")
                raw = vals[col] if col < len(vals) else ""
                shown = self.app.display_value(raw, base_row, col)
                text = str(shown).replace("\n", " ↵ ")
                if len(text) > 100:
                    text = text[:97] + "..."
                c.create_text(x1 + 4, (y1 + y2) / 2, text=text, anchor="w", font=("Segoe UI", 9), tags="frozen")

    def _local_row_from_event(self, event):
        if event.y < HEADER_HEIGHT:
            return -1
        world_y = self.canvas.canvasy(event.y)
        local = int((world_y - HEADER_HEIGHT) // ROW_HEIGHT)
        if local < 0 or local >= len(self.app.page_rows):
            return None
        return local

    def coords_to_cell(self, event, allow_header=False):
        local = self._local_row_from_event(event)
        row = -1 if local == -1 else (None if local is None else self.app.page_rows[local][3])
        if row is None:
            return None

        frozen_width = self.app.frozen_columns_width()
        if event.x < ROW_HEADER_WIDTH:
            col = -1
        elif self.app.freeze_cols and event.x < ROW_HEADER_WIDTH + frozen_width:
            rel = event.x - ROW_HEADER_WIDTH
            col = self.app.column_from_frozen_x(rel)
        else:
            world_x = self.canvas.canvasx(event.x)
            col = self.app.column_from_world_x(world_x)

        if col is None or col >= len(self.app.db.headers):
            return None
        if not allow_header and (row < 0 or col < 0):
            return None
        return row, col

    def select_header(self, axis, target, extend=False):
        app = self.app
        if not app.db.conn or not app.db.headers or not app.db.row_count():
            return
        if app.filter_spec:
            # Filtered views only support single-cell selection.
            row = target if axis == "row" else (app.page_rows[0][3] if app.page_rows else None)
            col = target if axis == "col" else 0
            app.active_row, app.active_col = row, col
            app.sel_anchor = app.sel_end = (row, col) if row is not None else None
        else:
            anchor = app.sel_anchor
            if axis == "row":
                first = anchor[0] if extend and anchor else target
                app.sel_anchor = (first, 0)
                app.sel_end = (target, len(app.db.headers)-1)
                app.active_row, app.active_col = target, 0
            else:
                first = anchor[1] if extend and anchor else target
                app.sel_anchor = (0, first)
                app.sel_end = (app.db.row_count()-1, target)
                app.active_row = app.page_rows[0][3] if app.page_rows else 0
                app.active_col = target
        app.update_formula_bar()
        self.draw_selection()
        self.canvas.focus_set()

    def on_click(self, event):
        self._header_drag = None
        pos = self.coords_to_cell(event, allow_header=True)
        if pos is None:
            return
        row, col = pos
        app = self.app
        extend = bool(event.state & 0x0001) and not app.filter_spec
        if row == -1 and col == -1:
            app.select_all_cells()
        elif row == -1 and col >= 0:
            self._header_drag = "col"
            self.select_header("col", col, extend)
        elif col == -1 and row >= 0:
            self._header_drag = "row"
            self.select_header("row", row, extend)
        elif row >= 0 and col >= 0:
            if not extend or app.sel_anchor is None:
                app.sel_anchor = (row, col)
            app.sel_end = (row, col)
            app.active_row, app.active_col = row, col
            app.update_formula_bar()
            self.draw_selection()
            self.canvas.focus_set()

    def on_context_menu(self, event):
        # Resolve the clicked cell through the same frozen/virtual coordinate
        # mapping as left-click. Never apply edits to a stale selection.
        app = self.app
        if not app.db.conn or app.cell_editor is not None:
            return "break"
        pos = self.coords_to_cell(event, allow_header=True)
        if pos is None or pos == (-1, -1):
            return "break"
        row, col = pos
        rect = app.normalized_selection()
        keep = rect is not None and (row < 0 or rect[0] <= row <= rect[2]) and (col < 0 or rect[1] <= col <= rect[3])
        if not keep:
            app.active_row = row if row >= 0 else (app.page_rows[0][3] if app.page_rows else None)
            app.active_col = max(0, col)
            app.sel_anchor = app.sel_end = (
                (app.active_row, app.active_col)
                if app.active_row is not None and app.db.headers else None
            )
        rect = app.normalized_selection()
        app.update_formula_bar()
        self.draw_selection()
        self.canvas.focus_set()
        previous = getattr(self, "_context_menu", None)
        if previous is not None:
            previous.destroy()
        menu = self._context_menu = tk.Menu(self.canvas, tearoff=False)
        state = "disabled" if app.filter_spec else "normal"
        if row >= 0:
            lo, hi = (rect[0], rect[2]) if rect else (row, row)
            n = hi - lo + 1
            if n == 1:
                labels = (f"Insert row above {lo+1:,}", f"Insert row below {hi+1:,}", f"Delete row {lo+1:,}")
            else:
                labels = (f"Insert {n:,} rows above {lo+1:,}", f"Insert {n:,} rows below {hi+1:,}", f"Delete rows {lo+1:,}–{hi+1:,}")
            for label, index, op in zip(labels, (lo, hi+1, lo), ("insert","insert","delete")):
                menu.add_command(label=label, state=state,
                    command=lambda i=index,o=op,k=n: app.edit_structure_span("row", i, k, o))
            menu.add_command(label="Insert N rows above…",state=state,command=lambda i=lo:app.insert_quantity("row",True,i))
            menu.add_command(label="Insert N rows below…",state=state,command=lambda i=hi+1:app.insert_quantity("row",False,i))
        if row >= 0 and col >= 0:
            menu.add_separator()
        if col >= 0:
            lo, hi = (rect[1], rect[3]) if rect else (col,col)
            n = hi-lo+1
            a,b = excel_col_name(lo),excel_col_name(hi)
            if n == 1:
                labels = (f"Insert column left of {a}", f"Insert column right of {b}", f"Delete column {a}")
            else:
                labels = (f"Insert {n:,} columns left of {a}", f"Insert {n:,} columns right of {b}", f"Delete columns {a}–{b}")
            for label,index,op in zip(labels,(lo,hi+1,lo),("insert","insert","delete")):
                menu.add_command(label=label,state=state,
                    command=lambda i=index,o=op,k=n: app.edit_structure_span("col",i,k,o))
            menu.add_command(label="Insert N columns left…",state=state,command=lambda i=lo:app.insert_quantity("col",True,i))
            menu.add_command(label="Insert N columns right…",state=state,command=lambda i=hi+1:app.insert_quantity("col",False,i))
        if app.filter_spec:
            menu.add_separator()
            menu.add_command(label="Clear filter to enable structural edits",
                             command=app.clear_filter)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def on_drag(self, event):
        if self.app.filter_spec:
            return
        axis = getattr(self, "_header_drag", None)
        pos = self.coords_to_cell(event, allow_header=bool(axis))
        if pos is None or self.app.sel_anchor is None:
            return
        row, col = pos
        if axis:
            target = row if axis == "row" else col
            if target >= 0:
                self.select_header(axis, target, extend=True)
            return
        self.app.active_row, self.app.active_col = row, col
        self.app.sel_end = (row, col)
        self.app.update_formula_bar()
        self.draw_selection()

    def on_double_click(self, event):
        pos = self.coords_to_cell(event, allow_header=True)
        if pos is None:
            return
        row, col = pos
        if row == -1 and col >= 0:
            self.app.rename_column(col)
            return
        if row >= 0 and col >= 0:
            self.app.active_row, self.app.active_col = row, col
            self.app.sel_anchor = (row, col)
            self.app.sel_end = (row, col)
            self.app.begin_cell_edit()

    def visual_column_left(self, col):
        if col < self.app.freeze_cols:
            return self.canvas.canvasx(0) + ROW_HEADER_WIDTH + self.app.frozen_offset(col)
        return self.app.column_left(col)

    def _visible_local_for_base_row(self, base_row):
        for local, item in enumerate(self.app.page_rows):
            if item[3] == base_row:
                return local
        return None

    def draw_selection(self):
        c = self.canvas
        c.delete("selection")
        if self.app.sel_anchor is None or self.app.sel_end is None or not self.app.page_rows:
            return

        if self.app.filter_spec:
            rlo = rhi = self.app.active_row
            clo = chi = self.app.active_col
            local_lo = local_hi = self._visible_local_for_base_row(self.app.active_row)
            if local_lo is None:
                return
        else:
            r1, c1 = self.app.sel_anchor
            r2, c2 = self.app.sel_end
            rlo, rhi = sorted((r1, r2))
            clo, chi = sorted((c1, c2))
            visible = [(i, item[3]) for i, item in enumerate(self.app.page_rows) if rlo <= item[3] <= rhi]
            if not visible:
                return
            local_lo, local_hi = visible[0][0], visible[-1][0]

        y1 = HEADER_HEIGHT + local_lo * ROW_HEIGHT
        y2 = HEADER_HEIGHT + (local_hi + 1) * ROW_HEIGHT
        freeze = min(self.app.freeze_cols, len(self.app.db.headers))

        def rect_for_cols(a, b):
            if a > b:
                return
            x1 = self.visual_column_left(a)
            x2 = self.visual_column_left(b) + self.app.column_width(b)
            c.create_rectangle(x1, y1, x2, y2, outline="#0078d7", width=2, tags="selection")

        if clo < freeze <= chi:
            rect_for_cols(clo, freeze - 1)
            rect_for_cols(freeze, chi)
        else:
            rect_for_cols(clo, chi)

        local_active = self._visible_local_for_base_row(self.app.active_row)
        if local_active is not None:
            ax1 = self.visual_column_left(self.app.active_col)
            ax2 = ax1 + self.app.column_width(self.app.active_col)
            ay1 = HEADER_HEIGHT + local_active * ROW_HEIGHT
            ay2 = ay1 + ROW_HEIGHT
            c.create_rectangle(ax1 + 2, ay1 + 2, ax2 - 2, ay2 - 2, outline="#004c8c", width=1, tags="selection")

    def cell_bbox(self, global_row, col):
        local = self._visible_local_for_base_row(global_row)
        if local is None:
            return None
        x1 = self.visual_column_left(col)
        y1 = HEADER_HEIGHT + local * ROW_HEIGHT
        return x1, y1, self.app.column_width(col), ROW_HEIGHT

    def see_cell(self, global_row, col):
        self.update_idletasks()
        bbox = self.cell_bbox(global_row, col)
        if not bbox:
            return
        x, y, w, h = bbox
        total_w, total_h = self.dimensions()
        view_w = max(1, self.canvas.winfo_width())
        view_h = max(1, self.canvas.winfo_height())
        top = self.canvas.canvasy(0) + HEADER_HEIGHT
        bottom = self.canvas.canvasy(view_h)

        if col >= self.app.freeze_cols:
            left_screen_x = ROW_HEADER_WIDTH + self.app.frozen_columns_width()
            left = self.canvas.canvasx(left_screen_x)
            right = self.canvas.canvasx(view_w)
            if x < left:
                target = max(0, self.app.column_left(col) - left_screen_x)
                self.canvas.xview_moveto(target / max(total_w, 1))
            elif x + w > right:
                target = max(0, x + w - view_w)
                self.canvas.xview_moveto(target / max(total_w, 1))

        if self.app.virtual_mode:
            self.render()
            return
        if y < top:
            target = max(0, y - HEADER_HEIGHT)
            self.canvas.yview_moveto(target / max(total_h, 1))
        elif y + h > bottom:
            target = max(0, y + h - view_h)
            self.canvas.yview_moveto(target / max(total_h, 1))
        self.redraw_overlays()

    def on_mousewheel(self, event):
        if self.app.virtual_mode:
            self.scroll_virtual(int(-3 * (event.delta / 120)) or (-1 if event.delta>0 else 1))
            return "break"
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        self.redraw_overlays()
        return "break"

    def on_shift_mousewheel(self, event):
        self.on_xscroll("scroll",int(-1 * (event.delta / 120)), "units")
        return "break"


class CsvEditorApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1450x850")
        self.minsize(980, 620)

        self.db = CsvDatabase()
        self.formula_engine = SafeArithmetic()
        self.virtual_mode = True
        self.page_size = PAGE_SIZE_DEFAULT
        self.page_offset = 0
        self._view_total = 0
        self.page_rows = []
        self.col_widths = []
        self.freeze_cols = 0
        self.filter_spec = None
        self.find_state = {"term": "", "replacement": "", "case": False, "whole": False}

        self.active_row = None
        self.active_col = 0
        self.sel_anchor = None
        self.sel_end = None
        self.dragging = False
        self.cell_editor = None

        self.modified = False
        self.undo_stack = []
        self.redo_stack = []
        self.internal_clipboard_source = None

        self.has_header_var = tk.BooleanVar(value=True)
        self.show_formula_values_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Open a CSV to begin.")
        self.page_var = tk.StringVar(value="")
        self.formula_var = tk.StringVar(value="")
        self.cell_var = tk.StringVar(value="")

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        if len(sys.argv) > 1 and Path(sys.argv[1]).exists():
            self.after(150, lambda: self.load_path(sys.argv[1]))

    def _build_ui(self):
        from engineering import open_analysis
        from rainflow_tool import open_rainflow
        from fatigue_plus import open_durability
        menu = tk.Menu(self)
        self.config(menu=menu)
        def group(name, entries):
            m = tk.Menu(menu, tearoff=False)
            menu.add_cascade(label=name, menu=m)
            for label, action in entries:
                if label == "-": m.add_separator()
                else: m.add_command(label=label, command=action)
            return m
        filemenu = group("File", [("Open CSV…", self.open_csv), ("Import MATLAB…", self.open_matlab), ("Save", self.save_csv), ("Save As…", self.save_as), ("-", None), ("Exit", self.on_close)])
        filemenu.insert_checkbutton(2, label="First CSV row is header", variable=self.has_header_var)
        group("Edit", [("Undo",self.undo),("Redo",self.redo),("-",None),("Cut",self.cut_selection),("Copy",self.copy_selection),("Paste",self.paste_selection),("Clear cells",self.clear_selection),("Fill down",self.fill_down),("Fill right",self.fill_right),("Find / Replace…",self.find_replace_dialog)])
        group("Insert / Delete", [("Add row",self.add_row),("Delete row",self.delete_row),("Add column",self.add_column),("Delete column",self.delete_column),("Insert N rows above…",lambda:self.insert_quantity("row",True)),("Insert N rows below…",lambda:self.insert_quantity("row",False)),("Insert N columns left…",lambda:self.insert_quantity("col",True)),("Insert N columns right…",lambda:self.insert_quantity("col",False))])
        group("Data", [("Filter…",self.filter_dialog),("Clear filter",self.clear_filter),("Sort ascending",lambda:self.sort_active_column(False)),("Sort descending",lambda:self.sort_active_column(True))])
        view = group("View", [("Go to cell…",self.goto_cell_dialog),("Select entire column",self.select_entire_column),("Column width…",self.set_column_width_dialog),("AutoFit column",self.autofit_active_column),("Freeze columns…",self.freeze_columns_dialog),("Display diagnostics…",self.display_diagnostics)])
        view.add_checkbutton(label="Display formula results",variable=self.show_formula_values_var,command=self.refresh_page)
        group("Analysis", [("Engineering Analysis",lambda:open_analysis(self)),("Rainflow Fatigue",lambda:open_rainflow(self)),("Durability+",lambda:open_durability(self))])
        toolbar = ttk.Frame(self,padding=(6,5))
        toolbar.pack(fill="x")
        for label,command in [("Open",self.open_csv),("Save",self.save_csv),("↶ Undo",self.undo),("↷ Redo",self.redo),("Go To",self.goto_cell_dialog),("Rainflow",lambda:open_rainflow(self))]:
            ttk.Button(toolbar,text=label,command=command).pack(side="left",padx=2)

        formula = ttk.Frame(self, padding=(6, 3))
        formula.pack(fill="x")
        ttk.Label(formula, textvariable=self.cell_var, width=12).pack(side="left")
        entry = ttk.Entry(formula, textvariable=self.formula_var)
        entry.pack(side="left", fill="x", expand=True, padx=(3, 4))
        entry.bind("<Return>", lambda e: self.apply_formula_bar())
        ttk.Button(formula, text="Apply", command=self.apply_formula_bar).pack(side="left")

        nav = ttk.Frame(self, padding=(6, 3))
        nav.pack(fill="x")
        ttk.Button(nav, text="|<", width=4, command=self.first_page).pack(side="left")
        ttk.Button(nav, text="<", width=4, command=self.prev_page).pack(side="left", padx=(2, 5))
        ttk.Label(nav, textvariable=self.page_var).pack(side="left")
        ttk.Button(nav, text=">", width=4, command=self.next_page).pack(side="left", padx=(5, 2))
        ttk.Button(nav, text=">|", width=4, command=self.last_page).pack(side="left")
        ttk.Label(nav, text="Display:").pack(side="left", padx=(15, 3))
        self.page_size_combo = ttk.Combobox(nav, values=["All rows", 100, 250, 500, 1000], width=10, state="readonly")
        self.page_size_combo.set("All rows")
        self.page_size_combo.pack(side="left")
        self.page_size_combo.bind("<<ComboboxSelected>>", self.change_page_size)

        self.grid = SpreadsheetCanvas(self, self)
        self.grid.pack(fill="both", expand=True, padx=6, pady=3)
        self.grid.canvas.bind("<Key>", self.on_grid_key)
        self.grid.canvas.bind("<Control-c>", lambda e: (self.copy_selection(), "break")[1])
        self.grid.canvas.bind("<Control-x>", lambda e: (self.cut_selection(), "break")[1])
        self.grid.canvas.bind("<Control-v>", lambda e: (self.paste_selection(), "break")[1])
        self.grid.canvas.bind("<Control-z>", lambda e: (self.undo(), "break")[1])
        self.grid.canvas.bind("<Control-y>", lambda e: (self.redo(), "break")[1])
        self.grid.canvas.bind("<Control-f>", lambda e: (self.find_replace_dialog(), "break")[1])
        self.grid.canvas.bind("<F2>", lambda e: (self.begin_cell_edit(), "break")[1])
        self.grid.canvas.bind("<Delete>", lambda e: (self.clear_selection(), "break")[1])

        self.grid.canvas.bind("<Control-space>",lambda e:(self.select_entire_column(),"break")[1])
        self.grid.canvas.bind("<Shift-space>",lambda e:(self.select_entire_row(),"break")[1])
        self.grid.canvas.bind("<Control-a>",lambda e:(self.select_all_cells(),"break")[1])
        self.bind("<Control-s>",lambda e:(self.save_csv(),"break")[1])
        self.bind("<Control-o>",lambda e:(self.open_csv(),"break")[1])
        status = ttk.Frame(self, padding=(6, 3, 6, 6))
        status.pack(fill="x")
        ttk.Label(status, textvariable=self.status_var).pack(side="left", fill="x", expand=True)
        self.progress = ttk.Progressbar(status, mode="indeterminate", length=180)
        self.progress.pack(side="right")

    # ---------- General ----------
    def set_busy(self, busy=True, text=None):
        if text:
            self.status_var.set(text)
        if busy:
            self.progress.start(10)
            self.configure(cursor="watch")
        else:
            self.progress.stop()
            self.configure(cursor="")
        self.update_idletasks()

    def mark_modified(self):
        self.modified = True
        self._update_title()

    def mark_saved(self):
        self.modified = False
        self._update_title()

    def _update_title(self):
        name = Path(self.db.source_path).name if self.db.source_path else "Untitled"
        star = " *" if self.modified else ""
        self.title(f"{name}{star} - {APP_NAME} v{APP_VERSION}")

    def normalized_selection(self):
        if self.sel_anchor is None or self.sel_end is None:
            return None
        r1, c1 = self.sel_anchor
        r2, c2 = self.sel_end
        return min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)

    def selection_cell_count(self):
        rect = self.normalized_selection()
        if not rect:
            return 0
        r1, c1, r2, c2 = rect
        return (r2 - r1 + 1) * (c2 - c1 + 1)

    # ---------- Column geometry / view helpers ----------
    def ensure_column_widths(self):
        if len(self.col_widths) < len(self.db.headers):
            self.col_widths.extend([COL_WIDTH] * (len(self.db.headers) - len(self.col_widths)))
        elif len(self.col_widths) > len(self.db.headers):
            self.col_widths = self.col_widths[: len(self.db.headers)]
        self.freeze_cols = max(0, min(self.freeze_cols, len(self.db.headers)))

    def column_width(self, col):
        self.ensure_column_widths()
        if 0 <= col < len(self.col_widths):
            return self.col_widths[col]
        return COL_WIDTH

    def total_columns_width(self):
        self.ensure_column_widths()
        return sum(self.col_widths)

    def column_left(self, col):
        self.ensure_column_widths()
        return ROW_HEADER_WIDTH + sum(self.col_widths[:col])

    def frozen_offset(self, col):
        self.ensure_column_widths()
        return sum(self.col_widths[:col])

    def frozen_columns_width(self):
        self.ensure_column_widths()
        return sum(self.col_widths[: self.freeze_cols])

    def column_from_frozen_x(self, x):
        self.ensure_column_widths()
        acc = 0
        for col in range(min(self.freeze_cols, len(self.col_widths))):
            acc += self.col_widths[col]
            if x < acc:
                return col
        return None

    def column_from_world_x(self, world_x):
        self.ensure_column_widths()
        rel = world_x - ROW_HEADER_WIDTH
        if rel < 0:
            return -1
        acc = 0
        for col, width in enumerate(self.col_widths):
            acc += width
            if rel < acc:
                return col
        return None

    def view_row_count(self):
        if not self.db.conn:
            return 0
        return self.db.filtered_row_count(self.filter_spec) if self.filter_spec else self.db.row_count()

    def structural_edit_allowed(self):
        if self.filter_spec:
            messagebox.showinfo(APP_NAME, "Clear the active filter before inserting or deleting rows/columns.")
            return False
        return True

    def open_csv(self):
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(
            title="Open CSV",
            filetypes=[("CSV files", "*.csv"), ("Text files", "*.txt"), ("All files", "*.*")],
        )
        if path:
            self.load_path(path)

    def open_matlab(self):
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(
            title="Import MATLAB MAT Data",
            filetypes=[("MATLAB MAT files", "*.mat"), ("All files", "*.*")],
        )
        if not path: return
        try:
            self.set_busy(True, f"Reading MATLAB file {Path(path).name}...")
            is_hdf5=False
            try:
                reader=MatlabV5Reader(path)
                variables=reader.read()
                usable=[v for v in variables if v.get("supported")]
            except MatlabMatError as e:
                if str(e)=="MATLAB v7.3/HDF5":
                    is_hdf5=True
                    variables=matlab_hdf5_inventory(path)
                    usable=[v for v in variables if v.get("supported")]
                else:
                    raise
            self.set_busy(False)
            if not usable:
                details="\n".join(f"{v.get('name')}  {v.get('dims')}  {v.get('dtype',v.get('class',''))}" for v in variables[:30])
                messagebox.showinfo(APP_NAME,"No directly importable 1-D/2-D datasets were found.\n\n"+details)
                return

            dlg=tk.Toplevel(self); dlg.title("Select MATLAB Variables"); dlg.transient(self); dlg.grab_set(); dlg.geometry("860x550")
            ttk.Label(dlg,text="Select one or more variables (Ctrl-click / Shift-click). Columns follow list order.",padding=8).pack(anchor="w")
            tree=ttk.Treeview(dlg,columns=("name","size","type"),show="headings",selectmode="extended")
            for c,t,w in (("name","Variable / Dataset",300),("size","Dimensions",180),("type","Type",130)):
                tree.heading(c,text=t); tree.column(c,width=w)
            scrollbar=ttk.Scrollbar(dlg,orient="vertical",command=tree.yview)
            scrollbar.pack(side="right",fill="y",padx=(0,8))
            tree.configure(yscrollcommand=scrollbar.set)
            tree.pack(fill="both",expand=True,padx=8)
            for i,v in enumerate(usable):
                dims=" × ".join(str(x) for x in v.get("dims",[]))
                typ=v.get("kind") or v.get("dtype","numeric")
                if is_hdf5 and not v.get("simple",False):
                    typ=f"{typ} (flatten)"
                tree.insert("","end",iid=str(i),values=(v["name"],dims,typ))
            tree.selection_set("0")
            result={"indices":None}
            normalize=tk.BooleanVar(dlg,value=True)
            ttk.Checkbutton(dlg,text="Convert numeric row vectors to sample columns",variable=normalize).pack(anchor="w",padx=8)
            alignment=tk.StringVar(dlg,value="")
            opts=ttk.LabelFrame(dlg,text="Required: choose alignment",padding=6); opts.pack(fill="x",padx=8)
            ttk.Radiobutton(opts,text="Sample # (row index; blank-pad unequal lengths)",variable=alignment,value="sample").pack(anchor="w")
            ttk.Radiobutton(opts,text="Timestamp (exact match; assign a timebase per variable)",variable=alignment,value="timestamp").pack(anchor="w")
            b=ttk.Frame(dlg,padding=8); b.pack(fill="x")
            def select_all(event=None):
                tree.selection_set(tree.get_children()); return "break"
            def choose():
                sel=sorted(map(int,tree.selection()))
                if not sel: return
                selected=[usable[i] for i in sel]
                if not alignment.get():
                    messagebox.showwarning(APP_NAME,"Choose Sample # or Timestamp alignment before importing.",parent=dlg); return
                if alignment.get()=="timestamp" and is_hdf5 and any(not v.get("simple",False) for v in selected):
                    messagebox.showwarning(APP_NAME,"Timestamp alignment requires rectangular datasets.",parent=dlg); return
                if len(sel)>1 and is_hdf5 and any(not v.get("simple",False) for v in selected):
                    messagebox.showwarning(APP_NAME,"Nested objects use long-form records and must be imported individually. Select only rectangular datasets for a combined import.",parent=dlg)
                    return
                if not (is_hdf5 and not selected[0].get("simple",False)):
                    try:
                        lengths=[matlab_layout(v,is_hdf5,normalize.get())[0] for v in selected]
                    except MatlabMatError as exc:
                        messagebox.showerror(APP_NAME,str(exc),parent=dlg); return
                    if alignment.get()=="sample" and len(set(lengths))>1 and not messagebox.askyesno(APP_NAME,"Selected variables have different row counts. Align by sample index and pad shorter columns with blanks?",parent=dlg): return
                if alignment.get()=="timestamp":
                    # Ask for a timebase for every selected signal, even if lengths match.
                    # Time vectors may be unselected variables in the same MAT file.
                    chooser=tk.Toplevel(dlg); chooser.title("Assign timebases"); chooser.transient(dlg)
                    chooser.geometry("760x480"); chooser.grab_set()
                    ttk.Label(chooser,text="Choose a timestamp vector for each selected variable. All clocks must use the same units and origin.",wraplength=700,padding=10).pack(anchor="w")
                    frame=ttk.Frame(chooser); frame.pack(fill="both",expand=True)
                    canvas=tk.Canvas(frame); bar=ttk.Scrollbar(frame,orient="vertical",command=canvas.yview)
                    canvas.configure(yscrollcommand=bar.set); bar.pack(side="right",fill="y"); canvas.pack(side="left",fill="both",expand=True)
                    inner=ttk.Frame(canvas); canvas.create_window((0,0),window=inner,anchor="nw")
                    inner.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")))
                    choices=[]; mapping={v['name']:v for v in usable}
                    for k,v in enumerate(selected):
                        candidates=[]
                        for clock in usable:
                            try:
                                tr,tc,_=matlab_layout(clock,is_hdf5,True)
                                if tc==1 and tr==lengths[k] and tr>0 and clock.get('kind')!='char': candidates.append(clock['name'])
                            except (ValueError,MatlabMatError,TypeError): pass
                        ttk.Label(inner,text=v['name']).grid(row=k,column=0,sticky="w",padx=8,pady=4)
                        choice=ttk.Combobox(inner,values=candidates,state="readonly",width=42); choice.grid(row=k,column=1,padx=8,pady=4); choices.append(choice)
                    confirmed={"clocks":None}
                    def confirm_clocks():
                        if any(not c.get() for c in choices):
                            messagebox.showwarning(APP_NAME,"Assign every timebase explicitly.",parent=chooser); return
                        confirmed["clocks"]=[mapping[c.get()] for c in choices]; chooser.destroy()
                    ttk.Label(chooser,text="Exact timestamp union; unmatched samples remain blank. No interpolation.",padding=8).pack(anchor="w")
                    ttk.Button(chooser,text="Confirm timebases",command=confirm_clocks).pack(side="right",padx=8,pady=8)
                    ttk.Button(chooser,text="Cancel",command=chooser.destroy).pack(side="right",padx=8)
                    dlg.wait_window(chooser); dlg.grab_set()
                    if confirmed["clocks"] is None: return
                    result["clocks"]=confirmed["clocks"]
                result["alignment"]=alignment.get(); result["indices"]=sel; result["normalize"]=normalize.get(); dlg.destroy()
            ttk.Button(b,text="Select All",command=select_all).pack(side="left",padx=3)
            ttk.Button(b,text="Clear Selection",command=lambda:tree.selection_remove(tree.selection())).pack(side="left",padx=3)
            ttk.Button(b,text="Import Selected",command=choose).pack(side="right",padx=3)
            ttk.Button(b,text="Cancel",command=dlg.destroy).pack(side="right",padx=3)
            tree.bind("<Control-a>",select_all); self.wait_window(dlg)
            if result["indices"] is None:return
            selected=[usable[i] for i in result["indices"]]
            self.set_busy(True,f"Importing {len(selected)} MATLAB variable(s)...")
            if is_hdf5 and not selected[0].get("simple",False):
                rows=matlab_hdf5_object_rows(path,selected[0]["name"])
                headers=["Path","Index","Field","Value","Type"]
            elif result["alignment"]=="timestamp":
                headers,rows=matlab_timestamp_rows(path,selected,result["clocks"],is_hdf5,result["normalize"])
            else:
                headers,rows,_=matlab_combined_rows(path,selected,is_hdf5,result["normalize"])
            # Build a separate working database so a failed import preserves the current sheet.
            new_db=CsvDatabase()
            try:
                count=new_db.import_matrix_rows(rows,headers,source_path=None)
            except Exception:
                new_db.close(); raise
            self.db.close(); self.db=new_db
            self.has_header_var.set(True)
            self.page_offset=0; self.filter_spec=None
            self.col_widths=[COL_WIDTH]*len(self.db.headers); self.freeze_cols=0
            self.active_row=0 if count else None; self.active_col=0
            self.sel_anchor=(0,0) if count and self.db.headers else None; self.sel_end=self.sel_anchor
            self.undo_stack.clear(); self.redo_stack.clear(); self.mark_modified(); self.refresh_page()
            mode="MATLAB v7.3/HDF5" if is_hdf5 else "MATLAB classic MAT"
            self.status_var.set(f"Imported {len(selected)} {mode} variable(s) [{result['alignment']}]: {count:,} rows × {len(headers):,} columns")
        except Exception as exc:
            messagebox.showerror(APP_NAME,f"Could not import MATLAB data:\n\n{exc}")
        finally:
            self.set_busy(False)

    def load_path(self, path):
        try:
            self.set_busy(True, f"Loading {Path(path).name}...")
            last_ui = [0.0]

            def progress(n):
                now = time.time()
                if now - last_ui[0] > 0.15:
                    self.status_var.set(f"Loading... {n:,} rows")
                    self.update_idletasks()
                    last_ui[0] = now

            count = self.db.import_csv(path, self.has_header_var.get(), progress=progress)
            self.page_offset = 0
            self.filter_spec = None
            self.col_widths = [COL_WIDTH] * len(self.db.headers)
            self.freeze_cols = 0
            self.active_row = 0 if count else None
            self.active_col = 0
            self.sel_anchor = (0, 0) if count and self.db.headers else None
            self.sel_end = self.sel_anchor
            self.undo_stack.clear()
            self.redo_stack.clear()
            self.has_header_var.set(self.db.has_header)
            self.mark_saved()
            self.refresh_page()
            self.status_var.set(f"Loaded {count:,} rows × {len(self.db.headers):,} columns from {Path(path).name}")
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not open file:\n\n{exc}")
            self.status_var.set("Load failed.")
        finally:
            self.set_busy(False)

    def refresh_page(self):
        if not self.db.conn:
            return
        if self.grid._scroll_job is not None:
            self.grid.after_cancel(self.grid._scroll_job); self.grid._scroll_job=None; self.grid._pending_offset=None
        self.ensure_column_widths()
        base_total = self.db.row_count()
        view_total = self.view_row_count()
        self._view_total = view_total
        if self.virtual_mode:
            self.page_size=max(1,(self.grid.canvas.winfo_height()-HEADER_HEIGHT)//ROW_HEIGHT)
        if base_total == 0 or view_total == 0:
            self.page_rows = []
            self.page_offset = 0
            self.page_var.set("0 matching rows" if self.filter_spec else "0 rows")
            self.grid.render()
            self.update_formula_bar()
            self.update_status_selection()
            return
        self.page_offset = max(0, min(self.page_offset, view_total - 1))
        if self.virtual_mode:
            self.page_offset=min(self.page_offset,max(0,view_total-self.page_size))
        else:
            self.page_offset = (self.page_offset // self.page_size) * self.page_size
        if self.filter_spec:
            self.page_rows = self.db.fetch_filtered_page(self.page_offset, self.page_size, self.filter_spec)
        else:
            base_rows = self.db.fetch_page(self.page_offset, self.page_size)
            self.page_rows = [(rid, sk, vals, self.page_offset + i) for i, (rid, sk, vals) in enumerate(base_rows)]
        start = self.page_offset + 1
        end = min(self.page_offset + len(self.page_rows), view_total)
        if self.filter_spec:
            self.page_var.set(f"Filtered {start:,}–{end:,} of {view_total:,} matches ({base_total:,} total)")
        else:
            self.page_var.set(f"Rows {start:,}–{end:,} of {base_total:,}")
        self.grid.render()
        if self.virtual_mode: self.grid.update_virtual_bar()
        self.update_formula_bar()
        self.update_status_selection()

    def update_status_selection(self):
        total = self.db.row_count() if self.db.conn else 0
        rect = self.normalized_selection()
        if rect:
            r1, c1, r2, c2 = rect
            cells = (r2 - r1 + 1) * (c2 - c1 + 1)
            sel = f" | Selection {excel_col_name(c1)}{r1+1}:{excel_col_name(c2)}{r2+1} ({cells:,} cells)"
        else:
            sel = ""
        filt = f" | Filtered: {self.view_row_count():,} visible" if self.filter_spec else ""
        freeze = f" | Frozen cols: {self.freeze_cols}" if self.freeze_cols else ""
        self.status_var.set(f"{total:,} rows × {len(self.db.headers):,} columns{filt}{freeze}{sel}")

    # ---------- Formula handling ----------
    def raw_cell_by_position(self, row_index_zero, col_index_zero):
        if row_index_zero < 0 or col_index_zero < 0:
            return ""
        row = self.db.get_row_by_display_index(row_index_zero)
        if not row:
            return ""
        values = row[2]
        return values[col_index_zero] if col_index_zero < len(values) else ""

    @staticmethod
    def numeric_value(raw):
        if raw is None or raw == "":
            return 0.0
        if isinstance(raw, (int, float)):
            return raw
        s = str(raw).strip().replace(",", "")
        try:
            return int(s)
        except ValueError:
            try:
                return float(s)
            except ValueError as exc:
                raise FormulaError(f"Non-numeric cell value: {raw!r}") from exc

    def evaluate_formula(self, formula, visiting=None, depth=0):
        if depth > MAX_FORMULA_DEPTH:
            raise FormulaError("Formula dependency is too deep")
        if "#REF!" in formula:
            raise FormulaError("Bad reference")
        visiting = set() if visiting is None else set(visiting)
        expr = formula[1:].strip()

        def replace_range(match):
            c1, r1, _, _ = parse_cell_ref(match.group("a"))
            c2, r2, _, _ = parse_cell_ref(match.group("b"))
            vals = []
            for r in range(min(r1, r2), max(r1, r2) + 1):
                for c in range(min(c1, c2), max(c1, c2) + 1):
                    vals.append(str(self.resolve_formula_cell(r, c, visiting, depth + 1)))
            return ",".join(vals) if vals else "0"

        expr = RANGE_RE.sub(replace_range, expr)

        def replace_cell(match):
            c = excel_col_index(match.group("col"))
            r = int(match.group("row")) - 1
            return str(self.resolve_formula_cell(r, c, visiting, depth + 1))

        expr = CELL_RE.sub(replace_cell, expr)
        return self.formula_engine.eval(expr)

    def resolve_formula_cell(self, row_idx, col_idx, visiting, depth):
        key = (row_idx, col_idx)
        if key in visiting:
            raise FormulaError("Circular reference")
        visiting = set(visiting)
        visiting.add(key)
        raw = self.raw_cell_by_position(row_idx, col_idx)
        if isinstance(raw, str) and raw.startswith("="):
            return self.evaluate_formula(raw, visiting, depth + 1)
        return self.numeric_value(raw)

    def display_value(self, raw, row_index_zero, col_index_zero):
        if self.show_formula_values_var.get() and isinstance(raw, str) and raw.startswith("="):
            try:
                val = self.evaluate_formula(raw, {(row_index_zero, col_index_zero)}, 0)
                if isinstance(val, float) and val.is_integer():
                    return str(int(val))
                return str(val)
            except Exception:
                return "#ERR"
        return raw

    def update_formula_bar(self):
        if self.active_row is None or not self.db.conn or not self.db.headers:
            self.cell_var.set("")
            self.formula_var.set("")
            return
        self.cell_var.set(f"{excel_col_name(self.active_col)}{self.active_row + 1}")
        self.formula_var.set(str(self.raw_cell_by_position(self.active_row, self.active_col)))
        self.update_status_selection()

    def apply_formula_bar(self):
        if self.active_row is None:
            return
        self.replace_rect(self.active_row, self.active_col, [[self.formula_var.get()]], label="Edit cell")

    # ---------- Cell editing / keyboard ----------
    def begin_cell_edit(self):
        if self.active_row is None or not self.db.headers:
            return
        self.ensure_active_visible()
        bbox = self.grid.cell_bbox(self.active_row, self.active_col)
        if not bbox:
            return
        if self.cell_editor is not None:
            try:
                self.cell_editor.destroy()
            except Exception:
                pass
        x, y, w, h = bbox
        raw = self.raw_cell_by_position(self.active_row, self.active_col)
        editor = ttk.Entry(self.grid.canvas)
        editor.insert(0, str(raw))
        editor.select_range(0, "end")
        editor.focus_set()
        window = self.grid.canvas.create_window(x + 1, y + 1, width=w - 2, height=h - 2, anchor="nw", window=editor)
        self.cell_editor = editor

        committed = {"done": False}
        edit_row, edit_col = self.active_row, self.active_col

        def cleanup():
            if self.cell_editor is editor:
                self.cell_editor = None
            try:
                self.grid.canvas.delete(window)
            except Exception:
                pass
            try:
                editor.destroy()
            except Exception:
                pass

        def commit(_event=None):
            if committed["done"]:
                return "break"
            committed["done"] = True
            value = editor.get()
            cleanup()
            self.replace_rect(edit_row, edit_col, [[value]], label="Edit cell")
            if _event is not None and getattr(_event,"keysym",None) in ("Return","Tab"):
                self.move_active(1, 0, extend=False)
            return "break"

        def cancel(_event=None):
            committed["done"] = True
            cleanup()
            self.grid.canvas.focus_set()
            return "break"

        editor.bind("<Return>", commit)
        editor.bind("<Tab>", commit)
        editor.bind("<Escape>", cancel)
        editor.bind("<FocusOut>", commit)

    def on_grid_key(self, event):
        if self.active_row is None:
            return
        key = event.keysym
        extend = bool(event.state & 0x0001)
        if key in ("Left","Right","Up","Down") and event.state & 0x0004 and not self.filter_spec:
            self.jump_boundary(key,extend)
            return "break"
        if key == "Left":
            self.move_active(0, -1, extend)
            return "break"
        if key == "Right":
            self.move_active(0, 1, extend)
            return "break"
        if key == "Up":
            self.move_active(-1, 0, extend)
            return "break"
        if key == "Down":
            self.move_active(1, 0, extend)
            return "break"
        if key == "Return":
            self.begin_cell_edit()
            return "break"
        if key == "Tab":
            self.move_active(0, -1 if (event.state & 0x0001) else 1, False)
            return "break"
        if key == "Home":
            self.goto_cell(0 if event.state & 0x0004 else self.active_row, 0)
            return "break"
        if key == "End":
            self.goto_cell(self.db.row_count()-1 if event.state & 0x0004 else self.active_row, max(0, len(self.db.headers) - 1))
            return "break"
        if key == "Prior":
            self.move_active(-self.page_size, 0, False)
            return "break"
        if key == "Next":
            self.move_active(self.page_size, 0, False)
            return "break"
        if len(event.char) == 1 and event.char.isprintable() and not (event.state & 0x0004):
            self.formula_var.set(event.char)
            self.begin_cell_edit_with_initial(event.char)
            return "break"

    def jump_boundary(self, key, extend=False):
        if self.active_row is None: return
        r,c=self.active_row,self.active_col
        dr,dc={"Up":(-1,0),"Down":(1,0),"Left":(0,-1),"Right":(0,1)}[key]
        total=self.db.row_count(); cols=len(self.db.headers)
        def valid(rr,cc): return 0<=rr<total and 0<=cc<cols
        def occupied(rr,cc): return str(self.raw_cell_by_position(rr,cc))!=""
        nr,nc=r+dr,c+dc
        if not valid(nr,nc): return
        # If next cell contains data, advance through its contiguous run.
        # Otherwise advance to first populated cell or sheet boundary.
        seek_data=not occupied(nr,nc)
        if dr:
            row=self.db.get_row_by_display_index(nr)
            if row is None: return
            op=">=" if dr>0 else "<="; order="ASC" if dr>0 else "DESC"
            cursor=self.db.conn.execute(f"SELECT data FROM rows WHERE sort_key {op} ? ORDER BY sort_key {order},id {order}",(row[1],))
            for (data,) in cursor:
                vals=json.loads(data); filled=c<len(vals) and vals[c]!=""
                if seek_data and filled: break
                if not seek_data and not filled:
                    nr-=dr; break
                if not valid(nr+dr,c): break
                nr+=dr
            cursor.close()
        else:
            while valid(r,nc+dc):
                if seek_data and occupied(r,nc): break
                if not seek_data and not occupied(r,nc+dc): break
                nc+=dc
        self.move_active(nr-r,nc-c,extend)

    def begin_cell_edit_with_initial(self, initial):
        if self.active_row is None:
            return
        self.ensure_active_visible()
        bbox = self.grid.cell_bbox(self.active_row, self.active_col)
        if not bbox:
            return
        x, y, w, h = bbox
        editor = ttk.Entry(self.grid.canvas)
        editor.insert(0, initial)
        editor.focus_set()
        window = self.grid.canvas.create_window(x + 1, y + 1, width=w - 2, height=h - 2, anchor="nw", window=editor)
        self.cell_editor = editor
        committed = {"done": False}
        edit_row, edit_col = self.active_row, self.active_col

        def cleanup():
            if self.cell_editor is editor:
                self.cell_editor = None
            self.grid.canvas.delete(window)
            editor.destroy()

        def commit(_event=None):
            if committed["done"]:
                return "break"
            committed["done"] = True
            value = editor.get()
            cleanup()
            self.replace_rect(edit_row, edit_col, [[value]], label="Edit cell")
            return "break"

        def cancel(_event=None):
            committed["done"] = True
            cleanup()
            self.grid.canvas.focus_set()
            return "break"

        editor.bind("<Return>", commit)
        editor.bind("<Escape>", cancel)
        editor.bind("<FocusOut>", commit)

    def move_active(self, dr, dc, extend=False):
        if self.active_row is None:
            return
        total = self.db.row_count()
        if total <= 0 or not self.db.headers:
            return
        if self.filter_spec and dr:
            pos = self.db.filtered_view_position_for_base_index(self.active_row, self.filter_spec)
            if pos is None:
                pos = 0
            new_pos = max(0, min(self.view_row_count() - 1, pos + dr))
            nr = self.db.filtered_base_index_at_view_position(new_pos, self.filter_spec)
            if nr is None:
                nr = self.active_row
            extend = False
        else:
            nr = max(0, min(total - 1, self.active_row + dr))
        nc = max(0, min(len(self.db.headers) - 1, self.active_col + dc))
        if extend and not self.filter_spec:
            if self.sel_anchor is None:
                self.sel_anchor = (self.active_row, self.active_col)
            self.sel_end = (nr, nc)
        else:
            self.sel_anchor = (nr, nc)
            self.sel_end = (nr, nc)
        self.active_row, self.active_col = nr, nc
        self.ensure_active_visible()
        self.update_formula_bar()
        self.grid.draw_selection()
        self.grid.see_cell(nr, nc)

    def ensure_active_visible(self):
        if self.active_row is None:
            return
        if self.filter_spec:
            pos = self.db.filtered_view_position_for_base_index(self.active_row, self.filter_spec)
            if pos is None:
                self.clear_filter(quiet=True)
                pos = self.active_row
            if not (self.page_offset <= pos < self.page_offset + self.page_size):
                self.page_offset = (pos if pos < self.page_offset else pos-self.page_size+1) if self.virtual_mode else (pos // self.page_size) * self.page_size
                self.refresh_page()
        elif not (self.page_offset <= self.active_row < self.page_offset + self.page_size):
            self.page_offset = (self.active_row if self.active_row < self.page_offset else self.active_row-self.page_size+1) if self.virtual_mode else (self.active_row // self.page_size) * self.page_size
            self.refresh_page()

    def goto_cell(self, row, col):
        total = self.db.row_count() if self.db.conn else 0
        if total <= 0 or not self.db.headers:
            return
        target_row = max(0, min(total - 1, row))
        if self.filter_spec and self.db.filtered_view_position_for_base_index(target_row, self.filter_spec) is None:
            self.clear_filter(quiet=True)
        self.active_row = target_row
        self.active_col = max(0, min(len(self.db.headers) - 1, col))
        self.sel_anchor = (self.active_row, self.active_col)
        self.sel_end = self.sel_anchor
        self.ensure_active_visible()
        self.update_formula_bar()
        self.grid.draw_selection()
        self.grid.see_cell(self.active_row, self.active_col)
        self.grid.canvas.focus_set()

    def goto_cell_dialog(self):
        ref = simpledialog.askstring(APP_NAME, "Go to cell (example: B500001):", parent=self)
        if not ref:
            return
        m = CELL_RE.fullmatch(ref.strip())
        if not m:
            messagebox.showerror(APP_NAME, "Enter a valid A1-style cell reference, such as B500001.")
            return
        self.goto_cell(int(m.group("row")) - 1, excel_col_index(m.group("col")))

    # ---------- Clipboard / range ops ----------
    def matrix_to_clipboard_text(self, matrix):
        sio = io.StringIO()
        writer = csv.writer(sio, delimiter="\t", lineterminator="\r\n")
        writer.writerows(matrix)
        return sio.getvalue()

    def clipboard_text_to_matrix(self, text):
        sio = io.StringIO(text)
        rows = list(csv.reader(sio, delimiter="\t"))
        # Tk/Windows clipboard may add a final blank line.
        if rows and len(rows[-1]) == 1 and rows[-1][0] == "" and text.endswith(("\n", "\r")):
            rows.pop()
        return rows or [[""]]

    def display_diagnostics(self):
        if not self.db.conn: return
        db_bytes=sum(os.path.getsize(str(self.db.db_path)+suffix) for suffix in ("","-wal","-shm") if os.path.exists(str(self.db.db_path)+suffix))
        messagebox.showinfo(APP_NAME,f"Mode: {'Virtual' if self.virtual_mode else 'Paged'}\nRows loaded: {len(self.page_rows):,}\nCanvas objects: {len(self.grid.canvas.find_all()):,}\nWorking database: {db_bytes/1048576:.1f} MiB\nIndexed row lookup: {'Yes' if self.db.dense_keys else 'Offset fallback'}",parent=self)

    def select_entire_row(self):
        if self.active_row is not None:
            if self.filter_spec:
                messagebox.showinfo(APP_NAME,"Clear the filter before selecting an entire row.",parent=self)
                return
            self.grid.select_header("row",self.active_row)

    def select_all_cells(self):
        if not self.db.conn or not self.db.headers or not self.db.row_count():
            return
        if self.filter_spec:
            messagebox.showinfo(APP_NAME,"Clear the filter before selecting all cells.",parent=self)
            return
        self.sel_anchor = (0,0)
        self.sel_end = (self.db.row_count()-1,len(self.db.headers)-1)
        if self.active_row is None:
            self.active_row = 0
        self.grid.draw_selection()
        self.update_status_selection()
        self.grid.canvas.focus_set()

    def select_entire_column(self):
        if not self.db.conn or not self.db.headers or not self.db.row_count(): return
        if self.filter_spec:
            messagebox.showinfo(APP_NAME,"Clear the filter before selecting an entire column.",parent=self); return
        self.sel_anchor=(0,self.active_col); self.sel_end=(self.db.row_count()-1,self.active_col)
        self.grid.draw_selection(); self.update_status_selection()

    def large_selection_guard(self):
        if self.selection_cell_count() > CLIPBOARD_CELL_LIMIT:
            messagebox.showinfo(APP_NAME,"Clipboard operations are limited to 1,000,000 cells. Select a smaller range.",parent=self)
            return False
        return True

    def bulk_transform(self, rect, mode):
        r1,c1,r2,c2=rect
        if not messagebox.askyesno(APP_NAME,"Apply this large edit in batches with disk-backed undo?",parent=self): return
        source=self.db.get_rect(r1,c1,r1,c2)[0] if mode=="down" else None
        conn=self.db.conn
        self.set_busy(True,"Applying bulk edit…")
        try:
            cursor=conn.execute("SELECT id,data FROM rows ORDER BY sort_key,id LIMIT ? OFFSET ?",(r2-r1+1,r1))
            n=0
            while True:
                batch=cursor.fetchmany(1000)
                if not batch: break
                updates=[]
                for rid,data in batch:
                    vals=json.loads(data); vals.extend([""]*max(0,c2+1-len(vals)))
                    if mode=="clear": values=[""]*(c2-c1+1)
                    elif mode=="down": values=[shift_formula_refs(v,n,0) for v in source]
                    else: values=[shift_formula_refs(vals[c1],0,c-c1) for c in range(c1,c2+1)]
                    vals[c1:c2+1]=values; updates.append((json.dumps(vals,ensure_ascii=False),rid)); n+=1
                conn.executemany("UPDATE rows SET data=? WHERE id=?",updates)
            cursor.close(); conn.commit()
        except Exception as exc:
            raise
        finally: self.set_busy(False)
        self.undo_stack.clear(); self.redo_stack.clear(); self.mark_modified(); self.refresh_page()

    def copy_selection(self):
        if not self.large_selection_guard(): return
        rect = self.normalized_selection()
        if not rect:
            return
        r1, c1, r2, c2 = rect
        matrix = self.db.get_rect(r1, c1, r2, c2)
        text = self.matrix_to_clipboard_text(matrix)
        if len(text)>CLIPBOARD_TEXT_LIMIT:
            messagebox.showinfo(APP_NAME,"Copied text exceeds 64 million characters.",parent=self); return False
        self.clipboard_clear()
        self.clipboard_append(text)
        self.internal_clipboard_source = (r1, c1, None, text)
        self.status_var.set(f"Copied {(r2-r1+1)*(c2-c1+1):,} cells")
        return True

    def cut_selection(self):
        if not self.large_selection_guard(): return
        rect = self.normalized_selection()
        if not rect:
            return
        if self.copy_selection(): self.clear_selection()

    def paste_selection(self):
        if self.active_row is None:
            return
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return
        if len(text)>CLIPBOARD_TEXT_LIMIT:
            messagebox.showinfo(APP_NAME,"Clipboard exceeds the 64 million character safety limit.",parent=self); return
        matrix = self.clipboard_text_to_matrix(text)
        paste_width = max((len(r) for r in matrix), default=0)
        if len(matrix)*paste_width>CLIPBOARD_CELL_LIMIT:
            messagebox.showinfo(APP_NAME,"Paste is limited to 1,000,000 cells per operation.",parent=self); return
        if self.filter_spec and (len(matrix) > 1 or self.active_col + paste_width > len(self.db.headers)):
            messagebox.showinfo(
                APP_NAME,
                "Clear the active filter before pasting multiple rows or expanding the sheet dimensions.",
                parent=self,
            )
            return

        # If this is a copy made inside this program, shift relative formula refs like Excel.
        if self.internal_clipboard_source and self.internal_clipboard_source[3] == text:
            src_r, src_c, _, _ = self.internal_clipboard_source
            dr = self.active_row - src_r
            dc = self.active_col - src_c
            shifted = []
            for row in matrix:
                shifted.append([shift_formula_refs(v, dr, dc) if isinstance(v, str) else v for v in row])
            matrix = shifted

        self.replace_rect(self.active_row, self.active_col, matrix, label="Paste")
        rows = len(matrix)
        cols = max((len(r) for r in matrix), default=1)
        self.sel_anchor = (self.active_row, self.active_col)
        self.sel_end = (self.active_row + rows - 1, self.active_col + cols - 1)
        self.refresh_page()

    def clear_selection(self):
        rect = self.normalized_selection()
        if not rect:
            return
        if self.selection_cell_count() > UNDO_CELL_LIMIT:
            self.bulk_transform(rect,"clear"); return
        r1, c1, r2, c2 = rect
        rows = r2 - r1 + 1
        cols = c2 - c1 + 1
        self.replace_rect(r1, c1, [[""] * cols for _ in range(rows)], label="Clear cells")

    def fill_down(self):
        rect = self.normalized_selection()
        if not rect:
            return
        if self.selection_cell_count() > UNDO_CELL_LIMIT:
            self.bulk_transform(rect,"down"); return
        r1, c1, r2, c2 = rect
        if r2 <= r1:
            return
        source = self.db.get_rect(r1, c1, r1, c2)[0]
        matrix = [source]
        for r in range(r1 + 1, r2 + 1):
            matrix.append([shift_formula_refs(v, r - r1, 0) for v in source])
        self.replace_rect(r1, c1, matrix, label="Fill down")

    def fill_right(self):
        rect = self.normalized_selection()
        if not rect:
            return
        if self.selection_cell_count() > UNDO_CELL_LIMIT:
            self.bulk_transform(rect,"right"); return
        r1, c1, r2, c2 = rect
        if c2 <= c1:
            return
        source_col = self.db.get_rect(r1, c1, r2, c1)
        matrix = []
        for r_offset, srcrow in enumerate(source_col):
            src = srcrow[0] if srcrow else ""
            row = [src]
            for c in range(c1 + 1, c2 + 1):
                row.append(shift_formula_refs(src, 0, c - c1))
            matrix.append(row)
        self.replace_rect(r1, c1, matrix, label="Fill right")

    def replace_rect(self, start_row, start_col, matrix, label="Edit"):
        if not matrix:
            return
        width = max((len(r) for r in matrix), default=0)
        rows = len(matrix)
        if width == 0:
            return
        self.db.ensure_dimensions(start_row + rows, start_col + width)
        for offset in range(0,rows,1000):
            chunk=[list(r)+[""]*(width-len(r)) for r in matrix[offset:offset+1000]]
            self.db.set_rect(start_row+offset,start_col,chunk)
        self.mark_modified()
        self.refresh_page()

    # ---------- Find / replace, filter, sort, view ----------
    def find_replace_dialog(self):
        if not self.db.conn:
            return
        win = tk.Toplevel(self)
        win.title("Find / Replace")
        win.transient(self)
        win.resizable(False, False)
        term_var = tk.StringVar(value=self.find_state.get("term", ""))
        repl_var = tk.StringVar(value=self.find_state.get("replacement", ""))
        case_var = tk.BooleanVar(value=self.find_state.get("case", False))
        whole_var = tk.BooleanVar(value=self.find_state.get("whole", False))

        frm = ttk.Frame(win, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Find:").grid(row=0, column=0, sticky="e", padx=4, pady=4)
        find_entry = ttk.Entry(frm, textvariable=term_var, width=46)
        find_entry.grid(row=0, column=1, columnspan=4, sticky="ew", pady=4)
        ttk.Label(frm, text="Replace:").grid(row=1, column=0, sticky="e", padx=4, pady=4)
        ttk.Entry(frm, textvariable=repl_var, width=46).grid(row=1, column=1, columnspan=4, sticky="ew", pady=4)
        ttk.Checkbutton(frm, text="Match case", variable=case_var).grid(row=2, column=1, sticky="w", pady=4)
        ttk.Checkbutton(frm, text="Whole cell", variable=whole_var).grid(row=2, column=2, sticky="w", pady=4)

        def save_state():
            self.find_state = {
                "term": term_var.get(),
                "replacement": repl_var.get(),
                "case": case_var.get(),
                "whole": whole_var.get(),
            }

        def find_next():
            save_state()
            term = term_var.get()
            if not term:
                return
            start_row = self.active_row if self.active_row is not None else 0
            start_col = self.active_col if self.active_row is not None else -1
            found = self.db.find_next(term, start_row, start_col, case_var.get(), whole_var.get())
            if found is None:
                self.status_var.set(f'"{term}" not found.')
                self.bell()
                return
            self.goto_cell(found[0], found[1])
            self.status_var.set(f'Found "{term}" at {excel_col_name(found[1])}{found[0] + 1}.')

        def replace_current():
            save_state()
            if self.active_row is None or not term_var.get():
                return
            raw = self.raw_cell_by_position(self.active_row, self.active_col)
            text = "" if raw is None else str(raw)
            term = term_var.get()
            if not self.db._cell_contains(text, term, case_var.get(), whole_var.get()):
                find_next()
                return
            if whole_var.get():
                new_text = repl_var.get()
            elif case_var.get():
                new_text = text.replace(term, repl_var.get())
            else:
                new_text = re.sub(re.escape(term), lambda _m: repl_var.get(), text, flags=re.IGNORECASE)
            self.replace_rect(self.active_row, self.active_col, [[new_text]], label="Replace")
            find_next()

        def replace_all():
            return self.history_edit("Replace All", replace_all_impl)

        def replace_all_impl():
            save_state()
            term = term_var.get()
            if not term:
                return
            try:
                self.set_busy(True, "Replacing across file...")
                last_ui = [0.0]

                def progress(rows, cells):
                    now = time.time()
                    if now - last_ui[0] > 0.15:
                        self.status_var.set(f"Replace All... scanned {rows:,} candidate rows, changed {cells:,} cells")
                        self.update_idletasks()
                        last_ui[0] = now

                count, changes = self.db.replace_all(
                    term, repl_var.get(), case_var.get(), whole_var.get(), progress=progress
                )
                if count:
                    if changes is not None:
                        self.push_undo({"type": "row_snapshots", "label": "Replace All", "changes": changes})
                    else:
                        self.undo_stack.clear()
                        self.redo_stack.clear()
                    self.mark_modified()
                    self.refresh_page()
                self.status_var.set(f"Replace All changed {count:,} cells.")
            except Exception as exc:
                if self.db.conn.grouped: raise
                messagebox.showerror(APP_NAME, f"Replace All failed:\n\n{exc}")
            finally:
                self.set_busy(False)

        ttk.Button(frm, text="Find Next", command=find_next).grid(row=3, column=1, padx=3, pady=(8, 2))
        ttk.Button(frm, text="Replace", command=replace_current).grid(row=3, column=2, padx=3, pady=(8, 2))
        ttk.Button(frm, text="Replace All", command=replace_all).grid(row=3, column=3, padx=3, pady=(8, 2))
        ttk.Button(frm, text="Close", command=win.destroy).grid(row=3, column=4, padx=3, pady=(8, 2))
        find_entry.focus_set()
        find_entry.bind("<Return>", lambda _e: find_next())

    def filter_dialog(self):
        if not self.db.conn or not self.db.headers:
            return
        win = tk.Toplevel(self)
        win.title("Filter Rows")
        win.transient(self)
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=10)
        frm.pack(fill="both", expand=True)
        labels = [f"{excel_col_name(i)}  {h}" for i, h in enumerate(self.db.headers)]
        current_col = self.filter_spec.get("col", self.active_col) if self.filter_spec else self.active_col
        col_var = tk.StringVar(value=labels[max(0, min(current_col, len(labels)-1))])
        op_values = ["contains", "equals", "starts", "ends", "not_empty", "empty"]
        op_var = tk.StringVar(value=self.filter_spec.get("op", "contains") if self.filter_spec else "contains")
        val_var = tk.StringVar(value=self.filter_spec.get("value", "") if self.filter_spec else "")
        case_var = tk.BooleanVar(value=self.filter_spec.get("case", False) if self.filter_spec else False)

        ttk.Label(frm, text="Column:").grid(row=0, column=0, sticky="e", padx=4, pady=4)
        col_combo = ttk.Combobox(frm, values=labels, textvariable=col_var, width=42, state="readonly")
        col_combo.grid(row=0, column=1, columnspan=2, sticky="ew", pady=4)
        ttk.Label(frm, text="Condition:").grid(row=1, column=0, sticky="e", padx=4, pady=4)
        ttk.Combobox(frm, values=op_values, textvariable=op_var, width=16, state="readonly").grid(row=1, column=1, sticky="w", pady=4)
        ttk.Label(frm, text="Value:").grid(row=2, column=0, sticky="e", padx=4, pady=4)
        val_entry = ttk.Entry(frm, textvariable=val_var, width=34)
        val_entry.grid(row=2, column=1, columnspan=2, sticky="ew", pady=4)
        ttk.Checkbutton(frm, text="Match case", variable=case_var).grid(row=3, column=1, sticky="w", pady=4)

        def apply():
            try:
                col = labels.index(col_var.get())
            except ValueError:
                col = self.active_col
            self.filter_spec = {"col": col, "op": op_var.get(), "value": val_var.get(), "case": case_var.get()}
            self.page_offset = 0
            first = self.db.filtered_base_index_at_view_position(0, self.filter_spec)
            if first is None:
                self.active_row = None
                self.sel_anchor = self.sel_end = None
            else:
                self.active_row = first
                self.active_col = min(self.active_col, len(self.db.headers) - 1)
                self.sel_anchor = (self.active_row, self.active_col)
                self.sel_end = self.sel_anchor
            self.refresh_page()
            win.destroy()

        ttk.Button(frm, text="Apply", command=apply).grid(row=4, column=1, padx=3, pady=(8, 2), sticky="e")
        ttk.Button(frm, text="Clear", command=lambda: (self.clear_filter(), win.destroy())).grid(row=4, column=2, padx=3, pady=(8, 2), sticky="w")
        val_entry.focus_set()
        val_entry.bind("<Return>", lambda _e: apply())

    def clear_filter(self, quiet=False):
        if not self.filter_spec:
            return
        self.filter_spec = None
        if self.active_row is not None:
            self.page_offset = (self.active_row // self.page_size) * self.page_size
        else:
            self.page_offset = 0
        self.refresh_page()
        if not quiet:
            self.status_var.set("Filter cleared.")

    def sort_active_column(self, descending=False):
        if not self.db.conn or not self.db.headers:
            return
        if self.filter_spec:
            self.clear_filter(quiet=True)
        col = max(0, min(self.active_col, len(self.db.headers) - 1))
        has_formulas = self.db.conn.execute("SELECT 1 FROM rows WHERE data LIKE '%=%' LIMIT 1").fetchone() is not None
        if has_formulas and not messagebox.askyesno(
            APP_NAME,
            "Sorting physically reorders rows. Formula text moves with its row, while A1 references remain coordinate references.\n\nContinue?",
            parent=self,
        ):
            return
        try:
            self.set_busy(True, f"Sorting column {excel_col_name(col)}...")
            self.db.sort_by_column(col, descending=descending)
            self.undo_stack.clear()
            self.redo_stack.clear()
            self.page_offset = 0
            self.active_row = 0 if self.db.row_count() else None
            if self.active_row is not None:
                self.sel_anchor = self.sel_end = (0, col)
            self.mark_modified()
            self.refresh_page()
            self.status_var.set(f"Sorted {excel_col_name(col)} {'descending' if descending else 'ascending'}.")
        except Exception as exc:
            if self.db.conn.grouped: raise
            messagebox.showerror(APP_NAME, f"Sort failed:\n\n{exc}")
        finally:
            self.set_busy(False)

    def set_column_width_dialog(self):
        if not self.db.headers:
            return
        col = max(0, min(self.active_col, len(self.db.headers) - 1))
        width = simpledialog.askinteger(
            APP_NAME,
            f"Width for column {excel_col_name(col)} (pixels):",
            initialvalue=self.column_width(col),
            minvalue=45,
            maxvalue=800,
            parent=self,
        )
        if width is None:
            return
        self.col_widths[col] = width
        self.grid.render()

    def autofit_active_column(self):
        if not self.db.headers:
            return
        col = max(0, min(self.active_col, len(self.db.headers) - 1))
        max_chars = len(f"{excel_col_name(col)}  {self.db.headers[col]}")
        # Current page keeps AutoFit responsive on million-row files.
        for _, _, vals, _ in self.page_rows:
            if col < len(vals):
                max_chars = max(max_chars, min(80, len(str(vals[col]).replace("\n", " "))))
        self.col_widths[col] = max(55, min(600, 16 + max_chars * 7))
        self.grid.render()

    def freeze_columns_dialog(self):
        if not self.db.headers:
            return
        count = simpledialog.askinteger(
            APP_NAME,
            "Freeze how many columns from the left? Enter 0 to unfreeze.",
            initialvalue=self.freeze_cols,
            minvalue=0,
            maxvalue=len(self.db.headers),
            parent=self,
        )
        if count is None:
            return
        self.freeze_cols = count
        self.grid.redraw_overlays()
        self.update_status_selection()

    # ---------- Undo / redo ----------
    def push_undo(self, action):
        pass  # Actual database writes are recorded by SQLite triggers.

    def history_edit(self,label,fn):
        if not self.db.conn: return
        if getattr(self.db,"history",None) is None:
            self.db.history=DiskHistory(self.db)
        try:
            return self.db.history.run(label,fn)
        except Exception as exc:
            self.refresh_page()
            messagebox.showerror(APP_NAME,f"{label} failed; changes rolled back: {exc}",parent=self)

    def history_step(self,redo=False):
        h=getattr(self.db,"history",None)
        if not h: return
        try:
            label=h.step(redo)
            if label is None: return
            self.filter_spec=None
            total=self.db.row_count()
            self.active_row=min(self.active_row or 0,total-1) if total else None
            self.active_col=max(0,min(self.active_col,len(self.db.headers)-1))
            self.sel_anchor=self.sel_end=(self.active_row,self.active_col) if self.active_row is not None and self.db.headers else None
            self.ensure_column_widths(); self.freeze_cols=min(self.freeze_cols,len(self.db.headers))
            self.mark_modified(); self.refresh_page()
            self.status_var.set(("Redo: " if redo else "Undo: ")+label)
        except Exception as exc:
            messagebox.showerror(APP_NAME,str(exc),parent=self)

    def undo(self): self.history_step(False)
    def redo(self): self.history_step(True)

    # ---------- Structure ----------
    def _formula_progress(self, prefix):
        last_ui = [0.0]
        def progress(rows, formulas):
            now = time.time()
            if now - last_ui[0] > 0.15:
                self.status_var.set(f"{prefix}... scanned {rows:,} formula rows, adjusted {formulas:,} formulas")
                self.update_idletasks()
                last_ui[0] = now
        return progress

    def insert_quantity(self, axis, before=True, index=None):
        if not self.db.conn or not self.structural_edit_allowed():
            return
        rect = self.normalized_selection()
        if index is None:
            if rect:
                low, high = (rect[0],rect[2]) if axis=="row" else (rect[1],rect[3])
                index = low if before else high+1
            else:
                index = self.db.row_count() if axis=="row" else len(self.db.headers)
        noun = "rows" if axis=="row" else "columns"
        count = simpledialog.askinteger(APP_NAME, f"Number of {noun} to insert:", minvalue=1, parent=self)
        if count is not None:
            self.edit_structure_span(axis,index,count,"insert")

    def edit_structure_span(self, axis, index, count, operation):
        if not self.db.conn or not self.structural_edit_allowed():
            return
        db = self.db
        total = db.row_count() if axis == "row" else len(db.headers)
        if count < 1 or index < 0 or index > total or (operation == "delete" and index + count > total):
            return
        # Keep existing single-column naming dialog and single-row behavior.
        if count == 1:
            if axis == "row":
                self.active_row = index if operation == "delete" or index < total else (total-1 if total else None)
                if operation == "delete": return self.delete_row()
                return self.add_row(before=index < total)
            self.active_col = min(index, max(0,total-1))
            if operation == "delete": return self.delete_column()
            return self.add_column(before=index < total)
        if operation == "delete" and axis == "col" and count == total:
            messagebox.showinfo(APP_NAME, "Keep at least one column.", parent=self)
            return
        if not messagebox.askyesno(APP_NAME, f"{operation.title()} {count:,} {axis == 'row' and 'rows' or 'columns'}? This is one undoable operation.", parent=self):
            return
        def apply():
            self.set_busy(True, f"{operation.title()} {count:,} {axis}s...")
            try:
                if axis == "row":
                    db.rebalance_sort_keys()
                    if operation == "delete":
                        db.conn.execute("DELETE FROM rows WHERE sort_key >= ? AND sort_key < ?", (index,index+count))
                        db.conn.execute("UPDATE rows SET sort_key=sort_key-? WHERE sort_key>=?",(count,index+count))
                    else:
                        db.conn.execute("UPDATE rows SET sort_key=sort_key+? WHERE sort_key>=?",(count,index))
                        blank = json.dumps([""]*len(db.headers))
                        db.conn.executemany("INSERT INTO rows(sort_key,data) VALUES (?,?)", ((float(i),blank) for i in range(index,index+count)))
                    db.dense_keys = True
                else:
                    old_width = len(db.headers)
                    cursor = db.conn.execute("SELECT id,data FROM rows ORDER BY id")
                    while True:
                        batch = cursor.fetchmany(1000)
                        if not batch: break
                        updates = []
                        for rid, raw in batch:
                            values = json.loads(raw)
                            values.extend([""]*max(0,old_width-len(values)))
                            if operation == "insert": values[index:index] = [""]*count
                            else: del values[index:index+count]
                            updates.append((json.dumps(values,ensure_ascii=False),rid))
                        db.conn.executemany("UPDATE rows SET data=? WHERE id=?",updates)
                    if operation == "insert":
                        db.headers[index:index] = [excel_col_name(i) for i in range(index,index+count)]
                    else:
                        del db.headers[index:index+count]
                db.rewrite_formulas(axis,index,operation,count=count,progress=self._formula_progress("Updating references"))
                db.conn.commit()
            finally:
                self.set_busy(False)
        # One atomic history transaction for the entire span.
        def finish():
            apply()
            self.active_row = min(index if axis=="row" else (self.active_row or 0),db.row_count()-1) if db.row_count() else None
            self.active_col = min(index if axis=="col" else self.active_col,max(0,len(db.headers)-1))
            self.sel_anchor = self.sel_end = (self.active_row,self.active_col) if self.active_row is not None and db.headers else None
            self.ensure_column_widths()
            self.mark_modified()
            self.refresh_page()
        return self.history_edit(f"{operation.title()} {count} {axis}s",finish)

    def add_row(self, before=False):
        if not self.db.conn or not self.structural_edit_allowed():
            return
        index = self.db.row_count() if self.active_row is None else self.active_row + (0 if before else 1)
        try:
            self.set_busy(True, f"Inserting row {index + 1:,} and updating formulas...")
            self.db.rewrite_formulas("row", index, "insert", progress=self._formula_progress("Updating row references"))
            self.db.insert_row_snapshot_at(index, [""] * len(self.db.headers))
            self.db.rebalance_sort_keys()
            self.push_undo({"type": "add_row", "label": "Insert row", "index": index})
            self.mark_modified()
            self.goto_cell(index, min(self.active_col, max(0, len(self.db.headers) - 1)))
            self.refresh_page()
        except Exception as exc:
            if self.db.conn.grouped: raise
            messagebox.showerror(APP_NAME, f"Could not insert row:\n\n{exc}")
        finally:
            self.set_busy(False)

    def delete_row(self):
        if not self.db.conn or self.active_row is None or not self.structural_edit_allowed():
            return
        index = self.active_row
        try:
            self.set_busy(True, f"Deleting row {index + 1:,} and updating formulas...")
            values = self.db.delete_row_by_display_index(index)
            if values is None:
                return
            self.db.rebalance_sort_keys()
            changes, count = self.db.rewrite_formulas(
                "row", index, "delete", progress=self._formula_progress("Updating row references"), capture=False
            )
            if changes is not None:
                self.push_undo({
                    "type": "delete_row", "label": "Delete row", "index": index,
                    "values": values, "formula_changes": changes,
                })
            else:
                self.undo_stack.clear()
                self.redo_stack.clear()
                self.status_var.set("Row deleted; recorded in disk-backed history.")
            self.mark_modified()
            total = self.db.row_count()
            if total:
                self.active_row = min(index, total - 1)
                self.sel_anchor = self.sel_end = (self.active_row, min(self.active_col, len(self.db.headers) - 1))
            else:
                self.active_row = None
                self.sel_anchor = self.sel_end = None
            self.refresh_page()
        except Exception as exc:
            if self.db.conn.grouped: raise
            messagebox.showerror(APP_NAME, f"Could not delete row:\n\n{exc}")
        finally:
            self.set_busy(False)

    def add_column(self, before=False):
        if not self.db.conn or not self.structural_edit_allowed():
            return
        name = simpledialog.askstring(APP_NAME, "New column name (blank = automatic):", parent=self)
        if name is None:
            return
        idx = min(len(self.db.headers), self.active_col + (0 if before else 1) if self.db.headers else 0)
        try:
            self.set_busy(True, f"Inserting column {excel_col_name(idx)} and updating formulas...")
            self.db.insert_column(idx, name)
            self.db.rewrite_formulas("col", idx, "insert", progress=self._formula_progress("Updating column references"))
            self.col_widths.insert(idx, COL_WIDTH)
            actual_name = self.db.headers[idx]
            self.push_undo({"type": "add_col", "label": "Insert column", "index": idx, "name": actual_name})
            self.mark_modified()
            if self.active_row is None and self.db.row_count():
                self.active_row = 0
            self.active_col = idx
            if self.active_row is not None:
                self.sel_anchor = self.sel_end = (self.active_row, idx)
            self.refresh_page()
        except Exception as exc:
            if self.db.conn.grouped: raise
            messagebox.showerror(APP_NAME, f"Could not insert column:\n\n{exc}")
        finally:
            self.set_busy(False)

    def rename_column(self, col):
        if not (0 <= col < len(self.db.headers)):
            return
        old = self.db.headers[col]
        new = simpledialog.askstring(APP_NAME, f"Rename column {excel_col_name(col)}:", initialvalue=old, parent=self)
        if not new or new.strip() == old:
            return
        self.db.rename_column(col, new)
        self.push_undo({"type": "rename_col", "label": "Rename column", "index": col, "before": old, "after": new.strip()})
        self.mark_modified()
        self.refresh_page()

    def delete_column(self):
        if not self.db.conn or not self.db.headers or not self.structural_edit_allowed():
            return
        col = max(0, min(self.active_col, len(self.db.headers) - 1))
        label = self.db.headers[col]
        if not messagebox.askyesno(
            APP_NAME,
            f"Delete column {excel_col_name(col)} ({label}) from every row?\n\n"
            "References to this column will be rewritten. This operation can be undone using disk-backed history.",
            parent=self,
        ):
            return
        try:
            self.set_busy(True, f"Deleting column {excel_col_name(col)}...")
            last_ui = [0.0]
            def progress(n):
                now = time.time()
                if now - last_ui[0] > 0.15:
                    self.status_var.set(f"Deleting column... processed {n:,} rows")
                    self.update_idletasks()
                    last_ui[0] = now

            self.db.delete_column(col, progress=progress)
            self.db.rewrite_formulas("col", col, "delete", progress=self._formula_progress("Updating column references"))
            self.undo_stack.clear()
            self.redo_stack.clear()
            if col < len(self.col_widths):
                self.col_widths.pop(col)
            self.freeze_cols = min(self.freeze_cols, len(self.db.headers))
            self.active_col = max(0, min(col, len(self.db.headers) - 1))
            if self.active_row is not None and self.db.headers:
                self.sel_anchor = self.sel_end = (self.active_row, self.active_col)
            self.mark_modified()
            self.refresh_page()
        except Exception as exc:
            if self.db.conn.grouped: raise
            messagebox.showerror(APP_NAME, f"Could not delete column:\n\n{exc}")
        finally:
            self.set_busy(False)

    # ---------- Save ----------
    def save_csv(self):
        if not self.db.conn:
            return
        if not self.db.source_path:
            return self.save_as()
        self._save_to(self.db.source_path)

    def save_as(self):
        if not self.db.conn:
            return
        initial = Path(self.db.source_path).name if self.db.source_path else "matrix.csv"
        path = filedialog.asksaveasfilename(
            title="Save CSV",
            defaultextension=".csv",
            initialfile=initial,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if path:
            self._save_to(path)

    def _save_to(self, path):
        try:
            self.set_busy(True, f"Saving {Path(path).name}...")
            last_ui = [0.0]

            def progress(n):
                now = time.time()
                if now - last_ui[0] > 0.15:
                    self.status_var.set(f"Saving... {n:,} rows written")
                    self.update_idletasks()
                    last_ui[0] = now

            count = self.db.save_csv(path, progress=progress)
            self.mark_saved()
            self.status_var.set(f"Saved {count:,} rows to {Path(path).name}")
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not save file:\n\n{exc}")
        finally:
            self.set_busy(False)

    # ---------- Paging ----------
    def first_page(self):
        self.page_offset = 0
        self.refresh_page()

    def prev_page(self):
        self.page_offset = max(0, self.page_offset - self.page_size)
        self.refresh_page()

    def next_page(self):
        total = self.view_row_count()
        if self.page_offset + self.page_size < total:
            self.page_offset += self.page_size
            self.refresh_page()

    def last_page(self):
        total = self.view_row_count()
        if total:
            self.page_offset = max(0,total-self.page_size) if self.virtual_mode else ((total - 1) // self.page_size) * self.page_size
            self.refresh_page()

    def change_page_size(self, event=None):
        self.virtual_mode = self.page_size_combo.get() == "All rows"
        self.grid.canvas.yview_moveto(0)
        try:
            self.page_size = int(self.page_size_combo.get())
        except ValueError:
            self.page_size = PAGE_SIZE_DEFAULT
        if self.active_row is not None and self.filter_spec:
            pos = self.db.filtered_view_position_for_base_index(self.active_row, self.filter_spec)
            self.page_offset = ((pos or 0) // self.page_size) * self.page_size
        elif self.active_row is not None:
            self.page_offset = (self.active_row // self.page_size) * self.page_size
        else:
            self.page_offset = (self.page_offset // self.page_size) * self.page_size
        self.refresh_page()

    def _confirm_discard(self):
        if not self.modified:
            return True
        choice = messagebox.askyesnocancel(APP_NAME, "Save changes before continuing?", parent=self)
        if choice is None:
            return False
        if choice:
            self.save_csv()
            return not self.modified
        return True

    def on_close(self):
        if not self._confirm_discard():
            return
        self.db.close()
        self.destroy()


def _journal_method(name,label):
    original=getattr(CsvEditorApp,name)
    def wrapped(self,*args,**kwargs):
        return self.history_edit(label,lambda: original(self,*args,**kwargs))
    setattr(CsvEditorApp,name,wrapped)
for _name,_label in [("replace_rect","Edit cells"),("bulk_transform","Bulk edit"),("add_row","Insert row"),("delete_row","Delete row"),("add_column","Insert column"),("delete_column","Delete column"),("rename_column","Rename column"),("sort_active_column","Sort")]:
    _journal_method(_name,_label)


if __name__ == "__main__":
    app = CsvEditorApp()
    app.mainloop()
