import json
import sqlite3

class WorkingConnection(sqlite3.Connection):
    grouped=False
    def commit(self):
        if not self.grouped: super().commit()

class DiskHistory:
    def __init__(self,db):
        self.db=db; self.conn=db.conn
        self.conn.executescript('''
        CREATE TABLE history_control(active INTEGER);
        INSERT INTO history_control VALUES(0);
        CREATE TABLE history_ops(id INTEGER PRIMARY KEY, label TEXT, before_meta TEXT, after_meta TEXT, applied INTEGER);
        CREATE TABLE history_rows(seq INTEGER PRIMARY KEY, op INTEGER, rid INTEGER, old_key REAL, old_data TEXT, new_key REAL, new_data TEXT);
        CREATE INDEX history_op ON history_rows(op,seq);
        CREATE TRIGGER history_insert AFTER INSERT ON rows WHEN (SELECT active FROM history_control)>0 BEGIN
          INSERT INTO history_rows(op,rid,new_key,new_data) VALUES((SELECT active FROM history_control),new.id,new.sort_key,new.data); END;
        CREATE TRIGGER history_delete AFTER DELETE ON rows WHEN (SELECT active FROM history_control)>0 BEGIN
          INSERT INTO history_rows(op,rid,old_key,old_data) VALUES((SELECT active FROM history_control),old.id,old.sort_key,old.data); END;
        CREATE TRIGGER history_update AFTER UPDATE ON rows WHEN (SELECT active FROM history_control)>0 AND (old.sort_key IS NOT new.sort_key OR old.data IS NOT new.data) BEGIN
          INSERT INTO history_rows(op,rid,old_key,old_data,new_key,new_data) VALUES((SELECT active FROM history_control),old.id,old.sort_key,old.data,new.sort_key,new.data); END;
        ''')
    def meta(self): return json.dumps([self.db.headers,self.db.dense_keys])
    def restore_meta(self,text): self.db.headers,self.db.dense_keys=json.loads(text)
    def run(self,label,fn):
        c=self.conn
        if c.grouped: return fn()
        before=self.meta(); c.execute('BEGIN IMMEDIATE'); c.grouped=True
        try:
            op=c.execute('SELECT coalesce(max(id),0)+1 FROM history_ops').fetchone()[0]
            c.execute('UPDATE history_control SET active=?',(op,))
            result=fn(); after=self.meta()
            changed=c.execute('SELECT 1 FROM history_rows WHERE op=? LIMIT 1',(op,)).fetchone()
            c.execute('UPDATE history_control SET active=0')
            if changed or before!=after:
                c.execute('DELETE FROM history_rows WHERE op IN (SELECT id FROM history_ops WHERE applied=0)')
                c.execute('DELETE FROM history_ops WHERE applied=0')
                c.execute('INSERT INTO history_ops VALUES(?,?,?,?,1)',(op,label,before,after))
                c.execute('DELETE FROM history_rows WHERE op IN (SELECT id FROM history_ops ORDER BY id DESC LIMIT -1 OFFSET 100)')
                c.execute('DELETE FROM history_ops WHERE id IN (SELECT id FROM history_ops ORDER BY id DESC LIMIT -1 OFFSET 100)')
            c.grouped=False; c.commit(); return result
        except BaseException:
            c.grouped=False; c.rollback(); self.restore_meta(before); raise
    def step(self,redo=False):
        c=self.conn
        item=c.execute('SELECT id,label,before_meta,after_meta FROM history_ops WHERE applied=? ORDER BY id '+('ASC' if redo else 'DESC')+' LIMIT 1',(0 if redo else 1,)).fetchone()
        if not item: return None
        op,label,before,after=item; prior=self.meta()
        try:
            c.execute('BEGIN IMMEDIATE')
            key,data=('new_key','new_data') if redo else ('old_key','old_data')
            cursor=c.execute(f'SELECT rid,{key},{data} FROM history_rows WHERE op=? ORDER BY seq '+('ASC' if redo else 'DESC'),(op,))
            while True:
                batch=cursor.fetchmany(1000)
                if not batch: break
                for rid,k,d in batch:
                    if d is None: c.execute('DELETE FROM rows WHERE id=?',(rid,))
                    else: c.execute('INSERT INTO rows(id,sort_key,data) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET sort_key=excluded.sort_key,data=excluded.data',(rid,k,d))
            self.restore_meta(after if redo else before)
            c.execute('UPDATE history_ops SET applied=? WHERE id=?',(int(redo),op)); c.commit(); return label
        except BaseException:
            c.rollback(); self.restore_meta(prior); raise
