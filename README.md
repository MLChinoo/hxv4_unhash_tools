# hxv4_unhash_tools

**Q1: 这是什么？**

A1: 帮助你还原经 hxv4 hash 后的文件名和目录名的图形界面工具，实测反哈希率可达到 90% 以上。

**Q2: 支持的范围？**

A2: 支持从 hxv4 crypted 游戏（举例：魔女的夜宴 Steam版、星光咖啡馆与死神之蝶 Steam版、天使嚣嚣 原版及 Hikari Field 版、Limelight Lemonade Jam 体验版及原版等）中还原以下文件名和目录名信息：

- 目录结构
- 场景文件（scn）
- 语音文件（voice）
- 音效文件（sound）
- 背景图片文件（bgimage）
- 背景音乐文件（bgm）
- 静态cg文件（evimage）
- 动态cg文件（sd）
- 人物立绘文件（fgimage）
- 视频文件（video）
- …………

项目当前针对 Dracu-Riot! Steam 版进行开发，因此对于其他游戏的支持可能有所欠缺。

若你完善了对其他游戏的支持，欢迎创建 Pull Request 来帮助这个项目变得更好！😘

**Q3: 原理是什么？**

A3: hxv4 只保存名称的哈希：文件名为 BLAKE2s-256，目录名（相对于 xp3 包的路径，如 `locale/cn/`）为 SipHash-2-4，都要加上固定后缀 `xp3hnp`。哈希只取决于名称字符串，因此只要猜出明文就能对上。

本工具从游戏自己的数据表、脚本、图片元数据等处收集可能的明文（每个来源称为一个「步骤」），算出哈希后与解包目录中的哈希名比对，写入 `HxNames.lst` 并重命名。很多文件名要等其他文件先被还原、读取其内容后才能推出，所以整个过程分多轮进行。

**Q4: 如何使用？**

1. 使用 KrkrExtractForCxdecV2（或 GARBro2，若支持目标游戏）提取 xp3；
2. 运行 `python main.py` 打开界面（或运行打包好的 `hxv4_unhash_tools.exe`）；
3. 「文件 → 从模板新建」（目前有 Dracu-Riot! 的模板）或新建空项目，在「流水线 → 项目设置」中填写解包输出目录，保存为 `.hxproj` 项目文件；
4. 在「流水线」页按轮次安排步骤并填写参数。参数中的路径可使用 `{rename_dir}`（解包输出目录）和 `{project_dir}`（项目文件所在目录）；每个步骤旁的圆点表示能否运行（绿色就绪、黄色等待前一轮的产物、红色配置有误、灰色停用）；
5. 在「预览与执行」页选择轮次，先「预览」：只计算不改动文件，列出将要进行的每一处重命名及冲突；确认后「执行重命名」，然后进入下一轮；
6. 用「概览」查看每轮之后的还原进度，「目录浏览」找出仍是哈希名的文件，「HxNames」查询或手动加入明文；
7. 生成的 `HxNames.lst` 可供 GARbro 等工具使用。若做发布用途，建议在「工具」页生成一份干净的文件。

界面各页：

| 页面 | 用途 |
| --- | --- |
| 概览 | 文件 / 目录还原进度，每次执行后的进度曲线和历史，哈希文件最多的目录 |
| 流水线 | 按轮次编辑步骤：增删、拖动排序、参数、备注，支持撤销 / 重做 |
| 预览与执行 | 运行某一轮：各步骤收集到的明文数量、重命名计划（可筛选），可随时取消 |
| 目录浏览 | 解包目录树，标出每个目录的还原比例，以及 HxNames 中已有的明文 |
| HxNames | 搜索条目（可用哈希反查明文），输入明文即时算出哈希并加入 |
| 工具 | 生成干净的 HxNames、合并其他 HxNames、还原 GARbro 扁平输出的目录结构、检查运行环境 |

**Q5: 运行环境？**

- Python 3.10 及以上（在 3.14 上开发和测试），依赖见 `requirements.txt`：`pip install -r requirements.txt`；
- 哈希计算默认使用纯 Python 实现，任何平台都能运行，已用下方公开的 HxNames 数据验证；也可在「文件 → 设置」中改用 `KrkrHxv4Hash.dll`（或设置环境变量 `HXV4_HASH_BACKEND=dll`）；
- 部分来源需要 `binaries/` 中的 Windows 程序：TjsParser.dll（解析 .tjs / .stage，需要 pythonnet）、PsbDecompile.exe、pbd2json.exe。在 Linux 上需要通过 Wine 运行整个程序才能使用这些来源；缺少时只有这些步骤会失败，其余功能正常。「工具 → 运行环境」会列出各项是否就绪。

**Q6: 如何打包？**

```
pip install pyinstaller
pyinstaller hxv4_unhash_tools.spec
```

输出在 `dist/hxv4_unhash_tools/`。打包后可以运行 `hxv4_unhash_tools --self-check`，不打开窗口检查来源模块、模板和外部程序是否都已打包进去。

**开发：**

- `pip install -r requirements-dev.txt` 后运行 `pytest`。界面测试在无窗口模式下运行；
- 没有真实游戏文件时，可用 `python -m devtools.mock_game <目录>` 生成一个模拟的哈希解包目录和对应的项目文件，用来试用和调试界面；
- 新增来源：在 `plaintext_providers/` 中添加模块，用 `@register(name=..., round=..., requires=...)` 注册，参数会按名称自动生成编辑控件（如 `*_filepath` 为文件、`*_dir` 为目录、`file_encoding` 为编码）。

**使用此项目生成：**

- [天使☆嚣嚣 RE-BOOT!（Hikari Field版） - ten_sz_hxnames](https://github.com/MLChinoo/ten_sz_hxnames)
- [Limelight Lemonade Jam - lllj_hxnames](https://github.com/MLChinoo/lllj_hxnames)
- [Dracu-Riot!（Steam版） - dracu_hxnames](https://github.com/MLChinoo/dracu_hxnames)
- [ガマンができない童貞兄キと、スナオになれない反抗妹』（略称：童貞兄妹) - HxNames-DTKD.lst](https://github.com/2778995958/gal_tachie_ai/blob/main/krkr/HxNames-DTKD.lst)
- [魔女的夜宴（Steam版） - sanoba_hxnames](https://github.com/MLChinoo/sanoba_hxnames)

**特别感谢：**

- [UlyssesWu/FreeMote](https://github.com/UlyssesWu/FreeMote)
- [YuriSizuku/GalgameReverse](https://github.com/YuriSizuku/GalgameReverse)
- [crskycode/GARbro](https://github.com/crskycode/GARbro)
- [YeLikesss/KrkrExtractForCxdecV2](https://github.com/YeLikesss/KrkrExtractForCxdecV2)
- [crskycode/KrkrDump](https://github.com/crskycode/KrkrDump)
- [UserUnknownFactor/GARbro2](https://github.com/UserUnknownFactor/GARbro2)
- [lictex/atri-composite](https://github.com/lictex/atri-composite)
- [MishaIac/KrkrHxv4Hash](https://github.com/MishaIac/KrkrHxv4Hash)
- [MLChinoo/TjsParser](https://github.com/MLChinoo/TjsParser)
- [2778995958/gal_tachie_ai](https://github.com/2778995958/gal_tachie_ai)
