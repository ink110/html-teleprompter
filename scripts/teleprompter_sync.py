#!/usr/bin/env python3
"""
teleprompter_sync.py — HTML 演示端与手机端纯口播提词实时同步服务

核心特性：
1. 支持独立 Markdown 口播稿（--notes xxx.md），也兼容直接读取 HTML 内置备注。
2. 支持口播稿自动热更新（保存 .md 后 1 秒内推送到手机）+ 手动触发立即更新。
3. 不改动原 HTML 磁盘文件，仅在内存中向本地页面末尾 </body> 前注入轻量监听脚本。
4. 电脑端仅限本机访问（127.0.0.1 / localhost），公网或局域网请求返回 403。
5. 手机端（/phone）通过随机 token 保护，仅展示纯口播与计时器，不提供反控，防误触。
6. 支持 --network wifi（默认局域网/热点）| public（Cloudflare/SSH 公网）| tailscale。
7. 支持 --make-launcher 生成 macOS (.command) / Windows (.bat) 双击启动器，自带交互管理菜单（查看两端地址、更新口播稿、关闭服务、重启）。
"""

import argparse
import html as html_lib
import http.cookies
import json
import os
import queue
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from export_notes_md import inspect_html_slides

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DEMO_HTML = os.path.join(SKILL_DIR, "examples", "demo.html")

INJECT_SCRIPT = r"""
<script id="ixdc-teleprompter-sync">
(function () {
  if (/[?&]preview=\d+/.test(location.search || '')) return;
  if (window.name && window.name.indexOf('presenter') !== -1) return;
  var slides = Array.prototype.slice.call(document.querySelectorAll('.slide'));
  var isScrollDeck = false;
  if (!slides.length) {
    var secs = Array.prototype.slice.call(document.querySelectorAll('section'));
    if (secs.length >= 2) {
      var hero = document.querySelector('header.hero');
      slides = hero ? [hero].concat(secs) : secs;
      isScrollDeck = true;
    }
  }
  if (!slides.length) return;
  var lastIdx = -1;
  function hasActiveClass(el) {
    var cls = el.classList;
    return cls.contains('is-active') || cls.contains('active') || cls.contains('present') || el.getAttribute('aria-current') === 'page';
  }
  function detectIndex() {
    for (var i = 0; i < slides.length; i++) {
      if (hasActiveClass(slides[i])) return i;
    }
    if (isScrollDeck) {
      var cur = 0;
      var lineY = window.innerHeight * 0.42;
      for (var j = 0; j < slides.length; j++) {
        if (slides[j].getBoundingClientRect().top <= lineY) cur = j;
      }
      return cur;
    }
    var m = /^#\/?(\d+)/.exec(location.hash || '');
    if (m) {
      var n = parseInt(m[1], 10) - 1;
      if (n >= 0 && n < slides.length) return n;
    }
    return 0;
  }
  function pushSlide(force) {
    var idx = detectIndex();
    if (!force && idx === lastIdx) return;
    lastIdx = idx;
    try {
      fetch('/api/slide', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ index: idx, total: slides.length }),
        keepalive: true
      }).catch(function () {});
    } catch (_) {}
  }
  var obs = new MutationObserver(function () { pushSlide(false); });
  for (var i = 0; i < slides.length; i++) {
    obs.observe(slides[i], { attributes: true, attributeFilter: ['class', 'aria-current'] });
  }
  if (isScrollDeck) {
    var scrollPending = false;
    window.addEventListener('scroll', function () {
      if (scrollPending) return;
      scrollPending = true;
      setTimeout(function () {
        scrollPending = false;
        pushSlide(false);
      }, 90);
    }, { passive: true });
  }
  window.addEventListener('hashchange', function () { pushSlide(false); });
  window.addEventListener('load', function () { pushSlide(true); });
  setTimeout(function () { pushSlide(true); }, 250);
})();
</script>
"""


def md_inline_to_html(text: str) -> str:
    escaped = html_lib.escape(text, quote=False)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"\*(.+?)\*", r"<em>\1</em>", escaped)
    return escaped


def md_body_to_html(md_text: str) -> str:
    """将单页 Markdown 口播正文渲染为手机端 HTML 段落。"""
    if not md_text.strip():
        return ""
    blocks = re.split(r"\n\s*\n", md_text.strip())
    html_parts = []
    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines:
            continue
        joined = "<br>".join(md_inline_to_html(ln) for ln in lines)
        html_parts.append(f"<p>{joined}</p>")
    return "".join(html_parts)


def parse_markdown_notes(md_path: str, duplicates=None):
    """解析标准 Markdown 口播稿（## NN · 标题）。返回 {page_num: {title, noteHtml, notePlain}}。"""
    with open(md_path, "r", encoding="utf-8") as f:
        text = f.read()

    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    heading_re = re.compile(r"^##[ \t]+(\d+)[ \t]*(?:[·.\-:：][ \t]*(.*))?$", re.M)
    matches = list(heading_re.finditer(text))
    parsed = {}
    for i, m in enumerate(matches):
        page_num = int(m.group(1))
        title = (m.group(2) or "").strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        body = re.sub(r"(?:^|\n)\s*---\s*(?:\n|$)", "\n", body).strip()
        note_html = md_body_to_html(body)
        note_plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", note_html)).strip()
        if duplicates is not None and page_num in parsed:
            duplicates.add(page_num)
        parsed[page_num] = {
            "title": title,
            "noteHtml": note_html,
            "notePlain": note_plain,
        }
    return parsed


def auto_discover_notes(html_path: str):
    base, _ = os.path.splitext(html_path)
    for suffix in ("-口播稿.md", "-notes.md", ".notes.md"):
        cand = f"{base}{suffix}"
        if os.path.isfile(cand):
            return cand
    return ""


def load_deck_and_notes(html_path: str, notes_path: str, *, diagnostics=None):
    raw_html, slides = inspect_html_slides(html_path)
    if not slides:
        return raw_html, [], ""

    resolved_notes = notes_path.strip() or auto_discover_notes(html_path)
    duplicates = set()
    md_map = {}
    if resolved_notes and os.path.isfile(resolved_notes):
        md_map = parse_markdown_notes(resolved_notes, duplicates)
    elif resolved_notes and diagnostics is not None:
        diagnostics.append("指定的口播稿不存在")
    if diagnostics is not None:
        for page in sorted(duplicates):
            diagnostics.append(f"重复页码 {page:02d}")
        for page in sorted(set(md_map) - {s["page"] for s in slides}):
            diagnostics.append(f"演示中没有第 {page:02d} 页")

    merged = []
    for s in slides:
        p = s["page"]
        override = md_map.get(p)
        if override:
            title = override["title"] or s["title"]
            note_html = override["noteHtml"]
            note_plain = override["notePlain"]
        else:
            title = s["title"]
            note_html = s["noteHtml"]
            note_plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", note_html)).strip()
        if diagnostics is not None:
            if not note_plain.strip() or "【待补充第" in note_plain:
                diagnostics.append(f"第 {p:02d} 页口播为空或仍是占位符")
        merged.append(
            {
                "index": s["index"],
                "page": p,
                "title": title,
                "noteHtml": note_html,
                "notePlain": note_plain,
            }
        )
    return raw_html, merged, resolved_notes


