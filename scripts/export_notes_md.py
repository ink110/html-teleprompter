#!/usr/bin/env python3
"""
export_notes_md.py — 从 HTML 演示稿探测页面结构与内置口播，导出/生成标准 Markdown 口播稿。

用法:
  python3 export_notes_md.py --html deck.html --inspect          # 打印每页是否有内置口播的概览
  python3 export_notes_md.py --html deck.html --inspect-json     # 输出含每页正文文本的 JSON（供无口播时生成草稿）
  python3 export_notes_md.py --html deck.html                    # 首次导出为同目录 <文件名>-口播稿.md，已有稿件不覆盖
  python3 export_notes_md.py --html deck.html --out notes.md     # 指定导出路径
"""

import argparse
from collections import Counter
from itertools import count
from pathlib import Path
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


def auto_discover_notes(html_path: str):
    base, _ = os.path.splitext(html_path)
    for suffix in ("-口播稿.md", "-notes.md", ".notes.md"):
        candidate = base + suffix
        if os.path.isfile(candidate):
            return candidate
    return ""


def read_notes(md_path, duplicates):
    """导出和手机端共用一套分段规则。保留 Markdown 正文，避免转成 HTML 后丢失格式。"""
    text = Path(md_path).read_text(encoding="utf-8-sig")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    headings = list(re.finditer(
        r"^##[ \t]+(\d+)(?:[ \t]*[·.\-:：][ \t]*|[ \t]+|$)(.*)$", text, re.M
    ))
    notes = {}
    for i, heading in enumerate(headings):
        page = int(heading.group(1))
        if page in notes:
            duplicates.add(page)
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        body = text[heading.end():end].strip()
        body = re.sub(r"(?:^|\n)---$", "", body).strip()
        notes[page] = {"title": heading.group(2).strip(), "body": body}
    return notes


def compare_pages(slides, notes):
    """只根据实际标题和页码判断，不信任可能已过期的文件头页数。"""
    changes = []
    for slide in slides:
        page = slide["page"]
        if page not in notes:
            changes.append(f"旧稿中没有页码 {page:02d} · {slide['title']}")
            continue
        old_title = notes[page]["title"]
        if old_title and old_title != slide["title"]:
            changes.append(f"第 {page:02d} 页标题不同 · {old_title} → {slide['title']}")
    for page in sorted(set(notes) - {s["page"] for s in slides}):
        changes.append(f"演示中没有第 {page:02d} 页 · {notes[page]['title']}")
    return changes


def build_revision(slides, notes):
    """插页、删页或调序后，仅迁移两端都唯一的明确标题。"""
    old_titles = Counter(item["title"] for item in notes.values())
    new_titles = Counter(slide["title"] for slide in slides)
    by_title = {item["title"]: page for page, item in notes.items()}
    used = set()
    revised = []
    for slide in slides:
        title = slide["title"]
        item = slide.copy()
        matched = False
        if (title and old_titles[title] == new_titles[title] == 1
                and not re.fullmatch(r"第\s*\d+\s*页", title)):
            page = by_title[title]
            body = notes[page]["body"]
            if body and "【待补充第" not in body:
                item["noteMd"] = body
                used.add(page)
                matched = True
                if page != slide["page"]:
                    print(f"  迁移 {page:02d} → {slide['page']:02d} · {title}")
        if not matched:
            action = "用内置备注，需核对" if item["noteMd"] else "待补充"
            print(f"  第 {slide['page']:02d} 页{action} · {title}")
        revised.append(item)
    remaining = sorted(set(notes) - used)
    if remaining:
        print("  请核对旧稿中未迁移的页码：" + "、".join(f"{p:02d}" for p in remaining))
    return revised


def save_revision(path, markdown):
    """独占创建，不覆盖旧稿、手改的候选稿或已有链接。"""
    for number in count(2):
        target = path.with_name(f"{path.stem}-{number}{path.suffix}")
        try:
            with target.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(markdown)
        except FileExistsError:
            if target.is_file() and not target.is_symlink() and target.read_bytes() == markdown.encode():
                print(f"相同的候选稿已存在：{target}")
                return target
            continue
        print(f"已另存候选稿：{target}")
        return target


def export_notes(slides, path, preview=False):
    if not preview:
        try:
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(render_notes_markdown(slides))
        except FileExistsError:
            pass
        else:
            filled = sum(s["hasNotes"] for s in slides)
            print(f"已导出口播稿（{filled}/{len(slides)} 页含原备注）：{path}")
            return

    if preview and not os.path.lexists(path):
        return
    if not path.is_file():
        raise ValueError(f"口播稿路径不可用，未写入：{path}")
    duplicates = set()
    notes = read_notes(path, duplicates)
    print(f"已有口播稿：{path}（保持原样）")
    if not notes or duplicates or 0 in notes:
        reason = "无法识别有效页码"
        if duplicates:
            reason = "重复页码 " + "、".join(f"{p:02d}" for p in sorted(duplicates))
        raise ValueError(f"{reason}，请先核对旧稿的 ## 01 · 标题，或用 --out 指定新路径。")

    changes = compare_pages(slides, notes)
    if not changes:
        print("复用已有口播稿。请用 --check 检查空白和占位符。")
        return
    print(f"旧稿有 {len(notes)} 个页码，演示有 {len(slides)} 页。")
    for change in changes:
        print(f"  {change}")
    print("以下按两边都唯一的标题匹配讲稿。")
    revised = build_revision(slides, notes)
    if preview:
        print("仅预览，未写入文件。")
        return
    target = save_revision(path, render_notes_markdown(revised))
    print(f"请核对后用 --notes \"{target}\" --check 检查新稿。编号稿不会自动启用。")


def main():
    parser = argparse.ArgumentParser(description="探测 HTML 幻灯片结构并导出/生成 Markdown 口播稿")
    parser.add_argument("--html", required=True, help="HTML 演示文件路径")
    parser.add_argument("--out", default="", help="指定 .md 路径，已有文件不会被覆盖。默认优先复用同目录的配套稿")
    parser.add_argument("--inspect", action="store_true", help="预览演示结构和现有讲稿差异，不写文件")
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

    out_path = Path(args.out.strip() or auto_discover_notes(args.html) or default_notes_path(args.html))
    if out_path.exists() and out_path.samefile(args.html):
        parser.error("输出路径不能指向原演示文件")
    export_notes(slides, out_path, preview=args.inspect)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"无法处理口播稿：{exc}")
