import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import app_preferences as prefs
from csv_matrix_editor import CsvEditorApp,ROW_HEADER_WIDTH as RH

class AppPreferencesTest(unittest.TestCase):
    def test_atomic_preferences(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'prefs.json'; self.assertEqual(prefs.load(path),prefs.DEFAULTS)
            data=dict(prefs.DEFAULTS,page_size='250',formula_results=False,recovery_enabled=False)
            prefs.save(path,data);self.assertEqual(prefs.load(path),data)
            original=path.read_bytes()
            with self.assertRaises(ValueError):prefs.save(path,dict(data,page_size='99999999'))
            self.assertEqual(path.read_bytes(),original)
    def test_gui_preferences_and_filter_button(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'LARGECSVEDIT_SETTINGS_PATH':str(Path(d)/'prefs.json')}):
            a=CsvEditorApp();a.update()
            try:
                a.show_formula_values_var.set(False);a.recovery_enabled=False;a.page_size_combo.set('250');a.change_page_size();a.save_preferences()
                a.db.import_matrix_rows([['2','x'],['3','y']],['Torque','Gear']);a.refresh_page();a.goto_cell(0,0)
                with patch.object(a,'filter_dialog') as dialog:
                    a.grid.on_click(SimpleNamespace(x=RH+a.column_width(0)-15,y=5,state=0));dialog.assert_called_once_with(0)
                self.assertEqual(prefs.load(a.preferences_path)['page_size'],'250')
            finally:
                a.store_tab()
                for state in a._tabs.values():state['db'].close()
                a.destroy()
            b=CsvEditorApp();b.update()
            try:
                self.assertFalse(b.recovery_enabled);self.assertFalse(b.show_formula_values_var.get());self.assertFalse(b.virtual_mode);self.assertEqual(b.page_size_combo.get(),'250')
                b.reset_preferences();self.assertTrue(b.virtual_mode);self.assertTrue(b.recovery_enabled)
            finally:
                b.store_tab()
                for state in b._tabs.values():state['db'].close()
                b.destroy()
if __name__=='__main__':unittest.main()
