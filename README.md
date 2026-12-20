# Tele

通信圣经   来自旭虎 加油

## 本地 Python 环境

本项目使用项目内的标准虚拟环境 env，Python 版本统一记录在 .python-version（当前为 3.14.7），自动发布流程也读取此文件。已验证 MkDocs、Material 主题、实际配置的全部插件，以及 CustomTkinter 导航编辑器。

在 Tele 项目目录中运行：

~~~powershell
# 可选：激活环境
.\env\Scripts\Activate.ps1

# 本地预览站点
.\env\Scripts\python.exe -m mkdocs serve

# 本地构建，不发布网站
.\env\Scripts\python.exe -m mkdocs build

# 打开导航编辑器
.\env\Scripts\python.exe gui_nav.py

# 运行导航与评论回归测试
.\env\Scripts\python.exe -m unittest discover -s tests -v
~~~

直接指定 env 内的 Python 时无需激活。编辑器默认解释器已设置为 env/Scripts/python.exe；如果编辑器记住了以前的解释器选择，请手动选择一次此解释器。

使用已安装的独立 Python 重建环境：

~~~powershell
& 'C:/Users/28890/AppData/Local/Python/pythoncore-3.14-64/python.exe' -m venv env
.\env\Scripts\python.exe -m pip install -r requirements.txt
.\env\Scripts\python.exe -m pip check
~~~

依赖文件用途：

- requirements.txt：项目直接使用的依赖，已固定验证过的版本。
- requirements.lock.txt：本次 Windows + Python 3.14 环境全部依赖的精确版本；同平台、同 Python 版本复现时可安装此文件。
- CI 与本地使用 .python-version 指定的 Python 版本，安装 requirements.txt，并在发布前执行依赖检查和回归测试。升级 Python 时应同步重建本地 env。

## 文章与网站目录

网站目录由根目录 mkdocs.yml 的 nav 列表管理。新增、删除或移动 Markdown 后，打开 gui_nav.exe 扫描目录并点击“保存更新”，再预览或构建网站。文章内部的相对链接需要随文件位置调整。

文章按电子通信、计算机、数理基础、工具箱、通识学习、生活兴趣六个大类存放。每类的 index.md 提供导读和学习路线，最近更新根据 Git 提交日期列出三篇文章。文章开头的 tags 用于标注主题。docs/mkdocs 保存样式和模板。

- 选中分类后点“新建分组”，或按 Ctrl+N 建立顶层分组。解散分组会把内容提升一级。
- 拖到分组中间加入分组，拖到行的上下边缘排序。跨组操作只改导航，不移动文件。首页应保留在所属分类首位。
- Ctrl+F 搜索，按回车逐项定位。双击或按 F2 修改显示名。
- F5 重新扫描。新文章默认放入对应大类，绿色标记，点击“待分类”可集中查看，双击定位。保存后它们会按当前位置加入导航。
- “预览检查”显示保存后的目录和失效、重复引用。空分组必须先填入文章或解散。Ctrl+S 保存会生成 mkdocs.yml.bak。
- 改名或迁移页面时，同步修改分类导读中的链接。mkdocs.yml 的 redirects 只处理旧页面地址跳转，导航仍由编辑器手动保存。无需 .nav.yml。

## 重新打包导航编辑器

修改 gui_nav.py 或 navigation.py 后，需要重新打包才能让双击运行的 gui_nav.exe 使用新逻辑。先关闭正在运行的导航编辑器，再执行以下命令；打包工具仅用于生成 exe，不是网站运行依赖。

~~~powershell
.\env\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\env\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --collect-all customtkinter --distpath . --workpath build/pyinstaller --specpath build --name gui_nav gui_nav.py
~~~
