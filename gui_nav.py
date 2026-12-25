import os
import sys
import webbrowser
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import customtkinter as ctk
from editor_tools import EditorHistory, PreviewServer, matching_items, read_expansion, write_expansion
from navigation import NavigationModel

HINT = '同级拖拽排序 · 双击改名 · 右键打开文件 · Ctrl+S 预览变更'


# ================= 配置常量 (Config) =================
class Config:
    # PyInstaller 兼容：_MEIPASS 是打包后的临时解压目录
    if getattr(sys, 'frozen', False):
        BASE_DIR = os.path.dirname(sys.executable)
    else:
        BASE_DIR = os.path.dirname(os.path.abspath(__file__))

    DOCS_DIR = os.path.join(BASE_DIR, 'docs')
    CONFIG_FILE = os.path.join(BASE_DIR, 'mkdocs.yml')

    # UI 样式
    FONT_CFG = ("Microsoft YaHei", 16)
    ROW_HEIGHT = 50
    WIN_SIZE = "620x790"

# ================= 核心逻辑层 (Model) =================
class MkDocsCore(NavigationModel):
    def __init__(self):
        super().__init__(Config.DOCS_DIR, Config.CONFIG_FILE)

# ================= UI 组件层 (View) =================
class DraggableTreeview(ttk.Treeview):
    """同级拖拽排序，并提示可以放置的位置。"""
    def __init__(self, master, on_reorder, on_hint, **kwargs):
        super().__init__(master, **kwargs)
        self.on_reorder = on_reorder
        self.on_hint = on_hint
        self.dragging_item = None
        self.drop_target = None
        self.drag_active = False
        self.bind("<ButtonPress-1>", self.on_press, add='+')
        self.bind("<B1-Motion>", self.on_motion)
        self.bind("<ButtonRelease-1>", self.on_release, add='+')
        self.tag_configure('new', background='#eef9f2', foreground='#19734b')
        self.tag_configure('normal', background='white', foreground='#334155')
        self.tag_configure('drop', background='#e8f0ff', foreground='#1d4ed8')
        self.tag_configure('folder', font=('Microsoft YaHei', 16, 'bold'), foreground='#172b4d')

    def on_press(self, event):
        region = self.identify_region(event.x, event.y)
        self.dragging_item = self.identify_row(event.y) if region in ('tree', 'cell') else None
        self.press_position = (event.x, event.y)
        self.drag_active = False

    def _clear_target(self):
        if self.drop_target and self.exists(self.drop_target):
            tags = tuple(tag for tag in self.item(self.drop_target, 'tags') if tag != 'drop')
            self.item(self.drop_target, tags=tags)
        self.drop_target = None

    def on_motion(self, event):
        if not self.dragging_item:
            return
        if abs(event.x - self.press_position[0]) + abs(event.y - self.press_position[1]) < 5:
            return
        self.drag_active = True
        self._clear_target()
        target = self.identify_row(event.y)
        valid = target and target != self.dragging_item and self.parent(target) == self.parent(self.dragging_item)
        self.configure(cursor='hand2' if valid else 'no')
        if valid:
            self.drop_target = target
            self.item(target, tags=('drop',) + tuple(self.item(target, 'tags')))
            box = self.bbox(target)
            after = bool(box and event.y >= box[1] + box[3] / 2)
            self.on_hint('松开鼠标，移到「' + self.item(target, 'text').strip() + ('」之后' if after else '」之前'))
        else:
            self.on_hint('可以在同一层级内调整顺序')
        if event.y < 30:
            self.yview_scroll(-1, 'units')
        elif event.y > self.winfo_height() - 25:
            self.yview_scroll(1, 'units')

    def on_release(self, event):
        item = self.dragging_item
        target = self.identify_row(event.y)
        self._clear_target()
        self.configure(cursor='')
        if self.drag_active and item and target and target != item and self.parent(item) == self.parent(target):
            parent = self.parent(item)
            before = list(self.get_children(parent))
            siblings = [child for child in before if child != item]
            box = self.bbox(target)
            after = bool(box and event.y >= box[1] + box[3] / 2)
            index = siblings.index(target) + int(after)
            self.move(item, parent, index)
            self.selection_set(item)
            self.focus(item)
            if before != list(self.get_children(parent)):
                self.on_reorder()
        self.dragging_item = None
        self.drag_active = False
        self.on_hint(HINT)


