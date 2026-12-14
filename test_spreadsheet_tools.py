import unittest
from csv_matrix_editor import CsvDatabase
from spreadsheet_tools import distinct_values,multi_clause,validate_style,present,infer_series,series_value

class SpreadsheetToolsTests(unittest.TestCase):
    def test_multi_filters(self):
        db=CsvDatabase();db.import_matrix_rows([['10','A'],['20','B'],['30','A'],['x','A'],['nan','A'],['','B'],['-5','B'],['25','a']],['Torque','Gear'])
        try:
            spec={'criteria':[{'col':0,'op':'between','value':'15','high':'30'},{'col':1,'op':'selected','values':['A','B']}]}
            self.assertEqual([x[3] for x in db.fetch_filtered_page(0,20,spec)],[1,2])
            self.assertEqual(db.filtered_row_count(spec),2)
            self.assertEqual(db.filtered_view_position_for_base_index(2,spec),1)
            self.assertEqual(db.filtered_base_index_at_view_position(0,spec),1)
            self.assertEqual(distinct_values(db,1,{'criteria':[spec['criteria'][0]]}),(['A','B','a'],False))
            self.assertEqual(db.filtered_row_count({'criteria':[{'col':1,'op':'equals','value':'a'}]}),5)
            self.assertEqual(db.filtered_row_count({'criteria':[{'col':1,'op':'selected','values':["' OR 1=1 --"]}]}),0)
            self.assertEqual(db.row_count(),8)
            with self.assertRaises(ValueError):multi_clause({'criteria':[{'col':0,'op':'between','value':'8','high':'2'}]})
        finally:db.close()
    def test_bounded_distinct(self):
        db=CsvDatabase();db.import_matrix_rows(([str(i)] for i in range(1000)),['X'])
        try:
            vals,limited=distinct_values(db,0);self.assertEqual(len(vals),500);self.assertTrue(limited)
            vals,limited=distinct_values(db,0,search='999');self.assertEqual(vals,['999']);self.assertFalse(limited)
        finally:db.close()
    def test_display_and_series(self):
        style=validate_style(dict(mode='fixed',precision=2,color='red',op='>=',value=10))
        self.assertEqual(present('12.345',style),('12.35','#fce1e1'))
        self.assertEqual(present('nan',style),('nan','white'))
        self.assertEqual(present('=A1',style),('=A1','white'))
        self.assertEqual(present('0.123',validate_style(dict(mode='percent',precision=1)))[0],'12.3%')
        seed=infer_series(['0.1','0.2','0.3']);self.assertEqual(series_value(seed,3),'0.4');self.assertEqual(series_value(seed,-1),'0.0')
        self.assertIsNone(infer_series(['1','2','4']));self.assertIsNone(infer_series(['1','=A1']));self.assertIsNone(infer_series(['1e99999999','2']))
if __name__=='__main__':unittest.main()
