"""Manual Markdown navigation saved to the project's mkdocs.yml."""

from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

import yaml


@dataclass
class NavigationChanges:
    added: list[str]
    removed: list[str]
    renamed: list[str]
    reordered: bool

    @property
    def summary(self):
        counts = f'新增 {len(self.added)}   移除 {len(self.removed)}   改名 {len(self.renamed)}'
        return counts + ('   顺序有调整' if self.reordered else '')


@dataclass
class NavigationPreview:
    nav: list
    changes: NavigationChanges


def _navigation_changes(before, after):
    """Compare by resource path, including repeated references and directory labels."""
    def flatten(nodes):
        labels, groups = {}, {}
        counts = Counter()

        def visit(items):
            leaves = []
            for node in items:
                if 'path' in node:
                    path = node['path']
                    counts[path] += 1
                    key = (path, counts[path])
                    leaves.append(key)
                    labels[key] = node['name']
                else:
                    children = visit(node['children'])
                    groups[frozenset(children)] = node['name']
                    leaves.extend(children)
            return leaves

        visit(nodes)
        return labels, groups

    old, old_groups = flatten(before)
    new, new_groups = flatten(after)
    renamed = []
    for source, dest in ((old_groups, new_groups), (old, new)):
        for key in source:
            if key in dest and dest[key] != source[key]:
                renamed.append(f'{source[key]} → {dest[key]}')
    return NavigationChanges(
        added=[key[0] for key in new if key not in old],
        removed=[key[0] for key in old if key not in new],
        renamed=renamed,
        reordered=[k for k in old if k in new] != [k for k in new if k in old],
    )


