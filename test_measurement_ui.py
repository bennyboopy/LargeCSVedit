import unittest, tempfile
from pathlib import Path
from csv_matrix_editor import CsvEditorApp
from measurement_alignment import csv_groups,aligned_rows
from measurement_io import LONG_HEADERS,channel_inventory,channel_alignment_groups,extract_channel
from measurement_units import convert

class AcquisitionUITest(unittest.TestCase):
    def test_long_channel_alignment_and_extraction(self):
        app=CsvEditorApp();app.update()
        try:
            rows=[['Torque','0','1','1','0','10','Nm','origin','1','run.mf4'],['Torque','0','1','2','1','20','Nm','origin','0','run.mf4'],['Torque','0','1','3','2','30','Nm','origin','1','run.mf4'],['RPM','1','2','1','0','1000','rpm','origin','1','run.mf4'],['RPM','1','2','2','2','1200','rpm','origin','1','run.mf4']]
            app.db.import_matrix_rows(rows,LONG_HEADERS);app.refresh_page()
            keys=channel_inventory(app.db);self.assertEqual(len(keys),2)
            torque=next(k for k in keys if k[0]=='Torque'); rpm=next(k for k in keys if k[0]=='RPM')
            self.assertEqual([r[3] for r in extract_channel(app.db,torque,2)],['1','3'])
            h,g=channel_alignment_groups(app.db,[torque,rpm],[0,0]);out=list(aligned_rows(g,'linear','union',tolerance=1))
            self.assertEqual(out[1][1],''); self.assertEqual(float(out[1][2]),1100)
            self.assertEqual(app.db.row_count(),5)
        finally:
            app.store_tab()
            for state in app._tabs.values():state['db'].close()
            app.destroy()

    def test_unit_conversions(self):
        self.assertAlmostEqual(float(convert('1','Torque','lb-ft','Nm')),1.3558179483314004)
        self.assertAlmostEqual(float(convert('32','Temperature','degF','degC')),0,places=10)
        self.assertAlmostEqual(float(convert('60','Rotation speed','rpm','rad/s')),6.283185307179586)
        self.assertEqual(convert('','Speed','mph','m/s'),'')
        with self.assertRaises(ValueError):convert('=A1','Torque','Nm','lb-ft')

    def test_new_tab_and_transactional_failure(self):
        app=CsvEditorApp();app.update()
        try:
            app.db.import_matrix_rows([['5']],['Original']);app.refresh_page();app.goto_cell(0,0)
            original=app.db
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/'a.csv';p.write_text('T,X\n0,10\n1,20\n')
                h,g=csv_groups([p],[0],[0]);self.assertTrue(app.import_measurement_rows('Derived',h,aligned_rows(g)))
                self.assertIsNot(app.db,original);self.assertEqual(app.raw_cell_by_position(1,1),'20');self.assertEqual(original.get_row_by_display_index(0)[2],['5'])
                self.assertEqual(len(app.notebook.tabs()),2);current=app.db
                def broken():
                    yield ['123'];raise ValueError('bad input')
                with self.assertRaises(ValueError):app.import_measurement_rows('Broken',['x'],broken())
                self.assertIs(app.db,current);self.assertEqual(len(app.notebook.tabs()),2)
        finally:
            app.store_tab()
            for state in app._tabs.values():state['db'].close()
            app.destroy()

if __name__=='__main__':unittest.main()
