#!/usr/bin/env python3
"""
export_notes_md.py — 从 HTML 演示稿探测页面结构与内置口播，导出/生成标准 Markdown 口播稿。

用法:
  python3 export_notes_md.py --html deck.html --inspect          # 打印每页是否有内置口播的概览
  python3 export_notes_md.py --html deck.html --inspect-json     # 输出含每页正文文本的 JSON（供无口播时生成草稿）
  python3 export_notes_md.py --html deck.html                    # 导出为同目录 <文件名>-口播稿.md
  python3 export_notes_md.py --html deck.html --out notes.md     # 指定导出路径
"""

import argparse
import html as html_lib
import json
import os
import re
import sys


def extract_slide_blocks(raw_html: str):
    """按常见 HTML 演示框架优先级切分幻灯片或长网页章节区块。"""
    patterns = [
        r'<section\b[^>]*class="[^"]*\bslide\b[^"]*"[^>]*>.*?</section>',
        r'<div\b[^>]*class="[^"]*\bslide\b[^"]*"[^>]*>.*?</div>',
        r'<section\b[^>]*>.*?</section>',
    ]
    for idx, pat in enumerate(patterns):
        matches = re.findall(pat, raw_html, re.S | re.I)
        if idx < 2 and matches:
            return matches
        if idx == 2 and len(matches) >= 2:
            hero = re.findall(r'<header\b[^>]*class="[^"]*\bhero\b[^"]*"[^>]*>.*?</header>', raw_html, re.S | re.I)
            return hero + matches
    return []


