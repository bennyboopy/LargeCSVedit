import tkinter as tk
import unittest
from matlab_picker import MatlabVariablePicker


class MatlabPickerTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        variables = [{'name': n, 'dims': [1, 100], 'kind': 'numeric', 'simple': True}
                     for n in ('engine/RPM', 'front/Torque', 'rear/Torque', 'time', 'rear/RPM')]
        self.picker = MatlabVariablePicker(self.root, variables, True)
        self.picker.pack()
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_selection_across_searches(self):
        p = self.picker
        self.assertEqual(p.selected_indices(), [])
        p.query.set('TORQUE')
        self.assertEqual(p.tree.get_children(), ('1', '2'))
        p.tree.selection_set('2')
        self.root.update()
        p.query.set('engine rpm')
        self.assertEqual(p.tree.get_children(), ('0',))
        self.assertIn('1 hidden', p.summary.get())
        p.select_all()
        self.root.update()
        self.assertEqual(p.selected_indices(), [0, 2])
        p.query.set('not present')
        self.root.update()
        self.assertEqual(p.tree.get_children(), ())
        self.assertEqual(p.selected_indices(), [0, 2])
        p.query.set('')
        self.root.update()
        self.assertEqual(p.tree.get_children(), ('0', '1', '2', '3', '4'))
        self.assertEqual(set(p.tree.selection()), {'0', '2'})
        p.tree.selection_remove('0')
        self.root.update()
        self.assertEqual(p.selected_indices(), [2])

    def test_select_all_matches_and_clear_hidden(self):
        p = self.picker
        p.query.set('rpm')
        p.select_all()
        p.query.set('torque')
        p.select_all()
        self.root.update()
        self.assertEqual(p.selected_indices(), [0, 1, 2, 4])
        p.clear_selection()
        p.query.set('')
        self.root.update()
        self.assertEqual(p.selected_indices(), [])
        self.assertEqual(p.tree.selection(), ())


if __name__ == '__main__':
    unittest.main()
