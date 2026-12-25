from pathlib import Path
import tempfile
import unittest

from site_checks import change_report, merge_losses, check_navigation, check_output


class SiteChecksTests(unittest.TestCase):
    def test_nav_missing_duplicate_and_stale_paths(self):
        nav = [{'文章': [{'首页': 'index.md'}, {'重复': 'index.md'}, {'已失效': 'gone.md'}]},
               {'外站': 'https://example.org/'}]
        errors = '\n'.join(check_navigation(nav, {'index.md', 'AI.md'}))
        for word in ('AI.md', '重复', 'gone.md'):
            self.assertIn(word, errors)

    def test_changes_report_removed_sections_resources_and_shortened_text(self):
        before = {'AI.md': '# AI\n\n## Agent\n\n[x](https://example.org/)\n\n' + '正文' * 100,
                  'old.md': '# 消失', 'other.md': '# 其他'}
        after = {'AI.md': '# AI', 'other.md': '# 其他', 'new.md': '# 新增'}
        report = '\n'.join(change_report(before, after))
        for word in ('old.md', 'new.md', 'Agent', 'https://example.org/', '缩短'):
            self.assertIn(word, report)
        self.assertNotIn('other.md', report)

    def test_report_ignores_examples_in_fenced_code(self):
        before = {'AI.md': '# AI\n\n~~~python\n## 示例\n[x](https://example.org/)\n~~~'}
        report = '\n'.join(change_report(before, {'AI.md': '# AI'}))
        self.assertNotIn('示例', report)
        self.assertNotIn('https://example.org/', report)

    def test_resource_added_on_other_branch_then_dropped_during_merge(self):
        base = {'AI.md': '# AI'}
        left = {'AI.md': '# AI\n\n## Agent\n\n[保留](https://left.example/)'}
        right = {'AI.md': '# AI\n\n## Agent\n\n[丢失](https://right.example/)'}
        lost = '\n'.join(merge_losses(base, right, left))
        self.assertIn('https://right.example/', lost)
        self.assertNotIn('https://left.example/', lost)
        self.assertFalse(merge_losses(base, right, {'moved.md': right['AI.md']}))

    def test_output_checks_relative_links_anchor_attachment_and_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            (site / 'index.html').write_text(
                '<article><h1>首页</h1><a href="AI%20Intro/#agent">AI</a>'
                '<a href="note.pdf">PDF</a><img src="missing.png"></article>', 'utf8')
            page = site / 'AI Intro'
            page.mkdir()
            (page / 'index.html').write_text('<article><h1>A</h1><h1>B</h1></article>', 'utf8')
            paths = {'index.md', 'AI Intro.md'}
            errors = '\n'.join(check_output(site, paths, {}))
            for word in ('#agent', 'note.pdf', 'missing.png', '一级标题'):
                self.assertIn(word, errors)
            (page / 'index.html').write_text('<article><h1 id="agent">AI</h1></article>', 'utf8')
            for name in ('note.pdf', 'missing.png'):
                (site / name).write_bytes(b'demo')
            self.assertEqual(check_output(site, paths, {}), [])