def build_phone_html(slides_data, notes_version: int = 1, page_title: str = "手机口播提词"):
    slides_json = json.dumps(slides_data, ensure_ascii=False).replace("</", "<\\/")
    safe_title = html_lib.escape(page_title)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex, nofollow">
<title>{safe_title}</title>
<style>
  :root {{
    --bg: #0b0e14;
    --panel: #131822;
    --border: #252e3f;
    --text: #eef2f7;
    --muted: #8b97ab;
    --accent: #f59e0b;
    --blue: #60a5fa;
    --green: #34d399;
    --red: #f87171;
    --fs: 21px;
  }}
  * {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; }}
  html, body {{
    margin: 0; padding: 0;
    background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    line-height: 1.7;
    overscroll-behavior-y: contain;
  }}
  .topbar {{
    position: sticky; top: 0; z-index: 20;
    background: rgba(11, 14, 20, 0.94);
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
    padding: calc(10px + env(safe-area-inset-top)) 14px 10px;
  }}
  .row1 {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
  }}
  .page-badge {{
    font-size: 16px; font-weight: 700; letter-spacing: .02em;
    color: #fff; white-space: nowrap;
  }}
  .page-badge span {{ color: var(--accent); }}
  .status-pill {{
    display: inline-flex; align-items: center; gap: 6px;
    font-size: 12px; color: var(--muted);
    background: var(--panel); border: 1px solid var(--border);
    padding: 3px 9px; border-radius: 999px; white-space: nowrap;
  }}
  .dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--accent); }}
  .dot.ok {{ background: var(--green); box-shadow: 0 0 8px rgba(52, 211, 153, .65); }}
  .dot.err {{ background: var(--red); }}
  .title-line {{
    margin-top: 6px; font-size: 14px; color: var(--muted);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }}
  .row2 {{
    margin-top: 8px; display: flex; align-items: center; justify-content: space-between; gap: 8px;
  }}
  .timer-box {{
    display: inline-flex; align-items: center; gap: 8px;
    font-variant-numeric: tabular-nums; font-size: 14px; color: var(--text);
  }}
  .btn {{
    background: var(--panel); color: var(--text);
    border: 1px solid var(--border); border-radius: 8px;
    padding: 5px 10px; font-size: 13px; cursor: pointer;
  }}
  .btn:active {{ opacity: .75; }}
  .btn.active {{ border-color: var(--accent); color: var(--accent); }}
  .controls {{ display: flex; align-items: center; gap: 6px; }}
  .progress-track {{
    height: 3px; background: #1c2331; margin-top: 8px; border-radius: 2px; overflow: hidden;
  }}
  .progress-fill {{
    height: 100%; background: linear-gradient(90deg, var(--accent), var(--blue));
    width: 0%; transition: width .2s ease;
  }}
  .main {{
    padding: 18px 16px 110px;
    max-width: 720px; margin: 0 auto;
  }}
  .preview-banner {{
    display: none; align-items: center; justify-content: space-between; gap: 10px;
    margin-bottom: 14px; padding: 10px 12px;
    border-radius: 10px; border: 1px solid rgba(245, 158, 11, .45);
    background: rgba(245, 158, 11, .12); font-size: 13px; color: #fde68a;
  }}
  .preview-banner.show {{ display: flex; }}
  .script-body {{
    font-size: var(--fs);
    word-break: break-word;
  }}
  .script-body p {{ margin: 0 0 .9em 0; }}
  .script-body p.time-cue {{
    display: inline-block;
    font-size: 14px; color: var(--blue);
    background: rgba(96, 165, 250, .12);
    border: 1px solid rgba(96, 165, 250, .28);
    padding: 4px 10px; border-radius: 8px;
    margin-bottom: 16px;
  }}
  .script-body p.time-cue b, .script-body p.time-cue strong {{
    color: var(--blue); font-weight: 600;
  }}
  .script-body b, .script-body strong {{ color: var(--accent); font-weight: 700; }}
  .script-body em {{ color: var(--blue); font-style: normal; font-weight: 600; }}
  .pause-cue {{
    display: block; margin: 12px 0; padding: 8px 12px;
    border-left: 3px solid var(--accent);
    background: rgba(245, 158, 11, .08);
    color: #fcd34d; font-size: 15px; border-radius: 0 8px 8px 0;
  }}
  .empty {{ color: var(--muted); font-style: italic; font-size: 16px; }}
  .next-card {{
    margin-top: 26px; padding: 12px 14px;
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px;
  }}
  .next-label {{ font-size: 12px; color: var(--muted); margin-bottom: 4px; }}
  .next-title {{ font-size: 14px; color: var(--text); font-weight: 600; }}
  .next-snippet {{
    margin-top: 4px; font-size: 13px; color: var(--muted);
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }}
  .bottom-bar {{
    position: fixed; left: 0; right: 0; bottom: 0; z-index: 20;
    background: rgba(11, 14, 20, 0.94);
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    border-top: 1px solid var(--border);
    padding: 8px 14px calc(10px + env(safe-area-inset-bottom));
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
  }}
  .bottom-hint {{ font-size: 12px; color: var(--muted); }}
  .drawer {{
    display: none; position: fixed; inset: 0; z-index: 40;
    background: rgba(0, 0, 0, .72);
  }}
  .drawer.open {{ display: flex; align-items: flex-end; }}
  .drawer-sheet {{
    width: 100%; max-height: 72vh; overflow-y: auto;
    background: var(--panel); border-top: 1px solid var(--border);
    border-radius: 16px 16px 0 0; padding: 14px;
  }}
  .drawer-head {{
    display: flex; justify-content: space-between; align-items: center;
    margin-bottom: 10px; font-size: 14px; font-weight: 600;
  }}
  .slide-item {{
    padding: 10px 12px; border-radius: 8px; margin-bottom: 6px;
    border: 1px solid var(--border); font-size: 14px; cursor: pointer;
  }}
  .slide-item.live {{ border-color: var(--green); background: rgba(52, 211, 153, .08); }}
  .slide-item.cur {{ border-color: var(--accent); }}
