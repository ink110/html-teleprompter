---
name: html-teleprompter
description: 在电脑上演示 HTML 幻灯片，让手机跟随翻页显示口播稿。适合提取内置备注、按页起草 Markdown 讲稿、检查漏页或错页、在插页后迁移排练稿、预演和启动手机提词。仅检查时离线完成，无需启动同步。输入是 HTML 演示文稿，不直接解析 PPTX 或 PDF。
metadata:
  version: "1.1.0"
---

# HTML Teleprompter · 随动提词器

在本技能目录执行命令。先把相对路径换算成用户提供文件的绝对路径。保留原 HTML 和手改口播稿。按这次的请求选择下列步骤。

## 只查讲稿

```bash
python3 -B scripts/teleprompter_sync.py --html "演示.html" --notes "讲稿.md" --check
```

未指定讲稿时省略 `--notes`，自动找配套文件或检查 HTML 内置备注。报告页数、重复或越界页码、疑似错页、空白和占位符。检查只能发现结构问题。只要求查漏时到此结束，不生成文件、启动器或服务，不询问联网方式。

## 导出、起草或更新讲稿

1. 先预览页面和配套稿差异。用户指定已有讲稿时，把 `--out "讲稿.md"` 加到预览和导出两条命令中。
   ```bash
   python3 -B scripts/export_notes_md.py --html "演示.html" --inspect
   ```
2. 结构吻合时沿用已有稿。只要求预览、对比或检查时，给出差异后结束。用户要求导出或更新时，执行下列命令。
   ```bash
   python3 -B scripts/export_notes_md.py --html "演示.html"
   ```
3. 第一次导出会保留内置备注。缺稿时用 `--inspect-json` 读取每页标题和可见文字，按[口播格式](references/notes-extraction.md)起草。只填新稿里的空缺，保留用户已写的内容。旧稿含有无法识别的页码时，先给出原因，不重写它。
4. 遇到增删页或标题变化，说明哪些段落可以按唯一标题迁移、哪些仍需核对。脚本沿用旧稿或另存编号稿，使用实际输出路径。编号稿需显式传入 `--notes`。交付原稿与新稿位置，标出待补页。用户尚未选定稿件时，不把新稿设成演示用稿。

## 排练或同步

运行 `python3 -B scripts/skill_check.py` 核对本次模式所需条件。缺少隧道工具不影响离线工作。先用 `--check` 检查实际要用的稿件，有问题时列出页码，避免带着占位稿上台。

- **只在电脑排练**　使用 `--network none`，同一台电脑分别打开演示和提词预览地址。要区分本机验证和真实手机连通测试。
- **让手机跟随**　按用户已选的方式连接。未指定时说明[共享范围和选择](references/networking.md)，推荐同一 Wi-Fi 或手机热点。连不上先检查网络隔离和代理。只有用户明确同意后才能打开或切换到公网隧道。
- **双击启动**　用户需要启动器时加 `--make-launcher`。只生成启动器用 `--make-launcher-only`，不会启动服务。已有同名启动器时先核对手改内容。

```bash
python3 -B scripts/teleprompter_sync.py --html "演示.html" --notes "选定的讲稿.md" --network none
```

实际手机同步把 `none` 换成已选的 `wifi`、`tailscale` 或 `public`。告诉讲者分别在哪里打开演示和提词，以及如何停止服务。手机链接含临时口令，避免在共享画面中展示。验证电脑翻页与提词页码一致，手机预览不改变电脑画面。只报告实际验证过的结果。排障参考[实战记录](references/pitfalls.md)。
