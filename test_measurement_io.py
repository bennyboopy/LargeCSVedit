"""Native library fixture tests; require the optional acquisition dependencies."""
import unittest, tempfile, importlib.util
from pathlib import Path
from measurement_io import open_channels, parquet_export, parquet_input, can_input


def available(*names):return all(importlib.util.find_spec(n) is not None for n in names)

class FormatTests(unittest.TestCase):
    @unittest.skipUnless(available('pyarrow'),'pyarrow is not installed')
    def test_parquet_roundtrip(self):
        import pyarrow as pa, pyarrow.parquet as pq
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'raw.parquet'; pq.write_table(pa.table({'a':[2,3],'b':[None,2.5]}),p)
            with parquet_input(p) as (headers,rows):self.assertEqual((headers,list(rows)),(['a','b'],[['2',''],['3','2.5']]))
            p=Path(d)/'out.parquet'; parquet_export(p,['Torque','Formula'],iter([['123','=A1*2'],['','']]))
            with parquet_input(p) as (headers,rows):self.assertEqual(list(rows),[['123','=A1*2'],['','']])
    @unittest.skipUnless(available('nptdms'),'npTDMS is not installed')
    def test_tdms_clock(self):
        import numpy as np
        from nptdms import TdmsWriter, ChannelObject
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.tdms'
            with TdmsWriter(p) as writer:writer.write_segment([ChannelObject('G','T',np.array([10.,20.,30.]),properties={'wf_increment':.1,'wf_start_offset':.5,'unit_string':'Nm'})])
            with open_channels(p) as (inventory,read):
                self.assertEqual(len(inventory),1);rows=list(read([0]));self.assertEqual([float(r[4]) for r in rows],[.5,.6,.7]);self.assertEqual(rows[0][6],'Nm');self.assertEqual(float(rows[-1][5]),30)
    @unittest.skipUnless(available('asammdf'),'asammdf is not installed')
    def test_mf4(self):
        import numpy as np
        from asammdf import MDF,Signal
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.mf4'
            with MDF(version='4.10') as m:
                m.append([Signal(samples=np.array([10.,20.,30.]),timestamps=np.array([0.,.1,.2]),name='Torque',unit='Nm')]);m.save(p,overwrite=True)
            with open_channels(p) as (inventory,read):
                i=next(i for i,x in enumerate(inventory) if x.startswith('Torque ['));rows=list(read([i]));self.assertEqual([float(r[5]) for r in rows],[10,20,30]);self.assertEqual(rows[0][6],'Nm')
    @unittest.skipUnless(available('can','cantools'),'python-can/cantools are not installed')
    def test_can_both_formats_and_dbc(self):
        import can
        with tempfile.TemporaryDirectory() as d:
            dbc=Path(d)/'a.dbc';dbc.write_text('VERSION ""\nNS_ :\nBS_:\nBU_: Node\nBO_ 291 Torque: 1 Node\n SG_ Nm : 0|8@1+ (2,0) [0|510] "Nm" Node\n',encoding='utf-8')
            for suffix in ['asc','blf']:
                p=Path(d)/('a.'+suffix)
                with can.Logger(str(p)) as writer:
                    writer.on_message_received(can.Message(timestamp=1700000000,arbitration_id=0x123,is_extended_id=False,data=[10],channel=0))
                    writer.on_message_received(can.Message(timestamp=1700000000.1,arbitration_id=0x124,is_extended_id=False,data=[2],channel=0))
                with can_input(p,dbc) as (headers,rows):
                    rows=list(rows);self.assertEqual(len(rows),2);self.assertEqual(rows[0][2],'0x123');self.assertEqual(rows[0][9],'0A');self.assertEqual(rows[0][-1],'decoded');self.assertIn('20',rows[0][-2]);self.assertEqual(rows[1][-1],'unknown ID')

if __name__=='__main__':unittest.main()