def html_fragment_to_md(fragment: str) -> str:
    """将内置 HTML 备注转为易读易改的 Markdown 文本。"""
    if not fragment:
        return ""
    s = fragment.strip()
    # 先处理粗体与斜体
    s = re.sub(r"<(?:b|strong)\b[^>]*>(.*?)</(?:b|strong)>", r"**\1**", s, flags=re.S | re.I)
    s = re.sub(r"<(?:i|em)\b[^>]*>(.*?)</(?:i|em)>", r"*\1*", s, flags=re.S | re.I)
    # 换行与段落
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</p\s*>", "\n\n", s, flags=re.I)
    s = re.sub(r"</div\s*>", "\n\n", s, flags=re.I)
    s = re.sub(r"<li\b[^>]*>", "- ", s, flags=re.I)
    s = re.sub(r"</li\s*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html_lib.unescape(s)
    # 规范化空行
    lines = [line.strip() for line in s.splitlines()]
    out = []
    blank = False
    for line in lines:
        if not line:
            if out and not blank:
                out.append("")
            blank = True
        else:
            out.append(line)
            blank = False
    return "\n".join(out).strip()


def extract_visible_text(block: str) -> str:
    """提取幻灯片可见文本（剔除备注、脚本、样式与 SVG），辅助无口播时生成提词。"""
    cleaned = re.sub(r"<aside\b[^>]*>.*?</aside>", " ", block, flags=re.S | re.I)
    cleaned = re.sub(r"<script\b[^>]*>.*?</script>", " ", cleaned, flags=re.S | re.I)
    cleaned = re.sub(r"<style\b[^>]*>.*?</style>", " ", cleaned, flags=re.S | re.I)
    cleaned = re.sub(r"<svg\b[^>]*>.*?</svg>", " ", cleaned, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def inspect_html_slides(html_path: str):
    """解析 HTML 中所有幻灯片的标题、内置口播与可见正文。"""
    with open(html_path, "r", encoding="utf-8") as f:
        raw = f.read()

    blocks = extract_slide_blocks(raw)
    slides = []
    for i, block in enumerate(blocks):
        m_title = re.search(r'data-title="([^"]*)"', block, re.I)
        if m_title and m_title.group(1).strip():
            title = html_lib.unescape(m_title.group(1).strip())
        else:
            m_h = re.search(r"<h[123][^>]*>(.*?)</h[123]>", block, re.S | re.I)
            if not m_h:
                m_h = re.search(r'<div\b[^>]*class="[^"]*\bch\b[^"]*"[^>]*>.*?<b\b[^>]*>(.*?)</b>', block, re.S | re.I)
            title = (
                re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", m_h.group(1)))).strip()
                if m_h
                else f"第 {i + 1} 页"
            )

        note_html = ""
        m_aside = re.search(r'<aside\b[^>]*(?:\bnotes\b|class="[^"]*\bnotes\b[^"]*")[^>]*>(.*?)</aside>', block, re.S | re.I)
        if m_aside:
            note_html = m_aside.group(1).strip()
        else:
            m_div = re.search(r'<div\b[^>]*class="[^"]*\b(?:speaker-notes|notes)\b[^"]*"[^>]*>(.*?)</div>', block, re.S | re.I)
            if m_div:
                note_html = m_div.group(1).strip()
            else:
                m_attr = re.search(r'data-notes="([^"]*)"', block, re.I)
                if m_attr:
                    note_html = html_lib.unescape(m_attr.group(1).strip())

        note_md = html_fragment_to_md(note_html)
        slides.append(
            {
                "index": i,
                "page": i + 1,
                "title": title,
                "hasNotes": bool(note_md.strip()),
                "noteHtml": note_html,
                "noteMd": note_md,
                "visibleText": extract_visible_text(block),
            }
        )
    return raw, slides


def render_notes_markdown(slides) -> str:
    """生成只包含「每页标题 + 口播内容」的标准 Markdown 文档。"""
    parts = [f"<!-- html-teleprompter-notes v1 | slides: {len(slides)} -->", ""]
    for idx, s in enumerate(slides):
        if idx > 0:
            parts.extend(["---", ""])
        parts.append(f"## {s['page']:02d} · {s['title']}")
        parts.append("")
        if s["noteMd"]:
            parts.append(s["noteMd"])
        else:
            parts.append(f"【待补充第 {s['page']:02d} 页口播】")
        parts.append("")
    return "\n".join(parts)


def default_notes_path(html_path: str) -> str:
    base, _ = os.path.splitext(html_path)
    return f"{base}-口播稿.md"


def main():
    parser = argparse.ArgumentParser(description="探测 HTML 幻灯片结构并导出/生成 Markdown 口播稿")
    parser.add_argument("--html", required=True, help="HTML 演示文件路径")
    parser.add_argument("--out", default="", help="输出 .md 文件路径（默认同目录 <文件名>-口播稿.md）")
    parser.add_argument("--inspect", action="store_true", help="仅打印结构概览，不写文件")
    parser.add_argument("--inspect-json", action="store_true", help="输出每页标题与可见文字 JSON，不写文件")
    args = parser.parse_args()

    if not os.path.isfile(args.html):
        print(f"找不到 HTML 文件: {args.html}", file=sys.stderr)
        sys.exit(1)

    _, slides = inspect_html_slides(args.html)
    if not slides:
        print("未识别到分页结构（如 <section class=\"slide\">）。", file=sys.stderr)
        sys.exit(2)

    with_notes = sum(1 for s in slides if s["hasNotes"])

    if args.inspect_json:
        payload = {
            "html": os.path.abspath(args.html),
            "totalSlides": len(slides),
            "slidesWithNotes": with_notes,
            "slides": [
                {
                    "page": s["page"],
                    "title": s["title"],
                    "hasNotes": s["hasNotes"],
                    "noteMd": s["noteMd"],
                    "visibleText": s["visibleText"],
                }
                for s in slides
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if args.inspect:
        print(f"HTML: {args.html}")
        print(f"总页数: {len(slides)} | 含内置口播: {with_notes}")
        for s in slides:
            mark = "✓ 有口播" if s["hasNotes"] else "× 无口播"
            print(f"  {s['page']:02d}. [{mark}] {s['title']}")
        return

    out_path = args.out.strip() or default_notes_path(args.html)
    md_text = render_notes_markdown(slides)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(md_text)
    print(f"已导出口播稿（{with_notes}/{len(slides)} 页含原备注）：{out_path}")


if __name__ == "__main__":
    main()
