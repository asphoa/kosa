GoldenDict 是一款开源的脱机词典软件。装好之后，在任意程序里选中一个词，就能同屏并排看到一整架梵语词典对它的释义。这份教程带你走一遍：安装、导入词典、按语言分组，以及设置让查词飞快的「一键查词」。上面的视频用泰语演示了同样的步骤。

## 1. 下载

- **程序本体**——从 GitHub 页面下载 GoldenDict-ng：[github.com/xiaoyifang/goldendict-ng](https://github.com/xiaoyifang/goldendict-ng)。
- **梵语词典包**——现成的一份在这里：[Dropbox 文件夹](https://www.dropbox.com/scl/fo/idjnbdryh806twhg9mzzr/h?rlkey=qay44hw98qh2bozlzwz6k8ox9&dl=0)。（站上的 MDX 词典也可以在「词典库」页面下载。）
- 项目 **Wiki**——[xiaoyifang.github.io/goldendict-ng](https://xiaoyifang.github.io/goldendict-ng/)——遇到问题可以去那里找答案。

## 2. 安装与整理

在你的系统上装好下载来的程序。然后把词典文档放到硬盘上某个地方。最好集中放在一个文件夹里、每种语言一个子文件夹——比如一个 `Wörterbuch` 文件夹，下面分 `Sanskrit`、`Thai`、`Tibetan`、`EN`、`DE`… 等子文件夹。

![词典文档集中放一个文件夹，按语言分子文件夹](/static/img/tools/goldendict/01-folders.png)

## 3. 把词典加进 GoldenDict

在 GoldenDict 里，打开 **Edit ▸ Dictionaries**。在弹出面板的 **Sources ▸ Files** 里点 **Add**，选中你存放所有词典文档的那个文件夹。勾上 **Recursive（递归）**——它会把所有子文件夹一并纳入，这正是你能按语言分子文件夹存放的原因。GoldenDict 扫描完后点 **Apply**；若想按语言分组，就转到 **Groups**。

![加入词典文件夹、勾选 Recursive，然后 Apply](/static/img/tools/goldendict/02-add-dict.png)

## 4. 编排语言分组

打开 **Groups** 选项卡。**>** 和 **<** 两个按钮，把左侧列表里选中的词典加入右侧的语言组、或从中移出。装的词典多的话，用左上角的搜索框按名字找。你可以新建分组，并给每个组设一个主窗口用的快捷键（比如梵语组设 `^A`）。

![为每种语言建一个组，每个组都能设快捷键](/static/img/tools/goldendict/03-groups.png)

## 5. 偏好设置

打开 **GoldenDict ▸ Preferences**（用 Windows 或 Linux 的话找对应的入口）。

![打开 Preferences](/static/img/tools/goldendict/04-preferences-menu.png)

在 **Scan Popup** 里，勾上 **「Send translated word to main window」**。就这一个选项，能让你在 macOS 上即便从全屏程序里查词也顺畅无碍。

![Scan Popup：勾选「Send translated word to main window」](/static/img/tools/goldendict/05-scan-popup.png)

## 6. 一键查词——精华所在

GoldenDict 的精华来了。在 **Hotkeys** 里，把「translate a word from clipboard（翻译剪贴板里的词）」的快捷键设成**连按两下**：按住 **⌘**（macOS）或 **Ctrl**（Windows），连按两下 **C**——即「⌘C, ⌘C」。此后在任意程序里选中一个词、连按这组键，GoldenDict 就会弹出当前组里所有词典的释义。这些快捷键是全局的：只要 GoldenDict 在后台运行，任意程序里都管用。

![把剪贴板快捷键设成连按两下 ⌘C（或 Ctrl+C）](/static/img/tools/goldendict/06-hotkeys.png)

到这里就配好了，可以开始用了。想要更多功能，翻一翻 **Preferences**、看看 **Help** 菜单和上面的 Wiki。玩得开心！

## 成品长这样

在任意地方选中一个梵语词，组里每一部词典同时作答——Héritage du Sanskrit、Monier-Williams、Apte、Böhtlingk–Roth 德梵词典、巴利语词典等等——还带完整的变位表和变格表。

![nara——多部词典并排作答](/static/img/tools/goldendict/show-nara.png)

![gam——Héritage 语法给出的完整变位表](/static/img/tools/goldendict/show-gam-conj.png)

![strī——完整的变格表](/static/img/tools/goldendict/show-stri-decl.png)
