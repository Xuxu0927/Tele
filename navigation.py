"""Manual Markdown navigation saved to the project's mkdocs.yml."""

from collections import Counter
import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

import yaml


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
        self.issues = []
        self._serial = 0

    @staticmethod
    def _natural_sort(value):
        return [int(part) if part.isdigit() else part.casefold() for part in re.split(r'(\d+)', value)]

    def _read_config(self):
        text = self.config_file.read_text(encoding='utf-8-sig')
        try:
            config = yaml.safe_load(text) or {}
        except yaml.YAMLError as error:
            raise ValueError(f'mkdocs.yml 配置有误：{error}') from error
        if not isinstance(config, dict):
            raise ValueError('mkdocs.yml 必须是配置映射。')
        return text, config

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

    def new_group(self, name):
        name = name.strip()
        if not name:
            raise ValueError('分组名称不能为空。')
        self._serial += 1
        return self._node(f'group:{self._serial}', name, 'group')

    def get_merged_tree_data(self):
        if not self.docs_dir.is_dir():
            raise FileNotFoundError(f'找不到目录：{self.docs_dir}')
        _, config = self._read_config()
        history = self._history(config.get('nav') or [])
        disk = self._scan(self.docs_dir)
        self.known_paths = {path for item in history for path in self._references(item)}
        self.meta_map = {}
        self.issues = []
        files = {}
        folders = {}

        def collect(items):
            for key, data in items.items():
                if data['type'] == 'file':
                    files[key] = data
                else:
                    collect(data['children'])

        collect(disk)
        self.scanned = set(files)
        # A category's own index anchors new files, even after cross-category moves.
        def restore(saved, top=False):
            name = saved['name']
            if 'path' in saved:
                target = saved['path']
                url = urlsplit(target)
                key = url.path
                if url.scheme or target.startswith(('/', '#')) or (
                    Path(key).suffix.lower() != '.md' and (self.docs_dir / key).is_file()
                ):
                    return self._node(f'link:{len(self.meta_map)}', name, 'link', path=target)
                if key not in files:
                    self.issues.append(('重复引用：' if key in self.scanned else '失效路径：') + key)
                    return None
                files.pop(key)
                page = self._node(key, name, 'file', path=target)
                folder = key.split('/')[0]
                if top and '/' in key and folder not in folders and refs_count[folder] == 1:
                    return category(folder, name, [page], flatten=True)
                return page

            children = [node for child in saved['children'] if (node := restore(child))]
            if not children:
                return None
            if top:
                folder = next((n['id'].split('/')[0] for n in children
                               if n['id'].endswith('/index.md') and n['id'].count('/') == 1), None)
                refs = {ref.split('/')[0] for ref in self._references(saved)}
                if not folder and len(refs) == 1:
                    candidate = next(iter(refs))
                    if candidate in disk and disk[candidate]['type'] == 'dir' and (
                        name == candidate or refs_count[candidate] == 1
                    ) and candidate + '/index.md' not in self.known_paths:
                        folder = candidate
                if folder and folder not in folders:
                    return category(folder, name, children)
            group = self.new_group(name)
            group['children'] = children
            return group

        def category(key, name, children, flatten=False):
            node = self._node(key, name, 'dir', children=children)
            node['flatten'] = flatten
            folders[key] = node
            return node

        refs_count = Counter(folder for item in history for folder in
                             {ref.split('/')[0] for ref in self._references(item)})
        roots = [node for item in history if (node := restore(item, top=True))]
        for key, data in files.items():
            siblings = roots
            parts = key.split('/')
            for depth, part in enumerate(parts[:-1], 1):
                folder = '/'.join(parts[:depth])
                if folder not in folders:
                    siblings.append(category(folder, part, [], flatten=True))
                siblings = folders[folder]['children']
            is_index = parts[-1] == 'index.md'
            page = self._node(key, '首页' if is_index else data['name'], 'file')
            siblings.insert(0 if is_index else len(siblings), page)
        self._loaded_nav = config.get('nav')
        self._loaded = True
        return roots

    def rename_item(self, item_id, name):
        name = name.strip()
        if not name:
            raise ValueError('显示名称不能为空。')
        node = self.meta_map[item_id]
        changed = [item_id]
        # A folder containing one page is displayed as that page on the site.
        if node.get('flatten') and len(node['children']) == 1 and node['children'][0]['type'] == 'file':
            changed.append(node['children'][0]['id'])
        elif node['type'] == 'file':
            for parent in self.meta_map.values():
                if parent.get('flatten') and len(parent['children']) == 1 and parent['children'][0]['id'] == item_id:
                    changed.append(parent['id'])
                    break
        for changed_id in changed:
            self.meta_map[changed_id]['name'] = name
        return changed

    def preview(self, tree):
        if not self._loaded:
            raise ValueError('请先成功读取目录，再保存导航。')
        seen = set()

        def entries(ids):
            result = []
            for item_id in ids:
                meta = self.meta_map[item_id]
                if meta['type'] in ('file', 'link'):
                    value = meta['path']
                    if meta['type'] == 'file':
                        if item_id in seen or not (self.docs_dir / item_id).is_file():
                            raise ValueError(f'重复或失效的文章：{item_id}，请重新扫描。')
                        seen.add(item_id)
                else:
                    children = tree.get_children(item_id)
                    if not children:
                        raise ValueError(f"「{meta['name']}」为空，请加入文章或移除此分组。")
                    value = entries(children)
                    if meta.get('flatten') and len(children) == 1 and self.meta_map[children[0]]['type'] == 'file':
                        value = self.meta_map[children[0]]['path']
                result.append({meta['name']: value})
            return result

        nav = entries(tree.get_roots())
        if seen != self.scanned:
            raise ValueError('遗漏文章：' + '、'.join(sorted(self.scanned - seen)))
        return nav

    def save_to_yaml(self, tree):
        nav = self.preview(tree)
        original, config = self._read_config()
        if config.get('nav') != self._loaded_nav:
            raise ValueError('导航已被其他程序更改，请重新扫描后再保存。')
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
        temporary = self.config_file.with_name(self.config_file.name + '.tmp')
        try:
            temporary.write_text(contents, encoding='utf-8')
            shutil.copy2(self.config_file, str(self.config_file) + '.bak')
            os.replace(temporary, self.config_file)
            self._loaded_nav = nav
        finally:
            temporary.unlink(missing_ok=True)
        return True