</style>
</head>
<body>
<header class="topbar">
  <div class="row1">
    <div class="page-badge">第 <span id="pgNum">--</span> / <span id="pgTotal">--</span> 页</div>
    <div class="status-pill"><span class="dot" id="dot"></span><span id="statusTxt">连接中…</span></div>
  </div>
  <div class="title-line" id="slideTitle">等待电脑端同步…</div>
  <div class="row2">
    <div class="timer-box">
      <span id="timerTxt">00:00</span>
      <button class="btn" id="timerBtn" type="button">开始计时</button>
      <button class="btn" id="timerReset" type="button">清零</button>
    </div>
    <div class="controls">
      <button class="btn" id="wakeBtn" type="button">常亮</button>
      <button class="btn" id="fontDown" type="button">A-</button>
      <button class="btn" id="fontUp" type="button">A+</button>
    </div>
  </div>
  <div class="progress-track"><div class="progress-fill" id="progressFill"></div></div>
</header>

<main class="main">
  <div class="preview-banner" id="previewBanner">
    <span>当前为手机端本地翻阅（电脑仍在第 <b id="liveNum">--</b> 页）</span>
    <button class="btn active" id="backToLive" type="button">回到同步页</button>
  </div>
  <article class="script-body" id="scriptBody"></article>
  <section class="next-card" id="nextCard" style="display:none">
    <div class="next-label">下一页预告（电脑翻页后自动切换）</div>
    <div class="next-title" id="nextTitle"></div>
    <div class="next-snippet" id="nextSnippet"></div>
  </section>
</main>

<footer class="bottom-bar">
  <div class="bottom-hint" id="syncHint">🔒 随电脑端翻页自动联动（手机触碰不会误翻电脑）</div>
  <button class="btn" id="tocBtn" type="button">目录</button>
</footer>

<div class="drawer" id="drawer">
  <div class="drawer-sheet">
    <div class="drawer-head">
      <span>本地查看指定页口播（不影响电脑）</span>
      <button class="btn" id="closeDrawer" type="button">关闭</button>
    </div>
    <div id="tocList"></div>
  </div>
</div>