class App(ctk.CTk):
    BLUE = '#2563eb'
    MUTED = '#8290a5'
    INK = '#172b4d'
    BG = '#f3f5f9'

    def __init__(self):
        ctk.set_appearance_mode('Light')
        super().__init__()
        self.core = MkDocsCore()
        self.expansion_file = self.core.state_dir / 'expanded.json'
        self.expansion = read_expansion(self.expansion_file)
        self.server = PreviewServer(Config.BASE_DIR)
        self.preview_job = self.toast_job = None
        self.ready = self.dirty = self.restoring = False
        self.review_window = None
        self.setup_window()
        self.setup_ui()
        self.load_data()
        for shortcut, action in {
                's': self.save_action, 'f': self.focus_search,
                'z': self.undo, 'y': self.redo}.items():
            for char in (shortcut, shortcut.upper()):
                self.bind(f'<Control-{char}>', lambda event, fn=action: fn())
        self.bind('<F2>', self.rename_action)
        self.bind('<F5>', lambda event: self.refresh_action())
        self.protocol('WM_DELETE_WINDOW', self.close_action)
        self.after(30, self._fade_in)

    def setup_window(self):
        self.title('Tele · 网站目录管理')
        self.geometry(Config.WIN_SIZE)
        self.minsize(580, 650)
        self.configure(fg_color=self.BG)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        try:
            self.attributes('-alpha', 0)
        except tk.TclError:
            pass

    def _fade_in(self, step=0):
        try:
            self.attributes('-alpha', 1 - (1 - min(step / 10, 1)) ** 3)
            if step < 10:
                self.after(16, lambda: self._fade_in(step + 1))
        except tk.TclError:
            pass

    def _label(self, parent, text, size=14, color=None, bold=False, **kwargs):
        return ctk.CTkLabel(parent, text=text, text_color=color or self.INK,
                            font=('Microsoft YaHei', size, 'bold' if bold else 'normal'), **kwargs)

    def _button(self, parent, text, command, primary=False, width=90):
        return ctk.CTkButton(parent, text=text, command=command, width=width, height=36,
                    corner_radius=8, font=('Microsoft YaHei', 14),
                    fg_color=self.BLUE if primary else '#edf2fa',
                    hover_color='#1d4ed8' if primary else '#dfe8f7',
                    text_color='white' if primary else '#425675')

    def setup_ui(self):
        header = ctk.CTkFrame(self, fg_color='transparent')
        header.grid(row=0, column=0, padx=28, pady=(19, 14), sticky='ew')
        header.grid_columnconfigure(1, weight=1)
        badge = ctk.CTkFrame(header, width=48, height=48, corner_radius=14, fg_color=self.BLUE)
        badge.grid(row=0, column=0, rowspan=2, padx=(0, 14))
        badge.grid_propagate(False)
        self._label(badge, 'T', 26, 'white', True).place(relx=.5, rely=.5, anchor='center')
        self._label(header, '网站目录', 25, bold=True).grid(row=0, column=1, sticky='w')
        self._label(header, 'TELE  /  整理文章与目录', 13, '#64748b').grid(row=1, column=1, sticky='w')
        self.server_button = self._button(header, '预览网站', self.toggle_server, width=92)
        self.server_button.grid(row=0, column=2, rowspan=2)
        self.save_button = self._button(header, '保存更新', self.save_action, primary=True, width=102)
        self.save_button.grid(row=0, column=3, rowspan=2, padx=(12, 0))
        self.save_button.configure(state='disabled')

        stats = ctk.CTkFrame(self, fg_color='transparent')
        stats.grid(row=1, column=0, padx=28, pady=(0, 14), sticky='ew')
        self.stat_values = []
        for index, (title, color) in enumerate([('文章', self.INK), ('文件夹', self.INK), ('待加入目录', '#17875a')]):
            stats.grid_columnconfigure(index, weight=1)
            card = ctk.CTkFrame(stats, fg_color='white', corner_radius=12, height=72)
            card.grid(row=0, column=index, padx=(0 if index == 0 else 6, 0 if index == 2 else 6), sticky='ew')
            card.grid_propagate(False)
            card.grid_columnconfigure(0, weight=1)
            value = self._label(card, '—', 25, color, True)
            value.grid(row=0, column=0, padx=18, pady=(8, 0), sticky='w')
            self._label(card, title, 13, '#64748b').grid(row=1, column=0, padx=18, sticky='w')
            self.stat_values.append(value)

        panel = ctk.CTkFrame(self, fg_color='white', corner_radius=14)
        panel.grid(row=2, column=0, padx=28, sticky='nsew')
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(1, weight=1)
        tools = ctk.CTkFrame(panel, fg_color='transparent')
        tools.grid(row=0, column=0, columnspan=2, padx=18, pady=(14, 12), sticky='ew')
        tools.grid_columnconfigure(0, weight=1)
        self.search = ctk.CTkEntry(tools, placeholder_text='搜索文章或分类    Ctrl+F',
                                   height=38, border_width=1, corner_radius=9,
                                   fg_color='#f8fafc', border_color='#dce4ef',
                                   font=('Microsoft YaHei', 15))
        self.search.grid(row=0, column=0, columnspan=4, padx=(0, 6), sticky='ew')
        self.search.bind('<KeyRelease>', self.on_search)
        self.search.bind('<Return>', lambda event: self.find_next())
        self.search.bind('<Shift-Return>', lambda event: self.find_next(-1))
        self.search.bind('<Escape>', self.clear_search)
        self._button(tools, '下一项', self.find_next, width=76).grid(row=0, column=4, sticky='e')
        self.matches = self._label(tools, '内容目录', 14, bold=True)
        self.matches.grid(row=1, column=0, pady=(10, 0), sticky='w')
        for i, (title, action) in enumerate([
                ('展开全部', lambda: self.set_expanded(True)),
                ('收起全部', lambda: self.set_expanded(False)),
                ('修改名称', self.rename_action),
                ('重新扫描', self.refresh_action)], 1):
            button = self._button(tools, title, action, width=76)
            button.grid(row=1, column=i, padx=(6, 0), pady=(10, 0))
            if i == 3:
                self.rename_button = button

        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('Tele.Treeview', background='white', fieldbackground='white', foreground='#334155',
                        rowheight=Config.ROW_HEIGHT, font=Config.FONT_CFG, borderwidth=0, relief='flat')
        style.layout('Tele.Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
        style.map('Tele.Treeview', background=[('selected', '#e3edff')], foreground=[('selected', '#1d4ed8')])
        self.tree = DraggableTreeview(panel, self.mark_dirty, self.set_hint,
                        show='tree', selectmode='browse', style='Tele.Treeview')
        self.tree.column('#0', width=500, minwidth=260, stretch=True)
        self.tree.grid(row=1, column=0, padx=(12, 0), sticky='nsew')
        self.tree.bind('<Double-1>', self.rename_action)
        self.tree.bind('<<TreeviewSelect>>', self.on_select)
        self.tree.bind('<Button-3>', self.context_menu)
        scrollbar = ctk.CTkScrollbar(panel, command=self.tree.yview, fg_color='white',
                                     button_color='#d2dbe8', button_hover_color='#abbdd6', width=12)
        scrollbar.grid(row=1, column=1, padx=(2, 8), sticky='ns')
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.hint_label = self._label(panel, HINT, 12, '#64748b', anchor='w')
        self.hint_label.grid(row=2, column=0, columnspan=2, padx=20, pady=(7, 9), sticky='ew')

        footer = ctk.CTkFrame(self, fg_color='transparent')
        footer.grid(row=3, column=0, padx=28, pady=(14, 18), sticky='ew')
        footer.grid_columnconfigure(0, weight=1)
        self.status_box = ctk.CTkFrame(footer, fg_color='transparent', corner_radius=8)
        self.status_box.grid(row=0, column=0, sticky='w')
        self.status_label = self._label(self.status_box, '●  就绪', 13, '#64748b')
        self.status_label.pack(padx=10, pady=5)
        self.undo_button = self._button(footer, '撤销', self.undo, width=60)
        self.redo_button = self._button(footer, '重做', self.redo, width=60)
        self.backup_button = self._button(footer, '备份', self.backup_menu, width=60)
        for column, button in enumerate((self.undo_button, self.redo_button, self.backup_button), 1):
            button.grid(row=0, column=column, padx=(6, 0))
            button.configure(state='disabled')
        self.rename_button.configure(state='disabled')

    def set_hint(self, text):
        self.hint_label.configure(text=text)

    def _row_title(self, key):
        meta = self.core.meta_map[key]
        if meta['type'] in ('dir', 'group'):
            return '  ' + meta['name']
        return ('⌂  ' if Path(key).name == 'index.md' else '·  ') + meta['name']

    def _remember_expansion(self):
        if self.ready:
            for key, meta in self.core.meta_map.items():
                if meta['type'] in ('dir', 'group'):
                    self.expansion[key] = bool(self.tree.item(key, 'open'))

    def load_data(self, focus_id=None, backup=None):
        self._remember_expansion()
        try:
            roots = self.core.get_merged_tree_data(backup=backup)
        except (OSError, ValueError) as error:
            if backup is None:
                self.ready = False
                self.save_button.configure(state='disabled')
            messagebox.showerror('无法读取目录', str(error), parent=self)
            return False
        self.tree.delete(*self.tree.get_children())
        self.first_new_id = None
        for node in roots:
            self._recursive_insert('', node)
        items = list(self.core.meta_map.values())
        counts = [sum(n['type'] == 'file' for n in items), sum(n['type'] == 'dir' for n in items),
                  sum(n['type'] == 'file' and n['is_new'] for n in items)]
        for label, value in zip(self.stat_values, counts):
            label.configure(text=str(value))
        self.history = EditorHistory(self.snapshot())
        self.restoring = backup is not None
        self.ready = True
        self.save_button.configure(state='normal')
        self.backup_button.configure(state='normal')
        self.clear_search()
        selected = focus_id if focus_id and self.tree.exists(focus_id) else self.first_new_id
        if selected:
            self.focus_item(selected)
        self.on_select()
        self.update_status()
        return True

    def _recursive_insert(self, parent_id, node):
        key = node['id']
        tags = ('new' if node['is_new'] else 'normal',)
        if node['type'] in ('dir', 'group'):
            tags += ('folder',)
        elif node['is_new'] and self.first_new_id is None:
            self.first_new_id = key
        self.tree.insert(parent_id, 'end', iid=key, text=self._row_title(key),
                         tags=tags, open=self.expansion.get(key, not parent_id))
        for child in node['children']:
            self._recursive_insert(key, child)

    def on_select(self, event=None):
        self.rename_button.configure(state='normal' if self.ready and self.tree.selection() else 'disabled')

    def set_expanded(self, expanded):
        for key, meta in self.core.meta_map.items():
            if meta['type'] in ('dir', 'group'):
                self.tree.item(key, open=expanded)

    def focus_item(self, key):
        self.tree.see(key)
        self.tree.selection_set(key)
        self.tree.focus(key)

    def walk(self, parent=''):
        for key in self.tree.get_children(parent):
            yield key
            yield from self.walk(key)

    def focus_search(self):
        self.search.focus_set()
        self.search.select_range(0, 'end')
        return 'break'

    def clear_search(self, event=None):
        self.search.delete(0, 'end')
        self.matches.configure(text='内容目录')
        self.set_hint(HINT)
        self.tree.focus_set()
        return 'break'

    def on_search(self, event):
        if event.keysym not in ('Return', 'Escape', 'Shift_L', 'Shift_R', 'Control_L', 'Control_R'):
            self.find_next(0)

    def find_next(self, step=1):
        query = self.search.get().strip()
        if not query:
            self.matches.configure(text='内容目录')
            self.set_hint(HINT)
            return self.focus_search() if step else 'break'
        rows = ((key, self.core.meta_map[key]['name']) for key in self.walk())
        keys = matching_items(rows, query)
        if not keys:
            self.matches.configure(text='无结果')
            self.set_hint('没有匹配项，请尝试文章名或文件名')
            return 'break'
        current = self.tree.focus()
        idx = (keys.index(current) + step) % len(keys) if step and current in keys else 0
        self.focus_item(keys[idx])
        self.matches.configure(text=f'{idx + 1} / {len(keys)}')
        self.set_hint('回车下一项 · Shift+回车上一项 · Esc 清除搜索')
        return 'break'

    def snapshot(self):
        return tuple((key, self.core.meta_map[key]['name']) for key in self.walk())

    def mark_dirty(self):
        if self.ready:
            self.history.record(self.snapshot())
            self.update_status()

    def restore_state(self, state):
        # Dragging is restricted to siblings, so each original parent is stable.
        for key, name in state:
            self.core.meta_map[key]['name'] = name
            self.tree.item(key, text=self._row_title(key))
            self.tree.move(key, self.tree.parent(key), 'end')
        if self.tree.focus():
            self.tree.see(self.tree.focus())
        self.update_status()

    def undo(self):
        if self.ready and self.history.index:
            self.restore_state(self.history.undo())
        return 'break'

    def redo(self):
        if self.ready and self.history.can_redo:
            self.restore_state(self.history.redo())
        return 'break'

    def update_status(self):
        self.dirty = self.history.dirty or self.restoring
        self.undo_button.configure(state='normal' if self.history.index else 'disabled')
        self.redo_button.configure(state='normal' if self.history.can_redo else 'disabled')
        if self.toast_job:
            self.after_cancel(self.toast_job)
            self.toast_job = None
        self.status_box.configure(fg_color='transparent')
        self.title('Tele · 网站目录管理' + (' *' if self.dirty else ''))
        try:
            changes = self.core.preview(TreeAdapter(self.tree)).changes
        except ValueError as error:
            self.status_label.configure(text='●  目录异常，请重新扫描', text_color='#be3434')
            self.set_hint(str(error))
            return
        if changes.removed:
            text, color = f'将移除 {len(changes.removed)} 项，请先核对', '#be3434'
        elif self.restoring:
            text, color = '已载入备份，待确认', '#b7791f'
        elif self.dirty:
            text, color = '有未保存的调整', '#b7791f'
        elif changes.added:
            text, color = f'{len(changes.added)} 篇新增文章，待保存', '#17875a'
        else:
            text, color = '目录已同步', self.MUTED
        self.status_label.configure(text='●  ' + text, text_color=color)

    def refresh_action(self):
        if self.dirty and not messagebox.askyesno('重新扫描', '放弃未保存的调整，重新读取目录？', parent=self):
            return
        self.load_data()

    def backup_menu(self):
        try:
            paths = self.core.backups()
            legacy = self.core.config_file.with_suffix('.yml.bak')
            if legacy.is_file() and (not paths or legacy.read_bytes() != paths[0].read_bytes()):
                paths.insert(0, legacy)
        except OSError as exc:
            messagebox.showerror('无法读取备份', str(exc), parent=self)
            return
        menu = tk.Menu(self, tearoff=False, font=('Microsoft YaHei', 11))
        if not paths:
            menu.add_command(label='首次保存时会自动备份', state='disabled')
        for path in paths:
            try:
                label = ('上次保存前 · mkdocs.yml.bak' if path == legacy else
                         datetime.strptime(path.stem[7:], '%Y%m%d-%H%M%S%f').strftime('%Y-%m-%d  %H:%M:%S'))
            except ValueError:
                continue
            menu.add_command(label=label, command=lambda p=path: self.restore_backup(p))
        menu.add_separator()
        menu.add_command(label='打开备份目录', state='normal' if self.core.backups() else 'disabled',
                         command=lambda: self.open_file(self.core.state_dir / 'backups'))
        menu.tk_popup(self.backup_button.winfo_rootx(), self.backup_button.winfo_rooty())

    def restore_backup(self, path):
        if self.dirty and not messagebox.askyesno('载入备份', '放弃未保存的调整并预览旧导航？', parent=self):
            return
        if self.load_data(backup=path):
            self.save_action()

    def context_menu(self, event):
        key = self.tree.identify_row(event.y)
        if not key or not self.ready:
            return
        self.focus_item(key)
        node = self.core.meta_map[key]
        path = self.core.docs_dir / key
        menu = tk.Menu(self, tearoff=False, font=('Microsoft YaHei', 11))
        if node['type'] == 'file':
            menu.add_command(label='打开 Markdown', command=lambda: self.open_file(path))
        if node['type'] in ('file', 'dir'):
            folder = path.parent if node['type'] == 'file' else path
            menu.add_command(label='打开所在文件夹', command=lambda: self.open_file(folder))
            menu.add_separator()
        menu.add_command(label='修改显示名称    F2', command=self.rename_action)
        menu.tk_popup(event.x_root, event.y_root)
        return 'break'

    def open_file(self, path):
        try:
            if not path.exists():
                raise FileNotFoundError('文件或目录已移动，请重新扫描。')
            os.startfile(str(path))
        except (OSError, AttributeError) as exc:
            messagebox.showerror('无法打开', str(exc), parent=self)

    def save_action(self):
        if not self.ready:
            return
        if self.review_window and self.review_window.winfo_exists():
            self.review_window.focus_set()
            return
        try:
            self.core.assert_current()
            preview = self.core.preview(TreeAdapter(self.tree))
        except (OSError, ValueError) as exc:
            messagebox.showerror('无法预览', str(exc), parent=self)
            return
        win = self.review_window = ctk.CTkToplevel(self)
        win.title('保存前预览')
        win.geometry('510x610')
        win.minsize(430, 430)
        win.configure(fg_color=self.BG)
        win.transient(self)
        win.grab_set()
        win.bind('<Escape>', lambda event: win.destroy())
        changes = preview.changes
        self._label(win, '核对导航变更', 21, bold=True).pack(anchor='w', padx=20, pady=(18, 0))
        self._label(win, changes.summary, 15, '#be3434' if changes.removed else self.INK).pack(
            anchor='w', padx=20, pady=(4, 8))
        actions = ctk.CTkFrame(win, fg_color='transparent')
        actions.pack(side='bottom', fill='x', padx=18, pady=16)
        self._button(actions, '返回编辑', win.destroy).pack(side='left')
        confirm = '确认移除并保存' if changes.removed else '确认保存'
        save = self._button(actions, confirm, lambda: self.commit_preview(preview), True, 140)
        if changes.removed:
            save.configure(fg_color='#b83232', hover_color='#982929')
        save.pack(side='right')
        box = ctk.CTkTextbox(win, fg_color='white', wrap='word', font=('Microsoft YaHei', 15),
                             text_color=self.INK, corner_radius=12, padx=14, pady=12)
        box.pack(fill='both', expand=True, padx=18)
        box.tag_config('removed', foreground='#be3434')
        box.tag_config('added', foreground='#19734b')
        box.tag_config('title', foreground=self.BLUE)
        if self.restoring:
            box.insert('end', '仅恢复导航，并按现有文章重新匹配。按 F5 可放弃恢复。\n\n')
        if changes.removed:
            box.insert('end', '以下条目将从导航移除，磁盘文件不受影响。\n', 'removed')
        for paths, prefix, tag in [(changes.removed, '− ', 'removed'), (changes.added, '+ ', 'added'),
                                   (changes.renamed, '  ', 'title')]:
            for path in paths:
                box.insert('end', prefix + path + '\n', tag)
        if changes.removed or changes.added or changes.renamed:
            box.insert('end', '\n')
        box.insert('end', '保存后的网站目录\n', 'title')

        def render(entries, depth=0):
            for entry in entries:
                title, value = next(iter(entry.items()))
                group = isinstance(value, list)
                box.insert('end', '    ' * depth + ('▾  ' if group else '·  ') + title + '\n')
                if group:
                    render(value, depth + 1)
        render(preview.nav)
        box.configure(state='disabled')

    def commit_preview(self, preview):
        tree = TreeAdapter(self.tree)
        try:
            if self.core.preview(tree) != preview:
                raise ValueError('预览后目录已改变，请重新核对。')
            self.core.save_to_yaml(tree, allow_removals=bool(preview.changes.removed))
        except (OSError, ValueError) as error:
            messagebox.showerror('保存失败', str(error), parent=self.review_window)
            return
        self.review_window.destroy()
        if self.load_data(self.tree.focus()):
            self.show_saved('已保存到 mkdocs.yml')

    def toggle_server(self):
        if self.server.process is not None:
            self.stop_server()
            self.set_hint('本地预览已停止')
            return
        try:
            self.server.start()
        except (OSError, ValueError) as error:
            messagebox.showerror('无法启动预览', str(error), parent=self)
            return
        self.server_button.configure(text='停止预览')
        self.set_hint('正在构建本地网站，使用当前已保存的导航…')
        self.poll_server()

    def poll_server(self, opened=False):
        self.preview_job = None
        try:
            if self.server.ready() and not opened:
                opened = True
                self.set_hint('本地网站 · ' + self.server.url)
                webbrowser.open(self.server.url)
        except (RuntimeError, OSError) as error:
            self.stop_server()
            self.set_hint(HINT)
            messagebox.showerror('预览服务异常', str(error), parent=self)
            return
        self.preview_job = self.after(2000 if opened else 400, self.poll_server, opened)

    def stop_server(self):
        if self.preview_job:
            self.after_cancel(self.preview_job)
            self.preview_job = None
        self.server.stop()
        self.server_button.configure(text='预览网站')

    def show_saved(self, text):
        if self.toast_job:
            self.after_cancel(self.toast_job)
        self.status_label.configure(text='✓  ' + text, text_color='#17875a')
        self._animate_status(0)

    def _animate_status(self, step):
        start, end = (220, 247, 231), (243, 245, 249)
        ratio = min(step / 20, 1)
        rgb = tuple(round(a + (b - a) * ratio) for a, b in zip(start, end))
        self.status_box.configure(fg_color='#%02x%02x%02x' % rgb)
        self.toast_job = self.after(45, lambda: self._animate_status(step + 1)) if step < 20 else None

    def rename_action(self, event=None):
        selected = self.tree.identify_row(event.y) if event and getattr(event, 'num', None) == 1 else self.tree.focus()
        if not self.ready or not selected:
            return 'break'
        self.tree.selection_set(selected)
        name = simpledialog.askstring('修改显示名称', '网站上显示的名称：',
                    initialvalue=self.core.meta_map[selected]['name'], parent=self)
        if name is not None and name.strip() != self.core.meta_map[selected]['name']:
            try:
                for item_id in self.core.rename_item(selected, name):
                    self.tree.item(item_id, text=self._row_title(item_id))
                self.mark_dirty()
            except ValueError as error:
                messagebox.showerror('名称无效', str(error), parent=self)
        return 'break'

    def close_action(self):
        if self.dirty and not messagebox.askyesno('尚未保存', '有未保存的调整，确定关闭？', parent=self):
            return
        self.stop_server()
        self._remember_expansion()
        try:
            if self.expansion:
                write_expansion(self.expansion_file, self.expansion)
        except OSError as error:
            messagebox.showwarning('无法记住展开状态', str(error), parent=self)
        self.destroy()


class TreeAdapter:
    def __init__(self, tree_widget):
        self.tree = tree_widget

    def get_roots(self):
        return self.tree.get_children()

    def get_children(self, item_id):
        return self.tree.get_children(item_id)


if __name__ == '__main__':
    app = App()
    app.mainloop()
