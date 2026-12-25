"""Read-only preflight and post-build checks for Tele. Run from the project root."""

import argparse
from collections import Counter
from functools import lru_cache
import io
import os
from pathlib import Path
import posixpath
import re
import subprocess
from urllib.parse import unquote, urlsplit
import zipfile

import markdown
from mkdocs.structure.files import File
from selectolax.lexbor import LexborHTMLParser
import yaml


def check_navigation(nav, pages):
    counts = Counter()
    errors = []

    def visit(items):
        for item in items:
            if isinstance(item, dict) and len(item) == 1:
                item = next(iter(item.values()))
            if isinstance(item, list):
                visit(item)
            elif isinstance(item, str):
                url = urlsplit(item)
                if not url.scheme and not url.netloc and url.path.lower().endswith('.md'):
                    counts[unquote(url.path)] += 1
            else:
                errors.append(f'无效导航项 {item!r}')

    visit(nav)
    errors.extend(f'遗漏文章 {path}' for path in sorted(pages - counts.keys()))
    errors.extend(f'失效导航 {path}' for path in sorted(counts.keys() - pages))
    errors.extend(f'重复导航 {path} × {count}' for path, count in counts.items() if count > 1)
    return errors


@lru_cache(maxsize=512)
def resources(text):
    # Render first so that example links and comments inside code aren't mistaken for content.
    html = markdown.markdown(text, extensions=['fenced_code', 'tables', 'md_in_html'])
    doc = LexborHTMLParser(html)
    headings = {h.text(strip=True) for h in doc.css('h1,h2,h3,h4,h5,h6')}
    links = {node.attributes.get('href') or node.attributes.get('src')
             for node in doc.css('a[href], img[src], iframe[src], video[src], source[src]')}
    return headings, links - {None, ''}


def change_report(before, after):
    added = after.keys() - before.keys()
    removed = before.keys() - after.keys()
    changed = sorted(k for k in before.keys() & after.keys() if before[k] != after[k])
    lines = [f'文章新增 {len(added)} · 修改 {len(changed)} · 删除 {len(removed)}']
    lines.extend(f'新增文章 {k}' for k in sorted(added))
    lines.extend(f'删除文章 {k}' for k in sorted(removed))
    for path in changed:
        old, new = before[path], after[path]
        headings, links = resources(old)
        current, targets = resources(new)
        lines.append(f'{path}  资源 +{len(targets - links)} / -{len(links - targets)}')
        lines.extend(f'  移除章节 {name}' for name in sorted(headings - current))
        lines.extend(f'  移除资源 {url}' for url in sorted(links - targets))
        if len(old.strip()) >= 100 and len(new.strip()) < len(old.strip()) * 0.6:
            lines.append(f'  正文缩短超过 40%（{len(old.strip())} → {len(new.strip())} 字符）')
    return lines


def merge_losses(base, branch, merged):
    """Check what the branch introduced, even when the first-parent diff is empty."""
    kept = {url for text in merged.values() for url in resources(text)[1]}
    missing = []
    for path, text in branch.items():
        if text == base.get(path):
            continue
        added = resources(text)[1] - resources(base.get(path, ''))[1]
        missing.extend(f'{path} 缺少分支新增资源 {url}' for url in sorted(added - kept))
    return missing


def git(*args):
    return subprocess.check_output(['git', *args])


@lru_cache(maxsize=12)
def snapshot(revision):
    data = git('archive', '--format=zip', revision, '--', ':(glob,icase)docs/**/*.md')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name[5:]: archive.read(name).decode('utf-8-sig').replace('\r\n', '\n')
                for name in archive.namelist() if name.lower().endswith('.md')}


