# Tele

通信圣经   来自旭虎 加油

## 本地 Python 环境

Python 版本由 `.python-version` 指定，当前为 3.14.7。本地使用项目下的 `env` 虚拟环境，自动发布流程读取同一个版本文件。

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

# 运行回归测试
.\env\Scripts\python.exe -m unittest discover -s tests -v
~~~

直接指定 env 内的 Python 时无需激活。编辑器默认解释器已设置为 env/Scripts/python.exe；如果编辑器记住了以前的解释器选择，请手动选择一次此解释器。

使用已安装的独立 Python 重建环境：

~~~powershell
py -3.14 -m venv env
.\env\Scripts\python.exe -m pip install -r requirements.txt
.\env\Scripts\python.exe -m pip check
~~~

依赖文件用途：

- requirements.txt：项目直接使用的依赖，已固定验证过的版本。
- requirements.lock.txt：本次 Windows + Python 3.14 环境全部依赖的精确版本；同平台、同 Python 版本复现时可安装此文件。
- CI 与本地使用 .python-version 指定的 Python 版本，安装 requirements.txt，并在发布前执行依赖检查和回归测试。升级 Python 时应同步重建本地 env。

## 文章与网站目录

Markdown 和同页附件放在 `docs` 下的七个大类中。根首页是 `docs/index.md`。网站样式和脚本在 `docs/mkdocs` 中，模板放在项目根目录的 `overrides` 中。

导航由 `mkdocs.yml` 的 `nav` 列表控制。新增、移动或删除文件后，打开根目录的 `gui_nav.exe`，按 F5 扫描。绿色行表示新文章，单篇文章的文件夹合并为一个入口。编辑器不会移动文档或更改正文。移动文件时记得检查正文中的相对链接。

| 操作 | 方法 |
| --- | --- |
| 搜索 | Ctrl+F 输入显示名或文件名，回车跳转下一项，Shift+回车返回上一项，Esc 清除 |
| 排序与改名 | 同级拖拽，双击或按 F2 修改显示名 |
| 打开本地文件 | 右键打开 Markdown 或所在文件夹，使用 Windows 默认应用 |
| 撤销、重做 | Ctrl+Z、Ctrl+Y，保留本轮编辑的最近 100 步。保存、重新扫描或载入备份后重新计数 |
| 保存 | Ctrl+S 或点击“保存更新”，核对新增、移除、改名和最终顺序后确认 |
| 备份 | 点击“备份”选择时间，确认预览后只恢复导航，其他配置保持现状。放弃恢复可返回编辑后按 F5 |
| 本地预览 | 点击“预览网站”，自动在浏览器打开已经保存的站点。支持热更新，再次点击或关闭编辑器即可停止 |

编辑器可以独立管理目录。本地网站预览需要先安装本项目的 `env` 和依赖，预览服务只监听 `127.0.0.1` 的临时端口。保存时如果配置被其他程序修改，或 Markdown 路径发生变化，编辑器会拦截覆盖。请先记下未保存的调整，然后按 F5 重新扫描。

上一次保存前的配置保存在 `mkdocs.yml.bak`。最近十次保存前的配置保存在 `.tele/backups/`，展开状态保存在 `.tele/expanded.json`。这些文件仅保存在本机。配置备份不包含 Markdown 正文，文章历史由 Git 保存。

## 发布前检查

在项目根目录运行以下命令。所有检查都只读取文章和配置。

~~~powershell
# 默认对比当前工作区和 HEAD，也可以用 --base 指定提交号
.\env\Scripts\python.exe site_checks.py
.\env\Scripts\mkdocs.exe build --strict
.\env\Scripts\python.exe site_checks.py --site site
~~~

推送到 main 后，GitHub Actions 检查依赖、运行测试，并将本次推送前后的文章变化写入运行摘要。普通删除、标题变更、资源减少及百字以上文档缩短超过 40% 会列入报告。检查按链接地址比较，不联网探测外站。

如果本次推送包含合并提交，流程还会分别核对双方相对共同祖先新增的资源。若有新增网址在合并时消失且当前文档仍未恢复，会停止本次发布。导航遗漏、重复、指向不存在的文章、严格构建失败、页面缺失、一级标题数量异常、站内链接或附件目标缺失也会阻止发布。

通过检查后，使用 `ghp-import` 将已验证的 `site/` 直接发布到 `gh-pages` 分支。若检查报告了误删，先从对应提交找回内容并重新推送。

## 重新打包导航编辑器

修改 gui_nav.py、editor_tools.py 或 navigation.py 后，在 Windows x64 使用项目的 Python 和 MinGW-w64 GCC 重新打包。确保 `gcc`、`strip` 在 PATH 中。首次运行需要从 PyPI 下载打包工具和经过 SHA-256 校验的 PyInstaller 6.22.3 源码，后续复用 `build/editor/` 缓存。

请使用下面的脚本。它在构建目录中启用 PyInstaller 自带的 `LoadIconW` 图标分支，保留无控制台窗口的单文件模式，并检查启动器和成品不依赖 `COMCTL32.dll` 的序数 380。直接调用默认的 PyInstaller 图形启动器可能再次出现“找不到序数”。

~~~powershell
.\env\Scripts\python.exe -B build_editor.py
if ($LASTEXITCODE -ne 0) { throw '打包失败' }
# 关闭旧编辑器后替换，仍从项目根目录启动
Copy-Item -LiteralPath .\build\editor\gui_nav.exe -Destination .\gui_nav.exe -Force
~~~
