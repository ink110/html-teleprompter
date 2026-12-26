[![HTML Teleprompter · 手机随动提词器](.github/cover.png)](https://ink110.github.io/ink110/#html-teleprompter)

**[试着翻一页 ↗](https://ink110.github.io/ink110/#html-teleprompter)**　·　[示例讲稿](examples/demo-notes.md)　·　[快速开始](#quick-start)　·　[Ink 的全部作品](https://ink110.github.io/ink110/)

# HTML Teleprompter

电脑共享幻灯片，手机跟着翻页读讲稿。演示画面和口播内容分开，改讲稿时不必重新排版。

*Present an HTML deck on your computer and read synced speaker notes on your phone.*

## 上台前先查漏页

在仓库根目录运行。只需要 Python 3.9+，没有网络也能检查。

```bash
python3 scripts/teleprompter_sync.py --html examples/demo.html --notes examples/demo-notes.md --check
```

配套示例会显示「检查 3 页，发现 0 个问题」。换成自己的两份文件，可以查出重复页码、超出页数、空白口播和未替换的占位符。若该页已有 HTML 内置口播，可以不写外置稿。此命令不启动服务，发现问题时返回非零状态。内容是否讲对了页，仍需对照排练。

## 同步方式

- **电脑端**：保持原版 HTML 画面，不改原文件一字节，正常用鼠标/键盘/翻页笔操作。
- **手机端**：只显示当前页的纯净口播文本、重点高亮、计时器、常亮防息屏与下一页预告（不展示画面、不反控电脑，防止误触）。
- **口播分离**：自动将口播导出/管理成独立的 Markdown（`.md`）文档；若原 HTML 没有口播，支持基于页面结构生成标准口播草稿供确认修改。
- **跨网与双击启动**：支持同 Wi-Fi / 手机热点（默认，**注意电脑与手机均需关闭 VPN**）、手机流量+电脑 Wi-Fi 的公网 HTTPS 隧道（Cloudflare 优先）、Tailscale，并在演示目录旁生成双击即用的 `.command` / `.bat` 启动器（若同 Wi-Fi 打不开，可直接在菜单切换公网模式或改用手机开热点）。

## 运行前检查

在仓库目录运行 `python3 -B scripts/skill_check.py`，查看本机能否提取讲稿、局域网提词、使用公网隧道或 Tailscale。
可加 `--task public` 单查公网工具，或用 `--json` 查看结构化结果。检查不启动服务，不发送讲稿。
缺少联网工具时仍可提取讲稿。用户同意切换后才启用公网共享，实际连通性需在手机上验证。

## Quick Start

1. **导出或检查口播稿**

```bash
python3 scripts/export_notes_md.py --html examples/demo.html --inspect
```

2. **启动本地同步并生成双击启动文件**

```bash
# 默认：同 Wi-Fi / 热点直连
python3 scripts/teleprompter_sync.py \
  --html examples/demo.html \
  --notes examples/demo-notes.md \
  --network wifi \
  --make-launcher \
  --open-browser

# 若电脑与手机不在同一网络（手机用 4G/5G）：
python3 scripts/teleprompter_sync.py \
  --html examples/demo.html \
  --notes examples/demo-notes.md \
  --network public \
  --open-browser
```

3. **上台前直接双击启动**
   运行过 `--make-launcher` 后，演示 HTML 同目录下会生成 `启动提词同步.command`（macOS）和 `启动提词同步.bat`（Windows），以后直接双击即可打开演示页并输出手机提词链接。

## Skill Directory Layout（渐进式披露）

```text
html-teleprompter/
├── SKILL.md                     # Agent 技能入口与 3 步主流程
├── references/
│   ├── notes-extraction.md      # 口播提取规则、MD 规范与无口播生成引导
│   ├── networking.md            # 3 种联网方式对比、安全隔离与常亮说明
│   └── pitfalls.md              # 实战踩坑与经验沉淀
├── scripts/
│   ├── export_notes_md.py       # HTML 结构探测与 Markdown 口播稿导出
│   └── teleprompter_sync.py     # 本地同步服务 + 手机提词端 + 双击启动器生成
├── examples/
│   ├── demo.html                # 3 页脱敏 HTML 演示示例
│   └── demo-notes.md            # 配套 Markdown 口播示例
├── README.md
└── LICENSE
```

## Requirements

- **Python 3.9+**（仅使用标准库，无需 `pip install` 任何包）
- 仅在选择 `--network public` 跨网公网中转时：可选 `cloudflared`（若未安装或触发限流，会自动回退到系统自带 `ssh` 的 `localhost.run`）

## License

[MIT](LICENSE)
