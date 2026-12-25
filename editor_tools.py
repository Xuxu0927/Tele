"""Navigation editor state and the optional local MkDocs preview."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

import yaml

from navigation import atomic_write


class EditorHistory:
    """Snapshots contain row order and labels only. They never include document contents."""

    def __init__(self, initial):
        self.initial = initial
        self.steps = [initial]
        self.index = 0

    @property
    def dirty(self):
        return self.steps[self.index] != self.initial

    @property
    def can_redo(self):
        return self.index + 1 < len(self.steps)

    def record(self, state):
        if state != self.steps[self.index]:
            self.steps[self.index + 1:] = [state]
            if len(self.steps) > 101:
                del self.steps[0]
            self.index = len(self.steps) - 1

    def undo(self):
        if self.index:
            self.index -= 1
        return self.steps[self.index]

    def redo(self):
        if self.can_redo:
            self.index += 1
        return self.steps[self.index]


def matching_items(rows, query):
    text = query.strip().casefold()
    return [key for key, name in rows
            if text and (text in name.casefold() or text in Path(key).name.casefold())]


def read_expansion(path):
    try:
        state = json.loads(path.read_text('utf8'))
        if isinstance(state, dict):
            return {k: v for k, v in state.items() if isinstance(v, bool)}
    except (OSError, ValueError):
        pass
    return {}


def write_expansion(path, state):
    atomic_write(path, json.dumps(state, ensure_ascii=False).encode('utf8'))


class PreviewServer:
    """Launch only the project's venv, and never stop a server belonging to another window."""

    def __init__(self, project):
        self.project = Path(project)
        self.process = None
        self.temp = None
        self.url = ''

    def start(self):
        if self.process is not None:
            return
        python = self.project / ('env/Scripts/python.exe' if os.name == 'nt' else 'env/bin/python')
        if not python.is_file():
            raise FileNotFoundError('缺少项目 env 环境。请按 README 创建环境并安装 requirements.txt。')
        try:
            cfg = yaml.safe_load((self.project / 'mkdocs.yml').read_text('utf-8-sig'))
        except yaml.YAMLError as exc:
            raise ValueError(f'mkdocs.yml 配置有误：{exc}') from exc
        if not isinstance(cfg, dict) or not isinstance(cfg.get('site_url', ''), str):
            raise ValueError('请检查 mkdocs.yml 和 site_url。')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            address = f'127.0.0.1:{sock.getsockname()[1]}'
        prefix = urlsplit(cfg.get('site_url') or '').path.strip('/')
        self.url = f'http://{address}/' + (prefix + '/' if prefix else '')
        self.temp = tempfile.TemporaryDirectory(prefix='tele-preview-', ignore_cleanup_errors=True)
        self.log = Path(self.temp.name) / 'mkdocs.log'
        env = dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1',
                   TEMP=self.temp.name, TMP=self.temp.name, TMPDIR=self.temp.name)
        # A frozen editor sets its own library search path. External Python needs its own DLLs.
        frozen = os.name == 'nt' and hasattr(sys, '_MEIPASS')
        if frozen:
            import ctypes
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:
            with self.log.open('wb') as stream:
                self.process = subprocess.Popen(
                    [str(python), '-u', '-m', 'mkdocs', 'serve', '--dev-addr', address,
                     '--watch', 'overrides'],
                    cwd=self.project, env=env, stdin=subprocess.DEVNULL, stdout=stream,
                    stderr=subprocess.STDOUT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError:
            self.stop()
            raise
        finally:
            if frozen:
                ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)

    def ready(self):
        if self.process is None:
            return False
        with self.log.open('rb') as stream:
            log = stream.read().decode('utf8', errors='replace')
        if self.process.poll() is not None:
            self.stop()
            raise RuntimeError(log.strip()[-700:] or '预览服务已退出，请检查 env 环境。')
        return 'Serving on ' + self.url in log

    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None
