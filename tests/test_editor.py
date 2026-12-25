import tempfile
import unittest
from pathlib import Path

from editor_tools import EditorHistory, PreviewServer, matching_items, read_expansion, write_expansion


class EditorToolsTests(unittest.TestCase):
    def test_undo_redo_and_diverging_edit(self):
        history = EditorHistory(('初始',))
        history.record(('改名',))
        history.record(('排序',))
        self.assertEqual(history.undo(), ('改名',))
        self.assertEqual(history.undo(), ('初始',))
        self.assertFalse(history.dirty)
        self.assertEqual(history.redo(), ('改名',))
        history.record(('另一种排序',))
        self.assertFalse(history.can_redo)
        self.assertTrue(history.dirty)

    def test_search_by_display_name_or_filename_ignores_case(self):
        rows = [('电子通信', '电子通信'), ('计算机/AI.md', '人工智能'), ('计算机/Git.md', 'Git')]
        self.assertEqual(matching_items(rows, ' ai '), ['计算机/AI.md'])
        self.assertEqual(matching_items(rows, '智能'), ['计算机/AI.md'])
        self.assertEqual(matching_items(rows, '不存在'), [])

    def test_expansion_survives_a_restart_and_bad_json_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '.tele' / 'expanded.json'
            self.assertEqual(read_expansion(path), {})
            write_expansion(path, {'计算机': True, '英语': False})
            self.assertEqual(read_expansion(path), {'计算机': True, '英语': False})
            path.write_text('{', 'utf8')
            self.assertEqual(read_expansion(path), {})

    def test_missing_site_environment_reports_setup_instructions(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = PreviewServer(tmp)
            with self.assertRaisesRegex(FileNotFoundError, 'env'):
                server.start()
            server.stop()
