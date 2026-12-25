"""Build the 64-bit Windows editor with PyInstaller's legacy error-icon code path."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / 'build' / 'editor'
VERSION = '6.22.3'
SOURCE = f'pyinstaller-{VERSION}'
SHA256 = '05eb2f5615503e72939a7224d68b4aff572c6b0438ee4a17d0a4b481f399362d'


def prepare_source():
    archive = BUILD / f'{SOURCE}.tar.gz'
    if not archive.exists():
        with urlopen(f'https://files.pythonhosted.org/packages/source/p/pyinstaller/{archive.name}',
                     timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise RuntimeError('PyInstaller 源码校验失败。')
        archive.write_bytes(data)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise RuntimeError(f'源码缓存校验失败，请检查 {archive}')
    with tarfile.open(archive) as package:
        files = (m for m in package if m.name.startswith(SOURCE + '/bootloader/')
                 or m.name == SOURCE + '/PyInstaller/_shared_with_waf.py')
        package.extractall(BUILD, members=files, filter='data')

    boot = BUILD / SOURCE / 'bootloader'
    dialog = boot / 'src' / 'pyi_exception_dialog.c'
    text = dialog.read_text('utf8')
    # Use the existing LoadIconW fallback. LoadIconMetric requires COMCTL32 ordinal 380
    # before Python starts, even if an exception dialog is never displayed.
    choice = '#if 0\n    dialog->hErrorIcon = LoadIconW(NULL, IDI_ERROR);'
    if text.count(choice) != 1:
        raise RuntimeError('找不到预期的 PyInstaller 图标兼容分支。')
    dialog.write_text(text.replace(choice, choice.replace('#if 0', '#if 1')), 'utf8', newline='\n')
    return boot


def check_launcher(path):
    import pefile

    with pefile.PE(str(path), fast_load=True) as exe:
        exe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT']])
        if exe.OPTIONAL_HEADER.Subsystem != 2 or exe.FILE_HEADER.Machine != 0x8664:
            raise RuntimeError(f'{path} 不是 x64 Windows 图形程序。')
        for dll in exe.DIRECTORY_ENTRY_IMPORT:
            if dll.dll.lower() == b'comctl32.dll' and any(
                symbol.ordinal == 380 or symbol.name == b'LoadIconMetric' for symbol in dll.imports
            ):
                raise RuntimeError(f'{path} 仍依赖 COMCTL32 序数 380。')


def main():
    gcc = shutil.which('gcc')
    if sys.platform != 'win32' or not gcc or sys.maxsize <= 2**32:
        raise SystemExit('需要 Windows x64、64 位 Python 和 MinGW-w64 GCC。')
    BUILD.mkdir(parents=True, exist_ok=True)
    python = sys.executable
    tools = BUILD / 'packaging'
    if not (tools / f'pyinstaller-{VERSION}.dist-info' / 'METADATA').exists():
        subprocess.run([python, '-m', 'pip', 'install', '--target', str(tools),
                        '--upgrade', f'pyinstaller=={VERSION}'], check=True)
    sys.path.insert(0, str(tools))
    boot = prepare_source()
    win = Path(os.environ['SystemRoot'])
    # Do not accidentally bundle runtime DLLs from other applications on PATH.
    env = dict(os.environ, PATH=os.pathsep.join(map(str, [win / 'System32', win])),
               PYTHONPATH=str(tools), PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1')
    compiler = dict(env, PATH=str(Path(gcc).parent) + os.pathsep + env['PATH'])
    subprocess.run([python, '-B', 'waf', 'configure', 'build_releasew', 'install_releasew',
                    '--gcc', '-j', '4'], cwd=boot, env=compiler, check=True)
    loader = Path('PyInstaller/bootloader/Windows-64bit-intel/runw.exe')
    check_launcher(boot.parent / loader)
    shutil.copyfile(boot.parent / loader, tools / loader)
    # Build into a fresh directory and validate before replacing a working executable.
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        subprocess.run([python, '-B', '-m', 'PyInstaller', '--onefile', '--windowed', '--noupx',
                        '--collect-all', 'customtkinter', '--distpath', tmp, '--specpath', tmp,
                        '--workpath', str(Path(tmp) / 'work'), '--name', 'gui_nav', 'gui_nav.py'],
                       cwd=ROOT, env=env, check=True)
        exe = Path(tmp) / 'gui_nav.exe'
        check_launcher(exe)
        target = BUILD / 'gui_nav.exe'
        os.replace(exe, target)
        print(f'打包并检查完成：{target}')


if __name__ == '__main__':
    main()
