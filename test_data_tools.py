import unittest
from csv_matrix_editor import CsvDatabase
from disk_history import DiskHistory
from data_tools import sort_columns,regex_find,regex_replace,series
class DataToolsTest(unittest.TestCase):
    def test_regex_wrap_and_undo(self):
        db=CsvDatabase();db.import_matrix_rows([['AA-10','AA-20'],['ab-30','X']],['a','b']);h=DiskHistory(db)
        try:
            self.assertEqual(regex_find(db,r'aa-\d+',0,0),(0,1));self.assertEqual(regex_find(db,r'aa-\d+',0,1),(0,0))
            self.assertEqual(h.run('regex',lambda:regex_replace(db,r'aa-(\d+)',r'ID\1')),2);self.assertEqual(db.get_row_by_display_index(0)[2],['ID10','ID20']);h.step();self.assertEqual(db.get_row_by_display_index(0)[2],['AA-10','AA-20'])
        finally:db.close()
    def test_sort_and_series(self):
        db=CsvDatabase();db.import_matrix_rows([['1','3'],['2','2'],['1','5'],['1','']],['x','y']);h=DiskHistory(db)
        try:
            h.run('sort',lambda:sort_columns(db,[(0,False),(1,True)]));self.assertEqual(db.get_rect(0,0,3,1),[['1','5'],['1','3'],['1',''],['2','2']]);h.step();self.assertEqual(db.get_row_by_display_index(0)[2],['1','3'])
            self.assertEqual(list(series('0.1','0.1',3)),['0.1','0.2','0.3'])
        finally:db.close()