def atomic_write(path, data):
    """Write in the same directory so replacement never exposes partial contents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _save_lock(directory):
    # The operating system releases the lock on close, even on a crash.
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / 'save.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('另一个窗口正在保存，请稍后重新扫描。') from exc
        yield


class NavigationModel:
    IGNORE_NAMES = {
        'assets', 'img', 'images', 'media', 'static', '.git', '.github',
        'site', 'env', 'venv', '__pycache__', 'node_modules', 'mkdocs', 'dist', 'build',
    }
    IGNORE_SUFFIXES = ('.assets', '.images', '_files')

    def __init__(self, docs_dir, config_file):
        self.docs_dir = Path(docs_dir)
        self.config_file = Path(config_file)
        self.meta_map = {}
        self.known_paths = set()
        self._loaded = False

    @staticmethod
    def _natural_sort(value):
        return [int(part) if part.isdigit() else part.casefold() for part in re.split(r'(\d+)', value)]

    def _read_config(self, path=None):
        raw = (path or self.config_file).read_bytes()
        text = raw.decode('utf-8-sig')
        try:
            config = yaml.safe_load(text) or {}
        except yaml.YAMLError as error:
            raise ValueError(f'mkdocs.yml 配置有误：{error}') from error
        if not isinstance(config, dict):
            raise ValueError('mkdocs.yml 必须是配置映射。')
        return raw, config

    def _history(self, entries):
        if not isinstance(entries, list):
            raise ValueError('mkdocs.yml 的 nav 必须是列表。')
        result = []
        for entry in entries:
            if isinstance(entry, str):
                name, value = Path(urlsplit(entry).path).stem, entry
            elif isinstance(entry, dict) and len(entry) == 1:
                name, value = next(iter(entry.items()))
            else:
                raise ValueError(f'无法识别导航项目：{entry}')
            if isinstance(value, list):
                result.append({'name': str(name), 'children': self._history(value)})
            elif isinstance(value, str):
                result.append({'name': str(name), 'path': value.replace(chr(92), '/'), 'children': []})
            else:
                raise ValueError(f'无法识别导航目标：{value}')
        return result

    def _references(self, item):
        if 'path' in item:
            value = item['path']
            if not urlsplit(value).scheme and not value.startswith(('/', '#')):
                yield urlsplit(value).path
        for child in item['children']:
            yield from self._references(child)

    def _scan(self, directory):
        result = {}
        for path in sorted(directory.iterdir(), key=lambda p: self._natural_sort(p.name)):
            if path.name.startswith('.') or path.is_symlink():
                continue
            relative = path.relative_to(self.docs_dir).as_posix()
            if path.is_dir():
                if path.name.casefold() in self.IGNORE_NAMES or path.name.endswith(self.IGNORE_SUFFIXES):
                    continue
                children = self._scan(path)
                if children:
                    result[relative] = {'type': 'dir', 'name': path.name, 'children': children}
            elif path.suffix.lower() == '.md':
                result[relative] = {'type': 'file', 'name': path.stem, 'children': {}}
        return result

    def _node(self, item_id, name, kind, *, path=None, children=None):
        node = {'id': item_id, 'name': name, 'type': kind, 'path': path or item_id,
                'is_new': kind in ('file', 'dir') and not any(
                    known == item_id or known.startswith(item_id + '/') for known in self.known_paths),
                'children': children or []}
        self.meta_map[item_id] = node
        return node

    def _merge(self, history, disk, *, add_new=True):
        result = []
        for saved in history:
            references = list(self._references(saved))
            match = next((key for key in disk if references and all(
                ref == key or ref.startswith(key + '/') for ref in references)), None)
            if match is not None:
                data = disk.pop(match)
                node = self._node(match, saved['name'], data['type'], path=saved.get('path') if data['type'] == 'file' else None)
                if data['type'] == 'dir':
                    children = [saved] if 'path' in saved else saved['children']
                    node['children'] = self._merge(children, data['children'])
                result.append(node)
            elif saved['children']:
                children = self._merge(saved['children'], disk, add_new=False)
                if children:
                    result.append(self._node(f'group:{len(self.meta_map)}', saved['name'], 'group', children=children))
            elif 'path' in saved:
                target = saved['path']
                if urlsplit(target).scheme or target.startswith(('/', '#')) or (
                    Path(urlsplit(target).path).suffix.lower() != '.md' and (self.docs_dir / urlsplit(target).path).is_file()
                ):
                    result.append(self._node(f'link:{len(self.meta_map)}', saved['name'], 'link', path=target))
        if add_new:
            for item_id, data in list(disk.items()):
                node = self._node(item_id, '首页' if Path(item_id).name == 'index.md' else data['name'], data['type'])
                if data['type'] == 'dir':
                    node['children'] = self._merge([], data['children'])
                result.append(node)
            disk.clear()
        return result

    @property
    def state_dir(self):
        return self.config_file.parent / '.tele'

    def backups(self):
        paths = (self.state_dir / 'backups').glob('mkdocs-*.yml')
        return sorted((p for p in paths if re.fullmatch(r'mkdocs-\d{8}-\d{12}\.yml', p.name)),
                      reverse=True)

    @staticmethod
    def _page_paths(items):
        for key, data in items.items():
            if data['type'] == 'file':
                yield key
            else:
                yield from NavigationModel._page_paths(data['children'])

    def get_merged_tree_data(self, backup=None):
        if not self.docs_dir.is_dir():
            raise FileNotFoundError(f'找不到目录：{self.docs_dir}')
        raw, config = self._read_config()
        original = self._history(config.get('nav') or [])
        history = original
        if backup is not None:
            _, old = self._read_config(backup)
            if not isinstance(old.get('nav'), list):
                raise ValueError('此备份没有可恢复的导航。')
            history = self._history(old['nav'])
        disk = self._scan(self.docs_dir)
        scanned = set(self._page_paths(disk))
        known_paths = {path for item in original for path in self._references(item)}
        previous = self.meta_map, self.known_paths
        self.meta_map, self.known_paths = {}, known_paths
        try:
            result = self._merge(history, disk)
        except Exception:
            self.meta_map, self.known_paths = previous
            raise
        self._original, self._history_at_load, self._scanned = raw, original, scanned
        self._loaded = True
        return result

    def rename_item(self, item_id, name):
        name = name.strip()
        if not name:
            raise ValueError('显示名称不能为空。')
        node = self.meta_map[item_id]
        changed = [item_id]
        # A folder containing one page is displayed as that page on the site.
        if node['type'] == 'dir' and len(node['children']) == 1 and node['children'][0]['type'] == 'file':
            changed.append(node['children'][0]['id'])
        elif node['type'] == 'file':
            for parent in self.meta_map.values():
                if parent['type'] == 'dir' and len(parent['children']) == 1 and parent['children'][0]['id'] == item_id:
                    changed.append(parent['id'])
                    break
        for changed_id in changed:
            self.meta_map[changed_id]['name'] = name
        return changed

    def preview(self, tree):
        if not self._loaded:
            raise ValueError('请先成功读取目录，再保存导航。')

        def entries(ids):
            result = []
            for item_id in ids:
                meta = self.meta_map[item_id]
                if meta['type'] in ('file', 'link'):
                    value = meta['path']
                else:
                    children = tree.get_children(item_id)
                    if meta['type'] == 'dir' and len(children) == 1 and self.meta_map[children[0]]['type'] == 'file':
                        value = self.meta_map[children[0]]['path']
                    else:
                        value = entries(children)
                result.append({meta['name']: value})
            return result

        nav = entries(tree.get_roots())
        if not nav:
            raise ValueError('目录为空，已阻止覆盖配置。请检查 docs 目录。')
        expected = self._scanned
        actual = [path for item in self._history(nav) for path in self._references(item)
                  if path.lower().endswith('.md')]
        if set(actual) != expected or len(actual) != len(expected):
            raise ValueError('文章有遗漏或重复，请重新扫描。')
        return NavigationPreview(nav, _navigation_changes(self._history_at_load, self._history(nav)))

    def assert_current(self):
        if not self._loaded or self.config_file.read_bytes() != self._original:
            raise ValueError('mkdocs.yml 已被其他窗口或程序修改。请重新扫描后再保存。')
        if set(self._page_paths(self._scan(self.docs_dir))) != self._scanned:
            raise ValueError('文档路径已经变化，请重新扫描后再保存。')

    def save_to_yaml(self, tree, *, allow_removals=False):
        preview = self.preview(tree)
        if preview.changes.removed and not allow_removals:
            raise ValueError('导航将移除已有条目，请先查看并确认变更。')
        with _save_lock(self.state_dir):
            self.assert_current()
            self._write_nav(preview.nav)
        return True

    def _write_nav(self, nav):
        original = self._original.decode('utf-8-sig')
        config = yaml.safe_load(original) or {}
        document = yaml.compose(original)
        nav_yaml = yaml.safe_dump({'nav': nav}, allow_unicode=True, sort_keys=False)
        lines = original.splitlines(keepends=True)
        nav_key = None
        next_key = len(lines)
        if isinstance(document, yaml.MappingNode):
            for index, (key, _) in enumerate(document.value):
                if key.value == 'nav':
                    nav_key = key.start_mark.line
                    if index + 1 < len(document.value):
                        next_key = document.value[index + 1][0].start_mark.line
                    break
        if nav_key is None:
            contents = original.rstrip() + '\n\n' + nav_yaml
        else:
            contents = ''.join(lines[:nav_key]) + nav_yaml + ''.join(lines[next_key:])
        expected = {**config, 'nav': nav}
        if yaml.safe_load(contents) != expected:
            raise ValueError('保存验证失败，原配置未更改。')
        newline = '\r\n' if '\r\n' in original else '\n'
        if newline != '\n':
            contents = contents.replace('\r\n', '\n').replace('\n', newline)
        encoding = 'utf-8-sig' if self._original.startswith(b'\xef\xbb\xbf') else 'utf-8'
        encoded = contents.encode(encoding)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S%f')
        backup = self.state_dir / 'backups' / f'mkdocs-{stamp}.yml'
        atomic_write(backup, self._original)
        atomic_write(self.config_file.with_name(self.config_file.name + '.bak'), self._original)
        self.assert_current()
        atomic_write(self.config_file, encoded)
        self._original, self._history_at_load = encoded, self._history(nav)
        for old in self.backups()[10:]:
            try:
                old.unlink(missing_ok=True)
            except OSError:
                # Never report a completed configuration write as failed on cleanup.
                pass