def review_history(base, current):
    if not re.fullmatch(r'[0-9a-fA-F]{7,40}|HEAD(?:\^|~\d+)?', base):
        raise ValueError('比较基准必须为 Git 提交号或 HEAD。')
    if not base.strip('0'):
        return ['首次发布，无上一版可比较。'], []
    lines = change_report(snapshot(base), current)
    errors = []
    merges = git('rev-list', '--merges', '--parents', f'{base}..HEAD').decode().splitlines()
    for row in merges:
        merge, first, *others = row.split()
        combined = snapshot(merge)
        for other in others:
            common = git('merge-base', first, other).decode().strip()
            for parent in (first, other):
                ancestor, branch = snapshot(common), snapshot(parent)
                lost = set(merge_losses(ancestor, branch, combined))
                if lost:
                    for loss in lost.intersection(merge_losses(ancestor, branch, current)):
                        errors.append(f'合并 {merge[:8]} · {loss}')
    return lines, sorted(set(errors))


def check_output(site, paths, config):
    errors = set()
    destinations = {}
    docs = {}
    prefix = urlsplit(config.get('site_url') or '/').path.rstrip('/') + '/'
    for path in sorted(paths):
        dest = File(path, None, str(site), config.get('use_directory_urls', True)).dest_uri
        if dest in destinations:
            errors.add(f'输出路径冲突 {dest} · {destinations[dest]} 与 {path}')
        destinations[dest] = path
        file = site / dest
        if not file.is_file():
            errors.add(f'缺少生成页面 {dest}')
            continue
        doc = LexborHTMLParser(file.read_text('utf8'))
        docs[dest] = doc
        if len(doc.css('article h1')) != 1:
            errors.add(f'{path} 正文应恰有一个一级标题')
    anchors = {name: {n.attributes['id'] for n in doc.css('[id]')} for name, doc in docs.items()}
    for name, doc in docs.items():
        for node in doc.css('a[href], img[src], script[src], link[rel=stylesheet][href], iframe[src], source[src]'):
            href = node.attributes.get('href') or node.attributes.get('src') or ''
            url = urlsplit(href)
            if url.scheme or url.netloc or not href:
                continue
            path = unquote(url.path)
            if path.startswith('/'):
                if not path.startswith(prefix):
                    errors.add(f'{name} 站点路径应以 {prefix} 开头 · {href}')
                    continue
                target = path[len(prefix):]
            else:
                target = posixpath.join(posixpath.dirname(name), path) if path else name
            target = posixpath.normpath(target)
            if target.startswith('../') or target == '..':
                errors.add(f'{name} 路径越界 · {href}')
                continue
            if (site / target).is_dir():
                target = posixpath.normpath(posixpath.join(target, 'index.html'))
            if not (site / target).is_file():
                errors.add(f'{name} 失效链接或附件 · {href}')
            elif url.fragment and target in anchors and unquote(url.fragment) not in anchors[target]:
                errors.add(f'{name} 失效锚点 · {href}')
    return sorted(errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='HEAD', help='用于对比内容变化的 Git 提交')
    parser.add_argument('--site', type=Path, help='检查已构建的 HTML 和站内链接')
    args = parser.parse_args()
    config = yaml.safe_load(Path('mkdocs.yml').read_text('utf-8-sig'))
    root = Path(config.get('docs_dir', 'docs'))
    current = {p.relative_to(root).as_posix(): p.read_text('utf-8-sig') for p in root.rglob('*.md')
               if not any(part.startswith('.') for part in p.relative_to(root).parts)}
    errors = check_navigation(config.get('nav') or [], set(current))
    if not current:
        errors.append('未找到任何文章。')
    if args.site:
        errors.extend(check_output(args.site, current, config))
    else:
        report, missing = review_history(args.base, current)
        errors.extend(missing)
        print('\n'.join(report))
        if summary := os.getenv('GITHUB_STEP_SUMMARY'):
            with open(summary, 'a', encoding='utf8') as stream:
                stream.write('## Tele 文档变更\n\n')
                for line in report + errors:
                    stream.write('    ' + line + '\n')
    if errors:
        for error in errors:
            print('检查失败 ·', error)
        raise SystemExit(1)
    print(f'检查通过 · {len(current)} 篇文章 · ' + ('生成页面和站内链接' if args.site else '内容与导航'))


if __name__ == '__main__':
    main()
