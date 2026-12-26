[![HTML Teleprompter · 手机随动提词器](.github/cover.png)](https://ink110.github.io/ink110/#html-teleprompter)

<p align="center">
  <strong><a href="https://ink110.github.io/ink110/#html-teleprompter">试着翻一页 ↗</a></strong>　·　
  <a href="#快速开始">快速开始</a>　·　
  <a href="examples/demo-notes.md">讲稿示例</a>　·　
  <a href="https://ink110.github.io/ink110/">Ink 的作品</a>
</p>

# HTML Teleprompter

**电脑干净放 HTML 幻灯片，手机同步跟读讲稿、计时与下一页预告。**

解决共享屏幕不敢开备注、临上台插页导致旧稿对不上的痛点：支持离线查漏页/重码/空白，重新导出时按标题迁移并保留已排练台词；手机提前翻看结尾，也不干扰观众正在看的页面。

`Python 3.9+` · `零第三方依赖` · `局域网 / Tailscale / 中转` · `支持双击启动器`

*Present an HTML deck on your computer and read synced speaker notes on your phone.*

## 临上台加了一页，昨晚改的稿还在吗？

原来有三页，你在开场之后加了一页。重新导出时，工具按标题核对排练稿，把能确定的段落放到新位置，原稿留在原处。

| 排练过的三页 | 插页后的四页 | 导出结果 |
| --- | --- | --- |
| 01 开场 | 01 开场 | 保留手改的开场白 |
| | **02 现场演示** | **标出待补口播** |
| 02 核心机制 | 03 核心机制 | 原稿随标题移动 |
| 03 结束 | 04 结束 | 收尾不丢 |

只有两边都唯一且完全相同的明确标题才会自动匹配。改名、重名或没有标题的页面会提示核对。没有匹配到的旧稿仍可打开，新页优先用内置备注，没有备注就标记待补。

## 快速开始

准备 Python 3.9 或更高版本，只用标准库。已下载仓库可直接进入项目目录。

```bash
git clone https://github.com/ink110/html-teleprompter.git
cd html-teleprompter
```

**先查漏页。** 下面的示例会显示「检查 3 页，发现 0 个问题」。换成自己的文件可检查漏页、重复或越界页码、空白、占位符和部分错页。只检查时到这里就可以结束。检查不会写文件或启动服务。

```bash
python3 scripts/teleprompter_sync.py --html examples/demo.html --notes examples/demo-notes.md --check
```

**在电脑上排练。** 在两个窗口分别打开终端给出的演示和提词预览地址。点演示窗口的下一页，看看讲稿是否跟着换页。用 Ctrl+C 结束排练。

```bash
python3 scripts/teleprompter_sync.py --html examples/demo.html --network none
```

**换手机跟读。** 手机和电脑连接同一 Wi-Fi 或热点。在手机上打开终端里的局域网提词链接。电脑用方向键翻页，手机端可以调字号、计时、看下一页。保存 Markdown 讲稿后，提词页会自动刷新。

```bash
python3 scripts/teleprompter_sync.py --html examples/demo.html --network wifi --open-browser
```

## 上台前先查漏页

在 Claude Code 等支持 Skill 的工具里启用[技能入口](SKILL.md)后，可以直接说「只检查这份 HTML 和讲稿，告诉我哪几页要补，不要启动服务」。

在终端里也可以先预览变动，再决定要不要导出。下面两条命令可以分开执行。

```bash
# 只预览页面差异、讲稿迁移和待补页
python3 scripts/export_notes_md.py --html "分享.html" --inspect

# 导出时保留已有文件
python3 scripts/export_notes_md.py --html "分享.html"
```

- **第一次导出**　生成 `分享-口播稿.md`。HTML 里已有的备注会转成 Markdown。缺稿页可让 Skill 参考页面正文起草。
- **排练后再导出**　沿用已有配套稿。结构变化时另存为 `分享-口播稿-2.md` 等编号稿。若同一候选稿已存在，重复执行不会再生成一份。
- **改好再演示**　自动查找仍会读原稿。要用编号稿，请在检查和启动时都传入 `--notes`，写上终端实际显示的新稿路径。

```bash
python3 scripts/teleprompter_sync.py --html "分享.html" --notes "分享-口播稿-2.md" --check
python3 scripts/teleprompter_sync.py --html "分享.html" --notes "分享-口播稿-2.md" --network none
```

程序检查页码和部分标题对应关系。台词是否符合画面，仍要逐页排练确认。[查看支持的 HTML 结构和讲稿格式](references/notes-extraction.md)

## 双击启动与跨网使用

在实际使用的启动命令后加 `--make-launcher`，即可在演示旁生成 macOS 的 `启动提词同步.command` 和 Windows 的 `启动提词同步.bat`。只生成启动器时用 `--make-launcher-only`。同名启动器会被重写，手改过的请先备份。

用 `python3 -B scripts/skill_check.py` 检查本机条件。不同网络可以选择 Tailscale 或公网中转。公网模式会经过外部服务，提词链接带有口令，请勿投屏展示。详见[连接方式](references/networking.md)与[排障记录](references/pitfalls.md)。

## 测试

```bash
python3 -B -m unittest discover -s scripts
```

[MIT License](LICENSE)