<script>
(function () {{
  var SLIDES = {slides_json};
  var notesVersion = {notes_version};
  var liveIndex = 0;
  var viewIndex = 0;
  var followLive = true;

  var fs = parseInt(localStorage.getItem('ixdc_tp_fs') || '21', 10);
  if (isNaN(fs) || fs < 15 || fs > 34) fs = 21;
  document.documentElement.style.setProperty('--fs', fs + 'px');

  var pgNum = document.getElementById('pgNum');
  var pgTotal = document.getElementById('pgTotal');
  var slideTitle = document.getElementById('slideTitle');
  var scriptBody = document.getElementById('scriptBody');
  var nextCard = document.getElementById('nextCard');
  var nextTitle = document.getElementById('nextTitle');
  var nextSnippet = document.getElementById('nextSnippet');
  var progressFill = document.getElementById('progressFill');
  var previewBanner = document.getElementById('previewBanner');
  var liveNum = document.getElementById('liveNum');
  var dot = document.getElementById('dot');
  var statusTxt = document.getElementById('statusTxt');

  pgTotal.textContent = String(SLIDES.length).padStart(2, '0');

  function formatNotes(html) {{
    if (!html) return '<p class="empty">（这一页没有口播备注）</p>';
    var out = html.replace(/<p>([［\\[][^］\\]]*停顿[^］\\]]*[］\\]])<\\/p>/g, '<div class="pause-cue">$1</div>');
    out = out.replace(/^<p>((?:[^<]*建议用时[^<]*|<b>[^<]*建议用时[^<]*<\\/b>))<\\/p>/, '<p class="time-cue">$1</p>');
    return out;
  }}

  function render(idx, scrollTop) {{
    if (!SLIDES.length) return;
    if (idx < 0) idx = 0;
    if (idx >= SLIDES.length) idx = SLIDES.length - 1;
    viewIndex = idx;
    var item = SLIDES[idx];
    pgNum.textContent = String(item.page).padStart(2, '0');
    slideTitle.textContent = item.title;
    scriptBody.innerHTML = formatNotes(item.noteHtml);
    progressFill.style.width = (((idx + 1) / Math.max(1, SLIDES.length)) * 100).toFixed(1) + '%';

    if (!followLive && viewIndex !== liveIndex) {{
      liveNum.textContent = String(liveIndex + 1).padStart(2, '0');
      previewBanner.classList.add('show');
    }} else {{
      previewBanner.classList.remove('show');
    }}

    var nxt = SLIDES[idx + 1];
    if (nxt) {{
      nextCard.style.display = 'block';
      nextTitle.textContent = '第 ' + String(nxt.page).padStart(2, '0') + ' 页 · ' + nxt.title;
      var cleaned = (nxt.notePlain || '').replace(/^(?:第\\s*\\d+\\s*页\\s*·\\s*)?建议用时[：: ]*[0-9:]+\\s*/, '');
      nextSnippet.textContent = cleaned || '（无口播文本）';
    }} else {{
      nextCard.style.display = 'none';
    }}
    if (scrollTop) window.scrollTo({{ top: 0, behavior: 'smooth' }});
  }}

  function onLiveIndex(nextIdx) {{
    if (typeof nextIdx !== 'number' || isNaN(nextIdx)) return;
    var changed = nextIdx !== liveIndex;
    liveIndex = nextIdx;
    if (!timerStarted && nextIdx > 0) startTimer();
    if (followLive) {{
      render(liveIndex, changed);
    }} else {{
      liveNum.textContent = String(liveIndex + 1).padStart(2, '0');
      if (viewIndex === liveIndex) previewBanner.classList.remove('show');
    }}
  }}

  var timerSec = 0, timerRunning = false, timerStarted = false, timerId = null;
  var timerTxt = document.getElementById('timerTxt');
  var timerBtn = document.getElementById('timerBtn');
  function paintTimer() {{
    var m = Math.floor(timerSec / 60), s = timerSec % 60;
    timerTxt.textContent = String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
  }}
  function startTimer() {{
    if (timerRunning) return;
    timerStarted = true;
    timerRunning = true;
    timerBtn.textContent = '暂停';
    timerBtn.classList.add('active');
    timerId = setInterval(function () {{ timerSec++; paintTimer(); }}, 1000);
  }}
  function pauseTimer() {{
    timerRunning = false;
    timerBtn.textContent = '继续';
    timerBtn.classList.remove('active');
    if (timerId) {{ clearInterval(timerId); timerId = null; }}
  }}
  timerBtn.addEventListener('click', function () {{ timerRunning ? pauseTimer() : startTimer(); }});
  document.getElementById('timerReset').addEventListener('click', function () {{
    pauseTimer(); timerSec = 0; timerStarted = false; timerBtn.textContent = '开始计时'; paintTimer();
  }});

  function setFs(v) {{
    fs = Math.max(15, Math.min(34, v));
    document.documentElement.style.setProperty('--fs', fs + 'px');
    localStorage.setItem('ixdc_tp_fs', String(fs));
  }}
  document.getElementById('fontDown').addEventListener('click', function () {{ setFs(fs - 2); }});
  document.getElementById('fontUp').addEventListener('click', function () {{ setFs(fs + 2); }});

  var wakeLock = null;
  var wakeBtn = document.getElementById('wakeBtn');
  async function toggleWake() {{
    if (!('wakeLock' in navigator)) {{
      wakeBtn.textContent = '不支持';
      return;
    }}
    if (wakeLock) {{
      try {{ await wakeLock.release(); }} catch (_) {{}}
      wakeLock = null;
      wakeBtn.classList.remove('active');
      wakeBtn.textContent = '常亮';
      return;
    }}
    try {{
      wakeLock = await navigator.wakeLock.request('screen');
      wakeBtn.classList.add('active');
      wakeBtn.textContent = '已常亮';
      wakeLock.addEventListener('release', function () {{
        wakeLock = null;
        wakeBtn.classList.remove('active');
        wakeBtn.textContent = '常亮';
      }});
    }} catch (_) {{
      wakeBtn.textContent = '不支持';
    }}
  }}
  wakeBtn.addEventListener('click', toggleWake);

  document.getElementById('backToLive').addEventListener('click', function () {{
    followLive = true;
    render(liveIndex, true);
  }});
  var drawer = document.getElementById('drawer');
  var tocList = document.getElementById('tocList');
  function openDrawer() {{
    tocList.innerHTML = '';
    SLIDES.forEach(function (s, i) {{
      var div = document.createElement('div');
      div.className = 'slide-item' + (i === liveIndex ? ' live' : '') + (i === viewIndex ? ' cur' : '');
      div.textContent = String(s.page).padStart(2, '0') + ' · ' + s.title + (i === liveIndex ? ' （电脑当前页）' : '');
      div.addEventListener('click', function () {{
        followLive = (i === liveIndex);
        render(i, true);
        drawer.classList.remove('open');
      }});
      tocList.appendChild(div);
    }});
    drawer.classList.add('open');
  }}
  document.getElementById('tocBtn').addEventListener('click', openDrawer);
  document.getElementById('closeDrawer').addEventListener('click', function () {{ drawer.classList.remove('open'); }});
  drawer.addEventListener('click', function (e) {{ if (e.target === drawer) drawer.classList.remove('open'); }});

  var qToken = new URLSearchParams(location.search).get('token') || '';
  var qs = qToken ? ('token=' + encodeURIComponent(qToken)) : '';
  var lastTs = 0;
  var sseActive = false;
  var pollStarted = false;
  var toastTimer = null;

  function flashUpdated() {{
    statusTxt.textContent = '口播已更新';
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {{ statusTxt.textContent = '已联动'; }}, 2500);
  }}

  function refreshSlidesFromServer() {{
    fetch('/api/slides' + (qs ? '?' + qs : ''), {{ cache: 'no-store' }})
      .then(function (r) {{ return r.ok ? r.json() : null; }})
      .then(function (payload) {{
        if (!payload || !Array.isArray(payload.slides)) return;
        SLIDES = payload.slides;
        if (typeof payload.notesVersion === 'number') notesVersion = payload.notesVersion;
        pgTotal.textContent = String(SLIDES.length).padStart(2, '0');
        render(viewIndex, false);
        flashUpdated();
      }})
      .catch(function () {{}});
  }}

  function applyStateData(d) {{
    if (!d || typeof d.index !== 'number') return;
    if (typeof d.ts === 'number') lastTs = d.ts;
    dot.className = 'dot ok';
    if (!toastTimer) statusTxt.textContent = '已联动';
    if (typeof d.notesVersion === 'number' && d.notesVersion !== notesVersion) {{
      notesVersion = d.notesVersion;
      refreshSlidesFromServer();
    }}
    onLiveIndex(d.index);
  }}

  function startLongPoll() {{
    if (pollStarted) return;
    pollStarted = true;
    (function loop() {{
      if (sseActive) {{ pollStarted = false; return; }}
      var url = '/api/poll?since=' + encodeURIComponent(String(lastTs))
        + '&idx=' + encodeURIComponent(String(liveIndex))
        + '&nv=' + encodeURIComponent(String(notesVersion))
        + (qs ? '&' + qs : '');
      fetch(url, {{ cache: 'no-store' }})
        .then(function (r) {{ return r.ok ? r.json() : null; }})
        .then(function (d) {{ if (d) applyStateData(d); }})
        .catch(function () {{
          dot.className = 'dot err';
          statusTxt.textContent = '重连中…';
        }})
        .finally(function () {{ setTimeout(loop, 120); }});
    }})();
  }}

  function connectSSE() {{
    var es = new EventSource('/api/events' + (qs ? '?' + qs : ''));
    var gotMessage = false;
    var guardTimer = setTimeout(function () {{
      if (!gotMessage) {{
        try {{ es.close(); }} catch (_) {{}}
        startLongPoll();
      }}
    }}, 2200);
    es.onmessage = function (e) {{
      gotMessage = true;
      sseActive = true;
      clearTimeout(guardTimer);
      try {{ applyStateData(JSON.parse(e.data)); }} catch (_) {{}}
    }};
    es.onerror = function () {{
      sseActive = false;
      clearTimeout(guardTimer);
      try {{ es.close(); }} catch (_) {{}}
      startLongPoll();
    }};
  }}

  render(0, false);
  fetch('/api/state' + (qs ? '?' + qs : ''), {{ cache: 'no-store' }})
    .then(function (r) {{ return r.ok ? r.json() : null; }})
    .then(function (d) {{ if (d) applyStateData(d); }})
    .catch(function () {{}});
  connectSSE();
}})();
</script>
</body>
</html>
"""


class SyncState:
    def __init__(self, html_path: str, notes_path: str, network: str, port: int, token: str):
        self.html_path = html_path
        self.notes_path = notes_path
        self.network = network
        self.port = port
        self.token = token
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.subscribers = set()
        self.index = 0
        self.notes_version = 1
        self.updated_at = time.time()
        self.public_url = ""
        self.lan_url = ""
        self.tailscale_url = ""
        self.local_phone_url = f"http://127.0.0.1:{port}/phone?token={token}"
        self.presenter_url = f"http://127.0.0.1:{port}/"
        self.shutdown_cb = None

        raw_html, slides_data, resolved_notes = load_deck_and_notes(html_path, notes_path)
        if not slides_data:
            raise ValueError("未在 HTML 中识别到分页幻灯片（如 <section class=\"slide\">）。")
        self.resolved_notes = resolved_notes
        self.slides_data = slides_data
        self.total = len(slides_data)
        self.deck_html_injected = self._inject_deck_html(raw_html).encode("utf-8")
        self.phone_html = build_phone_html(slides_data, notes_version=self.notes_version).encode("utf-8")
        self.watched_mtime = self._current_watched_mtime()

    def _inject_deck_html(self, raw_html: str) -> str:
        idx_body = raw_html.rfind("</body>")
        if idx_body != -1:
            return raw_html[:idx_body] + INJECT_SCRIPT + "\n" + raw_html[idx_body:]
        return raw_html + INJECT_SCRIPT

    def _current_watched_mtime(self) -> float:
        target = self.resolved_notes if (self.resolved_notes and os.path.isfile(self.resolved_notes)) else self.html_path
        try:
            return os.path.getmtime(target)
        except OSError:
            return 0.0

    def set_public_url(self, url: str):
        with self.lock:
            self.public_url = url

    def reload_notes(self, force: bool = True):
        current_mtime = self._current_watched_mtime()
        if not force and current_mtime == self.watched_mtime:
            return False, self.notes_version, self.total
        raw_html, slides_data, resolved_notes = load_deck_and_notes(self.html_path, self.notes_path)
        if not slides_data:
            return False, self.notes_version, self.total
        with self.cond:
            self.resolved_notes = resolved_notes
            self.slides_data = slides_data
            self.total = len(slides_data)
            self.index = max(0, min(self.total - 1, self.index))
            self.notes_version += 1
            self.updated_at = time.time()
            self.watched_mtime = current_mtime
            self.deck_html_injected = self._inject_deck_html(raw_html).encode("utf-8")
            self.phone_html = build_phone_html(slides_data, notes_version=self.notes_version).encode("utf-8")
            payload = self._snapshot_locked()
            subs = list(self.subscribers)
            self.cond.notify_all()
        msg = json.dumps(payload)
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass
        return True, self.notes_version, self.total

    def _snapshot_locked(self):
        return {
            "index": self.index,
            "total": self.total,
            "notesVersion": self.notes_version,
            "ts": self.updated_at,
        }

    def set_index(self, idx: int):
        idx = max(0, min(self.total - 1, int(idx)))
        with self.cond:
            changed = idx != self.index
            self.index = idx
            self.updated_at = time.time()
            payload = json.dumps(self._snapshot_locked())
            subs = list(self.subscribers)
            if changed:
                self.cond.notify_all()
        if changed:
            for q in subs:
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    pass
        return idx

    def snapshot(self):
        with self.lock:
            return self._snapshot_locked()

    def slides_payload(self):
        with self.lock:
            return {
                "notesVersion": self.notes_version,
                "slides": self.slides_data,
            }

    def info_payload(self):
        with self.lock:
            return {
                "pid": os.getpid(),
                "port": self.port,
                "network": self.network,
                "html": self.html_path,
                "notes": self.resolved_notes or "HTML 内置备注",
                "total": self.total,
                "notesVersion": self.notes_version,
                "presenterUrl": self.presenter_url,
                "localPhoneUrl": self.local_phone_url,
                "lanUrl": self.lan_url,
                "tailscaleUrl": self.tailscale_url,
                "publicUrl": self.public_url,
            }

    def wait_for_change(self, since_ts: float, client_idx: int, client_nv: int, timeout: float = 18.0):
        with self.cond:
            if (
                self.index != client_idx
                or (client_nv >= 0 and self.notes_version != client_nv)
                or self.updated_at > since_ts + 1e-6
            ):
                return self._snapshot_locked()
            self.cond.wait(timeout=timeout)
            return self._snapshot_locked()

    def subscribe(self):
        q = queue.Queue(maxsize=32)
        with self.lock:
            self.subscribers.add(q)
            q.put_nowait(json.dumps(self._snapshot_locked()))
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.subscribers.discard(q)


def make_handler(state: SyncState):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _is_local_direct(self) -> bool:
            peer = self.client_address[0] if self.client_address else ""
            if peer not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                return False
            for hdr in ("CF-Connecting-IP", "CF-Ray", "X-Forwarded-For", "X-Forwarded-Host"):
                if self.headers.get(hdr):
                    return False
            host = (self.headers.get("Host") or "").split(":")[0].lower()
            return host in ("127.0.0.1", "localhost", "::1")

        def _check_phone_token(self, query) -> bool:
            tok = ""
            if "token" in query and query["token"]:
                tok = query["token"][0]
            if not tok:
                auth = self.headers.get("Authorization", "")
                if auth.startswith("Bearer "):
                    tok = auth[7:].strip()
            if not tok:
                raw_cookie = self.headers.get("Cookie", "")
                if raw_cookie:
                    c = http.cookies.SimpleCookie()
                    c.load(raw_cookie)
                    if "ixdc_tp_token" in c:
                        tok = c["ixdc_tp_token"].value
            return bool(tok) and secrets.compare_digest(tok, state.token)

        def _send_bytes(self, code: int, body: bytes, ctype: str, extra_headers=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                if not self._is_local_direct():
                    self._send_bytes(
                        403,
                        "403 Forbidden: 演示画面仅限本机电脑打开。手机请使用带口令的 /phone?token=... 链接。".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                with state.lock:
                    html_bytes = state.deck_html_injected
                self._send_bytes(200, html_bytes, "text/html; charset=utf-8")
                return

            if path == "/phone":
                if not self._check_phone_token(query):
                    self._send_bytes(
                        403,
                        "访问受限：需要有效的提词访问口令（?token=...）。".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                extra = {
                    "Set-Cookie": f"ixdc_tp_token={state.token}; Path=/; HttpOnly; SameSite=Lax"
                }
                with state.lock:
                    phone_bytes = state.phone_html
                self._send_bytes(200, phone_bytes, "text/html; charset=utf-8", extra)
                return

            if path == "/api/state":
                if not (self._is_local_direct() or self._check_phone_token(query)):
                    self._send_bytes(403, b'{"error":"forbidden"}', "application/json; charset=utf-8")
                    return
                body = json.dumps(state.snapshot()).encode("utf-8")
                self._send_bytes(200, body, "application/json; charset=utf-8")
                return

            if path == "/api/slides":
                if not (self._is_local_direct() or self._check_phone_token(query)):
                    self._send_bytes(403, b'{"error":"forbidden"}', "application/json; charset=utf-8")
                    return
                body = json.dumps(state.slides_payload(), ensure_ascii=False).encode("utf-8")
                self._send_bytes(200, body, "application/json; charset=utf-8")
                return

            if path == "/api/info":
                if not self._is_local_direct():
                    self._send_bytes(403, b'{"error":"local only"}', "application/json; charset=utf-8")
                    return
                body = json.dumps(state.info_payload(), ensure_ascii=False).encode("utf-8")
                self._send_bytes(200, body, "application/json; charset=utf-8")
                return

            if path == "/api/poll":
                if not (self._is_local_direct() or self._check_phone_token(query)):
                    self._send_bytes(403, b'{"error":"forbidden"}', "application/json; charset=utf-8")
                    return
                try:
                    since_ts = float((query.get("since") or ["0"])[0])
                except Exception:
                    since_ts = 0.0
                try:
                    client_idx = int((query.get("idx") or ["-1"])[0])
                except Exception:
                    client_idx = -1
                try:
                    client_nv = int((query.get("nv") or ["-1"])[0])
                except Exception:
                    client_nv = -1
                snap = state.wait_for_change(since_ts, client_idx, client_nv, timeout=18.0)
                body = json.dumps(snap).encode("utf-8")
                self._send_bytes(200, body, "application/json; charset=utf-8")
                return

            if path == "/api/events":
                if not (self._is_local_direct() or self._check_phone_token(query)):
                    self._send_bytes(403, b'{"error":"forbidden"}', "application/json; charset=utf-8")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store, no-transform")
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("X-Robots-Tag", "noindex, nofollow")
                self.end_headers()

                def send_chunk(raw_bytes: bytes):
                    header = f"{len(raw_bytes):x}\r\n".encode("ascii")
                    self.wfile.write(header + raw_bytes + b"\r\n")
                    self.wfile.flush()

                q = state.subscribe()
                try:
                    send_chunk(b": " + b" " * 2048 + b"\n\n")
                    while True:
                        try:
                            data = q.get(timeout=15)
                            msg = f"data: {data}\n\n".encode("utf-8")
                        except queue.Empty:
                            msg = b": keepalive\n\n"
                        send_chunk(msg)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    state.unsubscribe(q)
                return

            if path == "/healthz":
                self._send_bytes(200, b"ok", "text/plain; charset=utf-8")
                return

            self._send_bytes(404, b"Not Found", "text/plain; charset=utf-8")

        def do_POST(self):
            parsed = urlparse(self.path)
            if not self._is_local_direct():
                self._send_bytes(403, b'{"error":"local presenter only"}', "application/json; charset=utf-8")
                return

            if parsed.path == "/api/reload":
                ok, nv, total = state.reload_notes(force=True)
                body = json.dumps({"ok": ok, "notesVersion": nv, "total": total}).encode("utf-8")
                self._send_bytes(200, body, "application/json; charset=utf-8")
                return

            if parsed.path == "/api/shutdown":
                body = json.dumps({"ok": True}).encode("utf-8")
                self._send_bytes(200, body, "application/json; charset=utf-8")
                if state.shutdown_cb:
                    threading.Timer(0.15, state.shutdown_cb).start()
                return

            if parsed.path != "/api/slide":
                self._send_bytes(404, b"Not Found", "text/plain; charset=utf-8")
                return

            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 4096:
                self._send_bytes(400, b'{"error":"bad length"}', "application/json; charset=utf-8")
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                idx = int(body["index"])
            except Exception:
                self._send_bytes(400, b'{"error":"invalid json"}', "application/json; charset=utf-8")
                return
            cur = state.set_index(idx)
            resp = json.dumps({"ok": True, "index": cur, "total": state.total}).encode("utf-8")
            self._send_bytes(200, resp, "application/json; charset=utf-8")

    return Handler


def get_lan_ip():
    for iface in ("en0", "en1"):
        try:
            out = subprocess.check_output(["ipconfig", "getifaddr", iface], stderr=subprocess.DEVNULL, text=True).strip()
            if out:
                return out
        except Exception:
            pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("223.5.5.5", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return None


def get_tailscale_ip():
    try:
        out = subprocess.check_output(["tailscale", "ip", "-4"], stderr=subprocess.DEVNULL, text=True).strip()
        return out.splitlines()[0] if out else None
    except Exception:
        return None


def create_launchers(html_path: str, notes_path: str, network: str, port: int):
    """在 HTML 同目录生成双击可运行的 macOS (.command) 与 Windows (.bat) 启动文件（含控制台菜单）。"""
    target_dir = os.path.dirname(os.path.abspath(html_path))
    script_abs = os.path.abspath(__file__)
    html_abs = os.path.abspath(html_path)
    stem = os.path.splitext(os.path.basename(html_abs))[0]
    notes_arg = f' --notes "{os.path.abspath(notes_path)}"' if notes_path else ""

    cmd_path = os.path.join(target_dir, f"启动提词同步-{stem}.command")
    cmd_content = (
        "#!/bin/bash\n"
        f'cd "{target_dir}"\n'
        'clear\n'
        f'python3 "{script_abs}" --html "{html_abs}"{notes_arg} --network {network} --port {port} --open-browser --console\n'
    )
    with open(cmd_path, "w", encoding="utf-8") as f:
        f.write(cmd_content)
    os.chmod(cmd_path, 0o755)

    bat_path = os.path.join(target_dir, f"启动提词同步-{stem}.bat")
    bat_content = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        f'cd /d "{target_dir}"\r\n'
        f'python "{script_abs}" --html "{html_abs}"{notes_arg} --network {network} --port {port} --open-browser --console\r\n'
        "pause\r\n"
    )
    with open(bat_path, "w", encoding="utf-8") as f:
        f.write(bat_content)

    return cmd_path, bat_path


def query_running_info(port: int):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info", timeout=1.5) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


def post_local(port: int, path: str):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST", data=b"{}")
    with urllib.request.urlopen(req, timeout=4) as resp:
        return json.loads(resp.read().decode("utf-8"))


def primary_phone_url(info: dict) -> str:
    net = info.get("network")
    if net == "public" and info.get("publicUrl"):
        return info["publicUrl"]
    if net == "tailscale" and info.get("tailscaleUrl"):
        return info["tailscaleUrl"]
    return info.get("lanUrl") or info.get("publicUrl") or info.get("localPhoneUrl") or ""


def print_status_banner(info: dict, heading: str):
    phone_main = primary_phone_url(info)
    print("\n================================================================", flush=True)
    print(heading, flush=True)
    print(f"👉 电脑端打开地址：{info.get('presenterUrl', '')}", flush=True)
    print(f"👉 手机端打开地址：{phone_main}", flush=True)
    backups = []
    for k, label in (("lanUrl", "局域网/热点"), ("publicUrl", "公网 HTTPS"), ("tailscaleUrl", "Tailscale")):
        v = info.get(k)
        if v and v != phone_main:
            backups.append(f"   · {label}：{v}")
    for line in backups:
        print(line, flush=True)
    print(f"📄 当前口播文件：{info.get('notes')}（保存修改会自动同步到手机，第 {info.get('notesVersion', 1)} 版）", flush=True)
    if info.get("network") == "wifi":
        print("⚠️  同 Wi-Fi 模式提示：电脑和手机均不能开 VPN（否则会拦截局域网访问）。", flush=True)
        print("💡 若仍打不开：推荐①改用手机开个人热点给电脑连，或②按 5 切为「手机流量 + 电脑 Wi-Fi」公网模式。", flush=True)
    print("================================================================\n", flush=True)


def run_existing_service_menu(port: int):
    """端口已有运行中服务时，展示地址与管理菜单（更新口播稿 / 打开电脑页 / 关闭服务 / 重启 / 切公网）。"""
    while True:
        info = query_running_info(port)
        if not info:
            print("服务已关闭。", flush=True)
            return "stopped"
        print_status_banner(info, f"ℹ️  提词同步服务正在运行中（PID: {info.get('pid')}）")
        next_net = "public" if info.get("network") != "public" else "wifi"
        next_net_label = "切为公网模式（手机用流量 + 电脑连 Wi-Fi）" if next_net == "public" else "切回同 Wi-Fi 模式"
        print("请选择操作：", flush=True)
        print("  [1] 更新口播稿（立即重读 .md 并同步到手机，手机链接不变）", flush=True)
        print("  [2] 用浏览器打开电脑端演示页", flush=True)
        print("  [3] 关闭当前提词服务", flush=True)
        print("  [4] 重启服务并生成新链接", flush=True)
        print(f"  [5] {next_net_label}", flush=True)
        print("  [0] 退出此菜单（保持服务在后台继续运行）", flush=True)
        try:
            choice = input("请输入序号并回车: ").strip()
        except EOFError:
            return "exit"
        if choice == "1":
            try:
                res = post_local(port, "/api/reload")
                print(f"✅ 已重新加载口播稿（共 {res.get('total')} 页，当前版本 v{res.get('notesVersion')}），手机端将自动刷新。", flush=True)
            except Exception as e:
                print(f"更新失败: {e}", flush=True)
        elif choice == "2":
            webbrowser.open(info.get("presenterUrl", f"http://127.0.0.1:{port}/"))
            print("✅ 已调用浏览器打开电脑演示页。", flush=True)
        elif choice == "3":
            try:
                post_local(port, "/api/shutdown")
                for _ in range(20):
                    if not query_running_info(port):
                        break
                    time.sleep(0.15)
                print("✅ 提词同步服务已关闭。", flush=True)
            except Exception as e:
                print(f"关闭时出现异常: {e}", flush=True)
            return "stopped"
        elif choice in ("4", "5"):
            try:
                post_local(port, "/api/shutdown")
                for _ in range(25):
                    if not query_running_info(port):
                        break
                    time.sleep(0.15)
            except Exception:
                pass
            return f"switch:{next_net}" if choice == "5" else "restart"
        elif choice == "0":
            print("已退出菜单，提词服务继续在后台运行。", flush=True)
            return "exit"
        else:
            print("请输入 0–5。", flush=True)


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        _, exc, _ = sys.exc_info()
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def main():
    parser = argparse.ArgumentParser(description="电脑演示端 + 手机随动口播提词同步服务")
    parser.add_argument("--html", default=DEFAULT_DEMO_HTML, help="演示 HTML 文件路径")
    parser.add_argument("--notes", default="", help="外置 Markdown 口播稿路径（留空则自动探测或读取 HTML 内置备注）")
    parser.add_argument("--check", action="store_true", help="离线检查口播稿，完成后直接退出")
    parser.add_argument("--port", type=int, default=8765, help="本地监听端口（默认 8765）")
    parser.add_argument("--token", default="", help="自定义手机访问口令（留空则每次随机生成）")
    parser.add_argument(
        "--network",
        choices=("wifi", "public", "tailscale", "none"),
        default="wifi",
        help="联网方式：wifi（默认，同 Wi-Fi/热点直连）| public（公网 HTTPS 隧道）| tailscale | none",
    )
    parser.add_argument("--open-browser", action="store_true", help="启动后自动在电脑默认浏览器打开演示页")
    parser.add_argument("--console", action="store_true", help="开启交互式控制菜单（查看地址、更新口播稿、关闭服务）")
    parser.add_argument("--make-launcher", action="store_true", help="在 HTML 同目录生成双击启动文件并启动服务")
    parser.add_argument("--make-launcher-only", action="store_true", help="仅生成双击启动文件后退出")
    args = parser.parse_args()

    if not os.path.isfile(args.html):
        print(f"找不到 HTML 文件: {args.html}", file=sys.stderr)
        sys.exit(1)

    if args.check:
        issues = []
        _, slides, _ = load_deck_and_notes(args.html, args.notes, diagnostics=issues)
        if not slides:
            issues.append("没有识别到幻灯片")
        print(f"检查 {len(slides)} 页，发现 {len(issues)} 个问题")
        for issue in issues:
            print(f"- {issue}")
        if issues:
            sys.exit(1)
        return

    if args.make_launcher or args.make_launcher_only:
        _, _, resolved_notes_preview = load_deck_and_notes(args.html, args.notes)
        cmd_path, bat_path = create_launchers(args.html, resolved_notes_preview, args.network, args.port)
        print(f"已生成 macOS 双击启动器：{cmd_path}", flush=True)
        print(f"已生成 Windows 双击启动器：{bat_path}", flush=True)
        if args.make_launcher_only:
            return

    if args.console and query_running_info(args.port):
        action = run_existing_service_menu(args.port)
        if action.startswith("switch:"):
            args.network = action.split(":", 1)[1]
        elif action != "restart":
            return

    token = args.token.strip() or secrets.token_urlsafe(12)
    try:
        state = SyncState(args.html, args.notes, args.network, args.port, token)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    lan_ip = get_lan_ip()
    if lan_ip:
        state.lan_url = f"http://{lan_ip}:{args.port}/phone?token={token}"
    if args.network in ("tailscale", "public"):
        ts_ip = get_tailscale_ip()
        if ts_ip:
            state.tailscale_url = f"http://{ts_ip}:{args.port}/phone?token={token}"

    try:
        server = QuietThreadingHTTPServer(("0.0.0.0", args.port), make_handler(state))
    except OSError as e:
        print(f"端口 {args.port} 启动失败：{e}（如已有旧服务在运行，可先关闭或加 --console 管理）", file=sys.stderr)
        sys.exit(1)

    tunnel_holder = {"proc": None}
    stop_event = threading.Event()
    tunnel_ready_event = threading.Event()

    def trigger_shutdown():
        stop_event.set()
        proc = tunnel_holder["proc"]
        if proc and proc.poll() is None:
            proc.terminate()
        threading.Thread(target=server.shutdown, daemon=True).start()

    state.shutdown_cb = trigger_shutdown

    # 后台定时检查口播文件 mtime，保存即自动热更新
    def notes_watcher():
        while not stop_event.wait(1.0):
            try:
                changed, nv, total = state.reload_notes(force=False)
                if changed:
                    print(f"[自动同步] 检测到口播稿改动，已自动热更新（共 {total} 页，v{nv}）", flush=True)
            except Exception:
                pass

    threading.Thread(target=notes_watcher, daemon=True).start()

    if args.network == "public":
        cf = shutil.which("cloudflared")
        ssh_bin = shutil.which("ssh")

        def run_cloudflare_once():
            if not cf:
                return False
            cf_env = os.environ.copy()
            for k in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
                cf_env.pop(k, None)
            proc = subprocess.Popen(
                [cf, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{args.port}"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=cf_env,
            )
            tunnel_holder["proc"] = proc
            found = False
            for line in proc.stdout:
                m = re.search(r"(https://[a-z0-9-]+\.trycloudflare\.com)", line)
                if m and not found:
                    found = True
                    url = f"{m.group(1)}/phone?token={token}"
                    state.set_public_url(url)
                    tunnel_ready_event.set()
                    if not args.console:
                        print(f"手机公网提词地址（Cloudflare）：{url}", flush=True)
                elif "ERR" in line or "failed" in line.lower():
                    if not args.console:
                        print(f"[cloudflared] {line.strip()}", file=sys.stderr, flush=True)
            proc.wait()
            return found

        def run_ssh_tunnel():
            if not ssh_bin:
                tunnel_ready_event.set()
                print("未检测到 ssh，无法建立公网备用隧道。", file=sys.stderr, flush=True)
                return
            while not stop_event.is_set():
                proc = subprocess.Popen(
                    [
                        ssh_bin,
                        "-o", "StrictHostKeyChecking=no",
                        "-o", "ConnectTimeout=8",
                        "-o", "ServerAliveInterval=30",
                        "-o", "ServerAliveCountMax=3",
                        "-R", f"80:127.0.0.1:{args.port}",
                        "nokey@localhost.run",
                        "--", "--output", "json",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                tunnel_holder["proc"] = proc
                found = False
                for line in proc.stdout:
                    line = line.strip()
                    if not line.startswith("{"):
                        continue
                    try:
                        evt = json.loads(line)
                    except Exception:
                        continue
                    addr = (evt.get("data") or {}).get("address")
                    if addr and not found:
                        found = True
                        url = f"https://{addr}/phone?token={token}"
                        state.set_public_url(url)
                        tunnel_ready_event.set()
                        if not args.console:
                            print(f"手机公网提词地址（SSH）：{url}", flush=True)
                proc.wait()
                if stop_event.is_set():
                    break
                print("[tunnel] 公网隧道断开，3 秒后自动重连…", flush=True)
                stop_event.wait(3)

        def tunnel_worker():
            if cf:
                ok = run_cloudflare_once()
                if ok or stop_event.is_set():
                    tunnel_ready_event.set()
                    return
                print("[tunnel] Cloudflare 暂不可用或限流，自动切换至备用 SSH 公网隧道…", flush=True)
            run_ssh_tunnel()

        threading.Thread(target=tunnel_worker, daemon=True).start()
    else:
        tunnel_ready_event.set()

    signal.signal(signal.SIGINT, lambda s, f: trigger_shutdown())
    signal.signal(signal.SIGTERM, lambda s, f: trigger_shutdown())

    if not args.console:
        notes_desc = state.resolved_notes if state.resolved_notes else "HTML 内置备注"
        print(f"已加载演示：{args.html}（共 {state.total} 页）", flush=True)
        print(f"口播来源：{notes_desc}", flush=True)
        print(f"联网模式：{args.network}", flush=True)
        print(f"电脑演示地址（仅本机可用）：{state.presenter_url}", flush=True)
        print(f"本机测试提词地址：{state.local_phone_url}", flush=True)
        if state.lan_url:
            print(f"局域网/热点提词地址：{state.lan_url}", flush=True)
        if state.tailscale_url:
            print(f"Tailscale 提词地址：{state.tailscale_url}", flush=True)
        if args.network == "wifi":
            print("⚠️  同 Wi-Fi 模式提示：电脑和手机均不能开 VPN；若打不开，请改用手机开热点或切 --network public（手机用流量+电脑连 Wi-Fi）。", flush=True)
        if args.open_browser:
            threading.Timer(0.6, lambda: webbrowser.open(state.presenter_url)).start()
        try:
            server.serve_forever()
        finally:
            trigger_shutdown()
            server.server_close()
        return

    # 交互式双击控制台模式
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    if args.network == "public":
        print("正在建立公网 HTTPS 隧道，请稍等几秒…", flush=True)
        tunnel_ready_event.wait(timeout=10.0)
    if args.open_browser:
        webbrowser.open(state.presenter_url)

    try:
        while not stop_event.is_set():
            print_status_banner(state.info_payload(), "✅ HTML 演讲提词同步服务已就绪")
            next_net = "public" if args.network != "public" else "wifi"
            next_net_label = "切为公网模式（手机用流量 + 电脑连 Wi-Fi）" if next_net == "public" else "切回同 Wi-Fi 模式"
            print("请选择操作：", flush=True)
            print("  [1] 更新口播稿（立即重读 .md 并推送到手机）", flush=True)
            print("  [2] 重新用浏览器打开电脑端演示页", flush=True)
            print("  [3] 刷新查看当前两端地址", flush=True)
            print("  [4] 关闭服务并退出", flush=True)
            print(f"  [5] {next_net_label}", flush=True)
            try:
                choice = input("请输入序号并回车: ").strip()
            except EOFError:
                break
            if choice == "1":
                ok, nv, total = state.reload_notes(force=True)
                print(f"✅ 口播稿已重新加载（共 {total} 页，v{nv}），手机端已同步。", flush=True)
            elif choice == "2":
                webbrowser.open(state.presenter_url)
                print("✅ 已打开电脑演示页。", flush=True)
            elif choice == "3":
                continue
            elif choice in ("4", "q", "exit"):
                print("正在关闭提词同步服务…", flush=True)
                break
            elif choice == "5":
                print(f"正在重启切换至 {next_net} 模式…", flush=True)
                trigger_shutdown()
                server_thread.join(timeout=3)
                server.server_close()
                os.execv(
                    sys.executable,
                    [sys.executable, os.path.abspath(__file__), "--html", args.html]
                    + (["--notes", args.notes] if args.notes else [])
                    + ["--network", next_net, "--port", str(args.port), "--console"],
                )
            else:
                print("请输入 1–5。", flush=True)
    finally:
        trigger_shutdown()
        server_thread.join(timeout=3)
        server.server_close()
        print("服务已安全退出。", flush=True)


if __name__ == "__main__":
    main()
