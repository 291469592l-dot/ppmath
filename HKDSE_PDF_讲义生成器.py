# -*- coding: utf-8 -*-
"""
HKDSE 数学原版 PDF 智能裁切拼接讲义生成器 + 本地交互服务
用法：
  1) 双击同目录下 `启动_HKDSE备课看板与PDF生成器.bat` 自动启动并打开网页看板
  2) 或命令行测试：uv run --with pymupdf python HKDSE_PDF_讲义生成器.py --test
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pymupdf

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HTML_FILE = (
    os.path.join(BASE_DIR, "index.html")
    if os.path.exists(os.path.join(BASE_DIR, "index.html"))
    else os.path.join(BASE_DIR, "HKDSE_Maths_2012-2025_题型演变交互看板.html")
)
INDEX_FILE = os.path.join(BASE_DIR, "hkdse_pdf_crop_index.json")
OUTPUT_DIR = os.path.join(BASE_DIR, "生成讲义")
CUSTOM_SOL_DIR = os.path.join(BASE_DIR, "自定义题解")


def ensure_custom_sol_dir():
    os.makedirs(CUSTOM_SOL_DIR, exist_ok=True)
    readme = os.path.join(CUSTOM_SOL_DIR, "如何放题解图片说明.txt")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8") as f:
            f.write(
                "【自定义过程题解图片放置指南】\n"
                "把你收集的网页截图、手写步骤照片直接放进本文件夹，按题号命名即可自动挂载：\n"
                "  - Paper 2 MC 示例：2025_P2_Q34.png  或  P2-2025-Q34.jpg\n"
                "  - Paper 1 长问答示例：2025_P1_Q19.png  或  P1-2025-Q19.jpg\n"
                "  - 一道题有多张过程图：2025_P2_Q34_1.png、2025_P2_Q34_2.png\n"
                "放好后，无需转 PDF！在看板点开该题「📝 解析」或在导出「教师同页带解版 / iPad 横屏教师版」PDF 时会自动嵌入！\n"
            )


def find_custom_solution_images(qid):
    """Find custom worked-solution image files matching qid (e.g. P2-2025-Q34) inside 自定义题解/."""
    if not os.path.isdir(CUSTOM_SOL_DIR):
        return []
    m = re.match(r"^(P1|P2)-([A-Za-z0-9_\-\u4e00-\u9fff]+)-Q(\d+)$", (qid or "").strip())
    if not m:
        return []
    kind, yr, qnum = m.group(1), m.group(2), m.group(3)
    prefixes = [
        f"{yr}_{kind}_Q{qnum}".lower(),
        f"{yr} {kind} Q{qnum}".lower(),
        f"{kind}-{yr}-Q{qnum}".lower(),
        f"{yr}_{kind}_{qnum}".lower(),
        f"{yr}{kind}Q{qnum}".lower(),
    ]
    valid_ext = (".png", ".jpg", ".jpeg", ".webp")
    hits = []
    for fn in sorted(os.listdir(CUSTOM_SOL_DIR)):
        low = fn.lower()
        if not low.endswith(valid_ext):
            continue
        stem = os.path.splitext(low)[0]
        for pref in prefixes:
            if stem == pref or stem.startswith(pref + "_") or stem.startswith(pref + "-") or stem.startswith(pref + " "):
                hits.append(fn)
                break
    return hits


def place_image_file_on_doc(out_doc, cur_page, cur_y, img_path, banner=None, max_h=340.0):
    """Embed a local worked-solution image cleanly into a Portrait A4 page."""
    pix = pymupdf.Pixmap(img_path)
    iw, ih = max(1, pix.width), max(1, pix.height)
    scale = min(CONTENT_W / iw, max_h / ih, 0.72)
    dw, dh = iw * scale, ih * scale
    banner_h = 28.0 if banner else 0.0
    if cur_page is None or (cur_y + banner_h + dh > A4_H - MARGIN_BOTTOM):
        cur_page = out_doc.new_page(width=A4_W, height=A4_H)
        cur_y = MARGIN_TOP
    if banner:
        cur_y = draw_question_banner(cur_page, cur_y, banner[0], banner[1], banner[2])
    x0 = MARGIN_X + (CONTENT_W - dw) / 2.0
    cur_page.insert_image(pymupdf.Rect(x0, cur_y, x0 + dw, cur_y + dh), filename=img_path)
    return cur_page, cur_y + dh + 8.0


def place_image_file_in_box(page, img_path, box_rect):
    pix = pymupdf.Pixmap(img_path)
    iw, ih = max(1, pix.width), max(1, pix.height)
    scale = min(box_rect.width / iw, box_rect.height / ih, 0.95)
    dw, dh = iw * scale, ih * scale
    dx = box_rect.x0 + (box_rect.width - dw) / 2.0
    page.insert_image(pymupdf.Rect(dx, box_rect.y0, dx + dw, box_rect.y0 + dh), filename=img_path)
    return box_rect.y0 + dh

A4_W, A4_H = 595.0, 842.0
MARGIN_X = 36.0
MARGIN_TOP = 44.0
MARGIN_BOTTOM = 40.0
CONTENT_W = A4_W - 2 * MARGIN_X

NAVY = (22 / 255, 46 / 255, 77 / 255)
TEAL = (15 / 255, 118 / 255, 110 / 255)
CRIMSON = (155 / 255, 44 / 255, 44 / 255)
AMBER = (180 / 255, 83 / 255, 9 / 255)
AMBER_BG = (255 / 255, 251 / 255, 235 / 255)
SLATE = (71 / 255, 85 / 255, 105 / 255)
LIGHT_BG = (241 / 255, 245 / 255, 249 / 255)
BORDER_COL = (203 / 255, 213 / 255, 225 / 255)
WHITE = (1.0, 1.0, 1.0)
DARK_TEXT = (30 / 255, 41 / 255, 59 / 255)

_META_CACHE = None
_INDEX_CACHE = None
_FONT_INFO = None


def get_cjk_font():
    """Return (fontname, fontfile) for crisp Chinese text rendering in PyMuPDF."""
    global _FONT_INFO
    if _FONT_INFO is not None:
        return _FONT_INFO
    candidates = [
        ("msyh", r"C:\Windows\Fonts\msyh.ttc"),
        ("simhei", r"C:\Windows\Fonts\simhei.ttf"),
        ("simsun", r"C:\Windows\Fonts\simsun.ttc"),
        ("pingfang", "/System/Library/Fonts/PingFang.ttc"),
        ("stheiti", "/System/Library/Fonts/STHeiti Light.ttc"),
        ("notocjk", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        ("notocjk2", "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"),
    ]
    for name, path in candidates:
        if os.path.exists(path):
            _FONT_INFO = (name, path)
            return _FONT_INFO
    _FONT_INFO = ("china-s", None)
    return _FONT_INFO


def ensure_page_font(page):
    fname, fpath = get_cjk_font()
    if fpath:
        page.insert_font(fontname=fname, fontfile=fpath)
    return fname


def load_index():
    global _INDEX_CACHE
    if _INDEX_CACHE is None:
        if not os.path.exists(INDEX_FILE):
            raise FileNotFoundError(f"未找到 PDF 坐标索引文件：{INDEX_FILE}")
        with open(INDEX_FILE, "r", encoding="utf-8") as f:
            _INDEX_CACHE = json.load(f)
    return _INDEX_CACHE


def load_metadata_from_html():
    """Extract embedded DATA json from the HTML dashboard so metadata stays 100% in sync."""
    global _META_CACHE
    if _META_CACHE is not None:
        return _META_CACHE
    with open(HTML_FILE, "r", encoding="utf-8") as f:
        html = f.read()
    m = re.search(r"const DATA = (\{.*?\});\s*\n", html, re.S)
    if not m:
        raise RuntimeError("无法从 HTML 看板中解析题库元数据")
    raw = m.group(1).replace("<\\/", "</")
    data = json.loads(raw)
    p1_map = {q["id"]: q for q in data["p1"]}
    mc_map = {m_item["id"]: m_item for m_item in data["mc"]}
    _META_CACHE = {"p1": p1_map, "mc": mc_map, "raw": data}
    return _META_CACHE


def safe_filename(name):
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    return cleaned or "HKDSE_Maths_精选讲义"


def add_running_chrome(doc, title, skip_first=False):
    total = len(doc)
    for idx, page in enumerate(doc):
        if skip_first and idx == 0:
            continue
        pw, ph = page.rect.width, page.rect.height
        mx = 28.0 if pw > ph else MARGIN_X
        fname = ensure_page_font(page)
        # Top subtle rule & header
        page.draw_line((mx, 30), (pw - mx, 30), color=BORDER_COL, width=0.6)
        page.insert_text((mx, 23), title, fontname=fname, fontsize=8.5, color=SLATE)
        page.insert_textbox(
            pymupdf.Rect(pw - mx - 210, 14, pw - mx, 28),
            "HKDSE Mathematics (Compulsory Part)",
            fontname=fname, fontsize=8, color=SLATE, align=2,
        )
        # Bottom footer
        page.draw_line((mx, ph - 28), (pw - mx, ph - 28), color=BORDER_COL, width=0.6)
        page.insert_textbox(
            pymupdf.Rect(mx, ph - 23, pw - mx, ph - 8),
            f"第 {idx + 1} 页 / 共 {total} 页",
            fontname=fname, fontsize=8.5, color=SLATE, align=1,
        )


def truncate_label(text, max_chars):
    text = (text or "").strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip(" ,;/·-(") + "…"


def draw_question_banner(page, y, label, sublabel, accent_color=NAVY):
    fname = ensure_page_font(page)
    h = 22.0
    rect = pymupdf.Rect(MARGIN_X, y, A4_W - MARGIN_X, y + h)
    page.draw_rect(rect, color=accent_color, fill=LIGHT_BG, width=0.6)
    # Left accent strip
    page.draw_rect(pymupdf.Rect(MARGIN_X, y, MARGIN_X + 4.5, y + h), color=accent_color, fill=accent_color)
    page.insert_text((MARGIN_X + 10, y + 14.5), label, fontname=fname, fontsize=9.5, color=accent_color)
    if sublabel:
        page.insert_textbox(
            pymupdf.Rect(MARGIN_X + 235, y + 4.5, A4_W - MARGIN_X - 8, y + h - 2),
            sublabel, fontname=fname, fontsize=8.2, color=SLATE, align=2,
        )
    return y + h + 6.0


def draw_cp_tip_box(page, y, text):
    fname = ensure_page_font(page)
    # Estimate height cleanly
    est_lines = max(1, (len(text) // 46) + 1)
    h = max(24.0, est_lines * 13.0 + 10.0)
    if y + h > A4_H - MARGIN_BOTTOM:
        return None
    rect = pymupdf.Rect(MARGIN_X, y, A4_W - MARGIN_X, y + h)
    page.draw_rect(rect, color=(252/255, 211/255, 77/255), fill=AMBER_BG, width=0.6)
    page.draw_rect(pymupdf.Rect(MARGIN_X, y, MARGIN_X + 3.5, y + h), color=AMBER, fill=AMBER)
    page.insert_textbox(
        pymupdf.Rect(MARGIN_X + 9, y + 5, A4_W - MARGIN_X - 8, y + h - 3),
        text, fontname=fname, fontsize=8.5, color=(120/255, 53/255, 15/255), align=0,
    )
    return y + h + 8.0


def draw_cover_page(out_doc, title, subtitle, p1_items, mc_items, edition_label="", student_name=""):
    page = out_doc.new_page(width=A4_W, height=A4_H)
    fname = ensure_page_font(page)

    # Top Navy Banner
    page.draw_rect(pymupdf.Rect(0, 0, A4_W, 175), color=NAVY, fill=NAVY)
    accent_col = AMBER if "教师" in edition_label else TEAL
    page.draw_rect(pymupdf.Rect(0, 175, A4_W, 181), color=accent_col, fill=accent_col)

    page.insert_text((MARGIN_X, 55), "HKDSE MATHEMATICS · COMPULSORY PART", fontname=fname, fontsize=10, color=(153/255, 246/255, 228/255))
    if edition_label:
        pill_w = 172.0
        pill_rect = pymupdf.Rect(A4_W - MARGIN_X - pill_w, 39, A4_W - MARGIN_X, 61)
        page.draw_rect(pill_rect, color=accent_col, fill=accent_col, width=0.5)
        page.insert_textbox(
            pymupdf.Rect(pill_rect.x0 + 4, pill_rect.y0 + 4.5, pill_rect.x1 - 4, pill_rect.y1 - 2),
            edition_label, fontname=fname, fontsize=8.8, color=WHITE, align=1,
        )
    page.insert_textbox(
        pymupdf.Rect(MARGIN_X, 70, A4_W - MARGIN_X, 130),
        title, fontname=fname, fontsize=22, color=WHITE, align=0,
    )
    sub_display = subtitle
    if student_name:
        sub_display = f"专属学员：{student_name}   |   {subtitle}"
    page.insert_textbox(
        pymupdf.Rect(MARGIN_X, 132, A4_W - MARGIN_X, 165),
        sub_display, fontname=fname, fontsize=10.5, color=(226/255, 232/255, 240/255), align=0,
    )

    # Summary Stat Boxes
    y = 205.0
    p1_marks = sum(int(x["marks"]) for x in p1_items)
    third_lbl = "讲义版本" if edition_label else "生成日期"
    third_val = edition_label.split("·")[0].strip() if edition_label else datetime.date.today().strftime("%Y-%m-%d")
    if edition_label:
        third_val = f"{third_val} ({datetime.date.today().strftime('%m/%d')})"
    stats = [
        ("Paper 1 长问答", f"{len(p1_items)} 题（共 {p1_marks} 分）", NAVY),
        ("Paper 2 杀手 MC", f"{len(mc_items)} 题", TEAL),
        (third_lbl, third_val, AMBER if "教师" in edition_label else SLATE),
    ]
    box_w = (CONTENT_W - 20) / 3.0
    for i, (lbl, val, col) in enumerate(stats):
        bx = MARGIN_X + i * (box_w + 10)
        page.draw_rect(pymupdf.Rect(bx, y, bx + box_w, y + 54), color=BORDER_COL, fill=LIGHT_BG, width=0.7)
        page.draw_rect(pymupdf.Rect(bx, y, bx + 4, y + 54), color=col, fill=col)
        page.insert_text((bx + 12, y + 19), lbl, fontname=fname, fontsize=8.5, color=SLATE)
        page.insert_text((bx + 12, y + 40), val, fontname=fname, fontsize=13, color=col)

    # Table of Contents
    y = 284.0
    page.insert_text((MARGIN_X, y), "本次讲义题目目录 (Contents)", fontname=fname, fontsize=12, color=NAVY)
    y += 10
    page.draw_line((MARGIN_X, y), (A4_W - MARGIN_X, y), color=NAVY, width=1.0)
    y += 14

    def write_toc_line(idx_str, main_txt, right_txt, col=DARK_TEXT):
        nonlocal page, y, fname
        if y > A4_H - 55:
            page = out_doc.new_page(width=A4_W, height=A4_H)
            fname = ensure_page_font(page)
            y = MARGIN_TOP + 10
        page.insert_text((MARGIN_X, y), idx_str, fontname=fname, fontsize=9, color=TEAL)
        page.insert_text((MARGIN_X + 34, y), truncate_label(main_txt, 50), fontname=fname, fontsize=9, color=col)
        page.insert_textbox(
            pymupdf.Rect(A4_W - MARGIN_X - 155, y - 9, A4_W - MARGIN_X, y + 5),
            truncate_label(right_txt, 22), fontname=fname, fontsize=8.2, color=SLATE, align=2,
        )
        page.draw_line((MARGIN_X, y + 5), (A4_W - MARGIN_X, y + 5), color=(235/255, 240/255, 245/255), width=0.4)
        y += 18

    if p1_items:
        page.insert_text((MARGIN_X, y), "一、Paper 1 精选长问答", fontname=fname, fontsize=10, color=NAVY)
        y += 16
        for i, q in enumerate(p1_items, 1):
            write_toc_line(
                f"#{i:02d}",
                f"{q['year']} P1 Q{q['q']} ({q['section']}, {q['marks']}分) · {q['topic_cn']} — {q['subtopics']}",
                f"CP: {truncate_label(q['cp_rating'], 18)}",
            )
        y += 8

    if mc_items:
        if y > A4_H - 90:
            page = out_doc.new_page(width=A4_W, height=A4_H)
            fname = ensure_page_font(page)
            y = MARGIN_TOP + 10
        page.insert_text((MARGIN_X, y), "二、Paper 2 官方 CP「杀手 MC」精选", fontname=fname, fontsize=10, color=TEAL)
        y += 16
        for i, m in enumerate(mc_items, 1):
            write_toc_line(
                f"M{i:02d}",
                f"{m['year']} P2 Q{m['q']} · {m['topic_cn']}",
                f"全港答对率 {m['correct_rate']}",
            )


def place_clip_on_doc(
    out_doc, cur_page, cur_y, src_doc, src_page_idx, clip_frac,
    max_scale=1.0, banner=None, workspace_pt=0.0, keep_on_current_if_fits=False
):
    """
    Place a cropped region from src_doc[src_page_idx] onto out_doc using crisp 250 DPI upright pixmap rendering.
    Using get_pixmap(clip=...) guarantees 100% upright orientation even on rotated source PDFs (90/180/270 deg),
    strips off-clip invisible text bleed, and keeps PDF file size compact (~1-3 MB) for instant WeChat sharing.
    Returns (cur_page, new_y).
    """
    src_pg = src_doc[src_page_idx]
    sw, sh = src_pg.rect.width, src_pg.rect.height
    x0 = sw * clip_frac["x0"]
    x1 = sw * clip_frac["x1"]
    y0 = sh * clip_frac["y0"]
    y1 = sh * clip_frac["y1"]
    if y1 <= y0 + 5:
        y1 = min(sh, y0 + 80)
    clip_rect = pymupdf.Rect(x0, y0, x1, y1)

    cw, ch = clip_rect.width, clip_rect.height
    scale = min(CONTENT_W / cw, max_scale)
    draw_w = cw * scale
    draw_h = ch * scale

    banner_h = 28.0 if banner else 0.0
    max_avail_full = A4_H - MARGIN_TOP - MARGIN_BOTTOM - banner_h
    if keep_on_current_if_fits and cur_page is not None:
        # Allow fitting right under an Appendix header by scaling down modestly (down to 72% width)
        avail_here = (A4_H - MARGIN_BOTTOM) - cur_y - banner_h
        if avail_here > 300 and draw_h > avail_here:
            fit_scale = avail_here / ch
            if fit_scale >= scale * 0.72:
                scale = fit_scale
                draw_w = cw * scale
                draw_h = ch * scale

    if draw_h > max_avail_full:
        scale = max_avail_full / ch
        draw_w = cw * scale
        draw_h = ch * scale

    needed = draw_h + banner_h + min(workspace_pt, 60.0)
    if cur_page is None or (cur_y + needed > A4_H - MARGIN_BOTTOM):
        cur_page = out_doc.new_page(width=A4_W, height=A4_H)
        cur_y = MARGIN_TOP

    if banner:
        cur_y = draw_question_banner(cur_page, cur_y, banner[0], banner[1], banner[2])

    # Render upright high-DPI grayscale/RGB crop cleanly (respects /Rotate metadata automatically!)
    pix = src_pg.get_pixmap(dpi=250, clip=clip_rect, alpha=False, colorspace=pymupdf.csGRAY)
    img_bytes = pix.tobytes("jpeg", jpg_quality=90)

    # Center horizontally within margins
    dx = MARGIN_X + (CONTENT_W - draw_w) / 2.0
    target = pymupdf.Rect(dx, cur_y, dx + draw_w, cur_y + draw_h)
    cur_page.insert_image(target, stream=img_bytes)
    cur_y += draw_h + 10.0

    # Optional clean workspace with subtle dashed guide or blank space
    if workspace_pt > 0:
        avail_space = (A4_H - MARGIN_BOTTOM) - cur_y
        add_space = min(workspace_pt, max(0.0, avail_space))
        if add_space >= 30:
            ws_rect = pymupdf.Rect(MARGIN_X, cur_y, A4_W - MARGIN_X, cur_y + add_space - 6)
            cur_page.draw_rect(ws_rect, color=(226/255, 232/255, 240/255), width=0.5, dashes="[3 3]")
        cur_y += add_space + 4.0

    return cur_page, cur_y


def draw_dot_grid_notes_area(page, rect, header_text="手写解题与笔记区 · Working & Notes (iPad GoodNotes)"):
    """Draw a clean GoodNotes-style subtle 5mm dot-grid workspace inside rect."""
    fname = ensure_page_font(page)
    page.draw_rect(rect, color=BORDER_COL, fill=(252/255, 253/255, 255/255), width=0.7)
    hdr_h = 20.0
    page.draw_rect(pymupdf.Rect(rect.x0, rect.y0, rect.x1, rect.y0 + hdr_h), color=BORDER_COL, fill=LIGHT_BG, width=0.5)
    page.insert_text((rect.x0 + 10, rect.y0 + 13.5), header_text, fontname=fname, fontsize=8.2, color=SLATE)
    step = 16.0
    dot_col = (203/255, 213/255, 225/255)
    shape = page.new_shape()
    y = rect.y0 + hdr_h + 14.0
    while y < rect.y1 - 8.0:
        x = rect.x0 + 14.0
        while x < rect.x1 - 8.0:
            shape.draw_circle(pymupdf.Point(x, y), 0.75)
            x += step
        y += step
    shape.finish(color=None, fill=dot_col)
    shape.commit()


def place_crop_in_box(page, src_doc, src_page_idx, clip_frac, box_rect, dpi=240):
    """Render a crisp upright 240 DPI grayscale crop and fit proportionally at top of box_rect. Returns bottom y."""
    src_pg = src_doc[src_page_idx]
    sw, sh = src_pg.rect.width, src_pg.rect.height
    clip_rect = pymupdf.Rect(
        sw * clip_frac["x0"], sh * clip_frac["y0"],
        sw * clip_frac["x1"], sh * clip_frac["y1"],
    )
    cw = max(1.0, clip_rect.width)
    ch = max(1.0, clip_rect.height)
    scale = min(box_rect.width / cw, box_rect.height / ch, 1.08)
    dw = cw * scale
    dh = ch * scale
    pix = src_pg.get_pixmap(dpi=dpi, clip=clip_rect, alpha=False, colorspace=pymupdf.csGRAY)
    img_bytes = pix.tobytes("jpg", jpg_quality=90)
    dx = box_rect.x0 + (box_rect.width - dw) / 2.0
    target = pymupdf.Rect(dx, box_rect.y0, dx + dw, box_rect.y0 + dh)
    page.insert_image(target, stream=img_bytes)
    return target.y1


def draw_box_banner(page, rect, label, sublabel, accent_color=NAVY):
    fname = ensure_page_font(page)
    page.draw_rect(rect, color=accent_color, fill=LIGHT_BG, width=0.6)
    page.draw_rect(pymupdf.Rect(rect.x0, rect.y0, rect.x0 + 4.5, rect.y1), color=accent_color, fill=accent_color)
    page.insert_text((rect.x0 + 10, rect.y0 + 14.5), label, fontname=fname, fontsize=9.0, color=accent_color)
    if sublabel:
        page.insert_textbox(
            pymupdf.Rect(rect.x0 + rect.width * 0.56, rect.y0 + 4.5, rect.x1 - 7, rect.y1 - 2),
            sublabel, fontname=fname, fontsize=7.8, color=SLATE, align=2,
        )


def draw_box_cp_tip(page, rect, text):
    fname = ensure_page_font(page)
    page.draw_rect(rect, color=(252/255, 211/255, 77/255), fill=AMBER_BG, width=0.6)
    page.draw_rect(pymupdf.Rect(rect.x0, rect.y0, rect.x0 + 3.5, rect.y1), color=AMBER, fill=AMBER)
    page.insert_textbox(
        pymupdf.Rect(rect.x0 + 9, rect.y0 + 5, rect.x1 - 7, rect.y1 - 4),
        text, fontname=fname, fontsize=8.0, color=(120/255, 53/255, 15/255), align=0,
    )


def draw_ipad_cover_page(out_doc, title, subtitle, p1_items, mc_items, edition_label="", student_name=""):
    LW, LH = A4_H, A4_W  # 842 x 595 landscape
    page = out_doc.new_page(width=LW, height=LH)
    fname = ensure_page_font(page)
    accent_col = AMBER if "教师" in edition_label else TEAL
    page.draw_rect(pymupdf.Rect(0, 0, LW, 148), color=NAVY, fill=NAVY)
    page.draw_rect(pymupdf.Rect(0, 148, LW, 154), color=accent_col, fill=accent_col)

    page.insert_text((36, 44), "HKDSE MATHEMATICS · iPad LANDSCAPE HANDOUT (GOODNOTES EDITION)", fontname=fname, fontsize=9.5, color=(153/255, 246/255, 228/255))
    if edition_label:
        pr = pymupdf.Rect(LW - 36 - 196, 30, LW - 36, 52)
        page.draw_rect(pr, color=accent_col, fill=accent_col)
        page.insert_textbox(pymupdf.Rect(pr.x0 + 4, pr.y0 + 4.5, pr.x1 - 4, pr.y1 - 2), edition_label, fontname=fname, fontsize=8.8, color=WHITE, align=1)
    page.insert_textbox(pymupdf.Rect(36, 56, LW - 36, 108), title, fontname=fname, fontsize=22, color=WHITE, align=0)
    sub_display = f"专属学员：{student_name}   |   {subtitle}" if student_name else subtitle
    page.insert_textbox(pymupdf.Rect(36, 112, LW - 36, 140), sub_display, fontname=fname, fontsize=10.5, color=(226/255, 232/255, 240/255), align=0)

    p1_marks = sum(int(x["marks"]) for x in p1_items)
    stats = [
        ("Paper 1 长问答", f"{len(p1_items)} 题（共 {p1_marks} 分）", NAVY),
        ("Paper 2 杀手 MC", f"{len(mc_items)} 题", TEAL),
        ("排版模式", "iPad 横屏 · 左题右点阵笔记", accent_col),
        ("生成日期", datetime.date.today().strftime("%Y-%m-%d"), SLATE),
    ]
    bw = (LW - 72 - 30) / 4.0
    for i, (lbl, val, col) in enumerate(stats):
        bx = 36 + i * (bw + 10)
        page.draw_rect(pymupdf.Rect(bx, 174, bx + bw, 224), color=BORDER_COL, fill=LIGHT_BG, width=0.6)
        page.draw_rect(pymupdf.Rect(bx, 174, bx + 4, 224), color=col, fill=col)
        page.insert_text((bx + 11, 192), lbl, fontname=fname, fontsize=8.2, color=SLATE)
        page.insert_text((bx + 11, 212), val, fontname=fname, fontsize=11.5, color=col)

    # Two-column TOC
    page.insert_text((36, 250), "本次 iPad 手写讲义目录 (Contents · 每页一题，左侧原题 / 右侧点阵手写区)", fontname=fname, fontsize=11.5, color=NAVY)
    page.draw_line((36, 258), (LW - 36, 258), color=NAVY, width=0.9)
    all_rows = []
    for i, q in enumerate(p1_items, 1):
        all_rows.append((f"#{i:02d}", f"{q['year']} P1 Q{q['q']} ({q['section']}, {q['marks']}分) · {q['topic_cn']}", NAVY))
    for i, m in enumerate(mc_items, 1):
        all_rows.append((f"M{i:02d}", f"{m['year']} P2 Q{m['q']} · {m['topic_cn']} (答对率 {m['correct_rate']})", TEAL))

    col_w = (LW - 72 - 24) / 2.0
    for idx, (tag, txt, col) in enumerate(all_rows[:28]):
        c_i = idx // 14
        r_i = idx % 14
        rx = 36 + c_i * (col_w + 24)
        ry = 278 + r_i * 20
        page.insert_text((rx, ry), tag, fontname=fname, fontsize=8.8, color=col)
        page.insert_text((rx + 30, ry), truncate_label(txt, 38), fontname=fname, fontsize=8.8, color=DARK_TEXT)
        page.draw_line((rx, ry + 5), (rx + col_w, ry + 5), color=(235/255, 240/255, 245/255), width=0.4)


def generate_handout_pdf(item_ids, options=None):
    options = options or {}
    title = (options.get("title") or "HKDSE Mathematics 圣诞冲刺精选讲义").strip()
    subtitle = (options.get("subtitle") or "聚焦 2020–2025 近年高频新考法 · 原版高清裁切汇编").strip()
    student_name = (options.get("student_name") or "").strip()
    export_mode = (options.get("export_mode") or "combined").strip().lower()
    if export_mode not in ("combined", "student", "teacher_inline"):
        export_mode = "combined"

    include_cover = bool(options.get("include_cover", True))
    include_ms = bool(options.get("include_ms", True))
    include_cp_tips = bool(options.get("include_cp_tips", True))
    layout_mode = options.get("layout_mode", "compact")  # "compact", "full_lines", or "ipad_landscape"
    is_ipad = (layout_mode == "ipad_landscape")
    workspace_pt = float(options.get("workspace_pt", 90.0))

    if export_mode == "student":
        include_ms = False
        include_cp_tips = False
        edition_label = "学生打印版 · STUDENT"
        file_suffix = "_学生版"
        header_title = f"{title}（学生版）"
    elif export_mode == "teacher_inline":
        include_ms = True
        include_cp_tips = True
        if not is_ipad:
            layout_mode = "compact"
        workspace_pt = 12.0
        edition_label = "教师讲课版 · TEACHER"
        file_suffix = "_教师讲课版"
        header_title = f"{title}（教师同页带解版）"
    else:
        edition_label = "合订讲义版 · COMBINED"
        file_suffix = ""
        header_title = title

    if is_ipad:
        file_suffix += "_iPad横屏"
        header_title += " · iPad横屏"

    custom_notes = options.get("custom_notes") or {}
    meta = load_metadata_from_html()
    # Merge optional custom / 2026 / Mock metadata passed from frontend
    custom_meta = options.get("custom_meta") or {}
    p1_meta = dict(meta["p1"])
    mc_meta = dict(meta["mc"])
    for k, v in (custom_meta.get("p1") or {}).items():
        p1_meta[k] = v
    for k, v in (custom_meta.get("mc") or {}).items():
        mc_meta[k] = v
    idx_data = load_index()

    # Preserve requested order, separated into P1 and MC
    p1_items = [p1_meta[i] for i in item_ids if i in p1_meta]
    mc_items = [mc_meta[i] for i in item_ids if i in mc_meta]
    if not p1_items and not mc_items:
        raise ValueError("未勾选任何有效题目")

    out_doc = pymupdf.open()
    open_docs = {}

    def get_src(yr, kind):
        key = (str(yr), kind)
        if key not in open_docs:
            folder = os.path.join(BASE_DIR, str(yr))
            cands = [
                os.path.join(folder, f"{yr} {kind}.pdf"),
                os.path.join(folder, f"{kind}.pdf"),
            ]
            p = next((c for c in cands if os.path.exists(c)), None)
            if not p and os.path.isdir(folder):
                for fn in sorted(os.listdir(folder)):
                    if fn.lower().endswith(".pdf") and kind.lower() in fn.lower():
                        p = os.path.join(folder, fn)
                        break
            if not p or not os.path.exists(p):
                raise FileNotFoundError(
                    f"未找到原版真题 PDF：{yr}/{yr} {kind}.pdf（或 {yr}/{kind}.pdf）。"
                    f"请将您合法获取的 HKDSE 真题放入项目根目录的 {yr}/ 文件夹，详见 README.md。"
                )
            open_docs[key] = pymupdf.open(p)
        return open_docs[key]

    def place_p1_ms_and_cp(cur_page, cur_y, i, q, keep_first_on_page=False):
        yr = str(q["year"])
        q_str = str(q["q"])
        ms_entry = idx_data.get(yr, {}).get("MS", {}).get(q_str)
        if ms_entry and ms_entry.get("segments"):
            src_ms = get_src(yr, "MS")
            for seg_i, seg in enumerate(ms_entry["segments"]):
                clip_frac = {
                    "x0": ms_entry.get("x0", 0.03),
                    "x1": ms_entry.get("x1", 0.96),
                    "y0": seg["y0"],
                    "y1": seg["y1"],
                }
                b = None
                if seg_i == 0:
                    b = (
                        f"MS #{i:02d}  |  {yr} Paper 1 · Q{q['q']} 官方评分参考 ({q['marks']}分)",
                        f"CP评级：{truncate_label(q['cp_rating'], 22)}",
                        TEAL if export_mode == "teacher_inline" else NAVY,
                    )
                cur_page, cur_y = place_clip_on_doc(
                    out_doc, cur_page, cur_y, src_ms, seg["page"], clip_frac,
                    max_scale=1.0, banner=b, workspace_pt=0.0,
                    keep_on_current_if_fits=(keep_first_on_page and seg_i == 0),
                )
        if include_cp_tips and q.get("cp_mistakes") and q["cp_mistakes"] != "无明显失误":
            tip_txt = f"【HKEAA CP 避坑提示 · {yr} Q{q['q']}】{q['cp_mistakes']}"
            ny = draw_cp_tip_box(cur_page, cur_y, tip_txt)
            if ny is None:
                cur_page = out_doc.new_page(width=A4_W, height=A4_H)
                cur_y = MARGIN_TOP
                cur_y = draw_cp_tip_box(cur_page, cur_y, tip_txt) or cur_y
            else:
                cur_y = ny
        return cur_page, cur_y

    try:
        # =====================================================================
        # SPECIAL MODE: iPad LANDSCAPE (842 x 595, Left Question + Right Notes/MS)
        # =====================================================================
        if is_ipad:
            LW, LH = A4_H, A4_W
            if include_cover:
                draw_ipad_cover_page(out_doc, title, subtitle, p1_items, mc_items, edition_label=edition_label, student_name=student_name)

            left_x0, left_x1 = 28.0, 398.0
            right_x0, right_x1 = 414.0, LW - 28.0
            top_y, bot_y = 40.0, LH - 38.0

            for i, q in enumerate(p1_items, 1):
                yr, q_str = str(q["year"]), str(q["q"])
                q_box = idx_data.get(yr, {}).get("P1", {}).get(q_str)
                if not q_box:
                    continue
                src = get_src(yr, "P1")
                pg = out_doc.new_page(width=LW, height=LH)
                draw_box_banner(
                    pg, pymupdf.Rect(left_x0, top_y, left_x1, top_y + 22),
                    f"#{i:02d} | {yr} P1 Q{q['q']} ({q['section']}, {q['marks']}分)",
                    truncate_label(q["topic_cn"], 14),
                    CRIMSON if q["section"] == "B" else NAVY,
                )
                has_tip = (export_mode == "teacher_inline" and include_cp_tips and q.get("cp_mistakes") and q["cp_mistakes"] != "无明显失误")
                q_max_y = (bot_y - 72.0) if has_tip else bot_y
                clip_frac = {"x0": q_box["x0"], "x1": q_box["x1"], "y0": q_box["y0"], "y1": q_box["y1_stem"]}
                place_crop_in_box(pg, src, q_box["page"], clip_frac, pymupdf.Rect(left_x0, top_y + 28, left_x1, q_max_y))
                if has_tip:
                    draw_box_cp_tip(pg, pymupdf.Rect(left_x0, bot_y - 64.0, left_x1, bot_y), f"【HKEAA CP 避坑 · {yr} Q{q['q']}】{q['cp_mistakes']}")

                pg.draw_line((406.0, top_y), (406.0, bot_y), color=BORDER_COL, width=0.6)

                if export_mode == "teacher_inline":
                    ms_entry = idx_data.get(yr, {}).get("MS", {}).get(q_str)
                    if ms_entry and ms_entry.get("segments"):
                        src_ms = get_src(yr, "MS")
                        segs = ms_entry["segments"]
                        draw_box_banner(
                            pg, pymupdf.Rect(right_x0, top_y, right_x1, top_y + 22),
                            f"MS #{i:02d} | {yr} Q{q['q']} 官方评分参考 ({q['marks']}分)",
                            truncate_label(q["cp_rating"], 16), TEAL,
                        )
                        s0 = segs[0]
                        place_crop_in_box(
                            pg, src_ms, s0["page"],
                            {"x0": ms_entry.get("x0", 0.03), "x1": ms_entry.get("x1", 0.96), "y0": s0["y0"], "y1": s0["y1"]},
                            pymupdf.Rect(right_x0, top_y + 28, right_x1, bot_y),
                        )
                        for extra_i, seg in enumerate(segs[1:], 2):
                            epg = out_doc.new_page(width=LW, height=LH)
                            draw_box_banner(
                                epg, pymupdf.Rect(left_x0, top_y, left_x1, top_y + 22),
                                f"MS #{i:02d}（续 {extra_i}）| {yr} P1 Q{q['q']} 官方评分参考",
                                "", TEAL,
                            )
                            place_crop_in_box(
                                epg, src_ms, seg["page"],
                                {"x0": ms_entry.get("x0", 0.03), "x1": ms_entry.get("x1", 0.96), "y0": seg["y0"], "y1": seg["y1"]},
                                pymupdf.Rect(left_x0, top_y + 28, left_x1, bot_y),
                            )
                            draw_dot_grid_notes_area(epg, pymupdf.Rect(right_x0, top_y, right_x1, bot_y), "教师补充板书与拓展笔记 · Teaching Notes")
                    else:
                        draw_dot_grid_notes_area(pg, pymupdf.Rect(right_x0, top_y, right_x1, bot_y), "教师板书与解题步骤区 · Teaching Board")
                else:
                    draw_dot_grid_notes_area(pg, pymupdf.Rect(right_x0, top_y, right_x1, bot_y))

            for i, m in enumerate(mc_items, 1):
                yr, q_str = str(m["year"]), str(m["q"])
                m_box = idx_data.get(yr, {}).get("P2", {}).get(q_str)
                if not m_box:
                    continue
                src = get_src(yr, "P2")
                pg = out_doc.new_page(width=LW, height=LH)
                ans_str = m.get("ans", "")
                sec_str = m.get("section", "B" if int(m["q"]) > 30 else "A")
                sub_r = (
                    (f"Ans: {ans_str} | {m['correct_rate']}" if ans_str else f"答对率 {m['correct_rate']}")
                    if export_mode != "student"
                    else f"Section {sec_str} · {truncate_label(m['topic_cn'], 10)}"
                )
                draw_box_banner(
                    pg, pymupdf.Rect(left_x0, top_y, left_x1, top_y + 22),
                    f"MC #{i:02d} | {yr} P2 Q{m['q']} ({truncate_label(m['topic_cn'], 10)})",
                    sub_r, TEAL,
                )
                has_tip = (export_mode == "teacher_inline")
                q_max_y = (bot_y - 88.0) if has_tip else bot_y
                place_crop_in_box(pg, src, m_box["page"], m_box, pymupdf.Rect(left_x0, top_y + 28, left_x1, q_max_y))
                if has_tip:
                    user_note = (custom_notes.get(m["id"]) or {}).get("note", "").strip()
                    trap_part = f" | 陷阱项 {m['top_distractor']}" if m.get("top_distractor") else ""
                    tip = f"【教师速查 · {yr} P2 Q{m['q']} · 官方答案 {ans_str}】答对率 {m['correct_rate']}{trap_part}：{user_note or m['concept_and_trap']}"
                    draw_box_cp_tip(pg, pymupdf.Rect(left_x0, bot_y - 80.0, left_x1, bot_y), tip)
                pg.draw_line((406.0, top_y), (406.0, bot_y), color=BORDER_COL, width=0.6)
                sol_imgs = find_custom_solution_images(m["id"]) if export_mode == "teacher_inline" else []
                if sol_imgs:
                    draw_box_banner(
                        pg, pymupdf.Rect(right_x0, top_y, right_x1, top_y + 22),
                        f"过程详解 | {yr} P2 Q{m['q']}（本地自定义题解图）",
                        f"官方答案：{ans_str}", TEAL,
                    )
                    place_image_file_in_box(pg, os.path.join(CUSTOM_SOL_DIR, sol_imgs[0]), pymupdf.Rect(right_x0, top_y + 28, right_x1, bot_y))
                else:
                    notes_hdr = "教师秒杀技巧与板书区 · Fast-Track Notes" if export_mode == "teacher_inline" else "MC 草稿验算与排雷笔记区 · Scratchpad"
                    draw_dot_grid_notes_area(pg, pymupdf.Rect(right_x0, top_y, right_x1, bot_y), notes_hdr)

            # Combined mode optional MS appendix on landscape pages (2-up or portrait)
            if include_ms and export_mode == "combined":
                for i, q in enumerate(p1_items, 1):
                    yr, q_str = str(q["year"]), str(q["q"])
                    ms_entry = idx_data.get(yr, {}).get("MS", {}).get(q_str)
                    if not ms_entry or not ms_entry.get("segments"):
                        continue
                    src_ms = get_src(yr, "MS")
                    for seg_i, seg in enumerate(ms_entry["segments"]):
                        pg = out_doc.new_page(width=LW, height=LH)
                        draw_box_banner(
                            pg, pymupdf.Rect(left_x0, top_y, left_x1, top_y + 22),
                            f"APPENDIX MS #{i:02d} | {yr} P1 Q{q['q']} ({q['marks']}分)",
                            truncate_label(q["cp_rating"], 15), NAVY,
                        )
                        place_crop_in_box(
                            pg, src_ms, seg["page"],
                            {"x0": ms_entry.get("x0", 0.03), "x1": ms_entry.get("x1", 0.96), "y0": seg["y0"], "y1": seg["y1"]},
                            pymupdf.Rect(left_x0, top_y + 28, left_x1, bot_y),
                        )
                        if seg_i == 0 and include_cp_tips and q.get("cp_mistakes") and q["cp_mistakes"] != "无明显失误":
                            draw_box_cp_tip(pg, pymupdf.Rect(right_x0, top_y, right_x1, top_y + 84), f"【HKEAA CP 避坑 · {yr} Q{q['q']}】{q['cp_mistakes']}")
                            draw_dot_grid_notes_area(pg, pymupdf.Rect(right_x0, top_y + 94, right_x1, bot_y), "订正反思区 · Error Reflection")
                        else:
                            draw_dot_grid_notes_area(pg, pymupdf.Rect(right_x0, top_y, right_x1, bot_y), "订正反思区 · Error Reflection")

            add_running_chrome(out_doc, header_title, skip_first=include_cover)
            try:
                out_doc.subset_fonts()
            except Exception:
                pass
            os.makedirs(OUTPUT_DIR, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            fname_out = f"{safe_filename(title)}{file_suffix}_{stamp}.pdf"
            out_path = os.path.join(OUTPUT_DIR, fname_out)
            out_doc.save(out_path, deflate=True, garbage=4)
            with open(out_path, "rb") as f:
                pdf_bytes = f.read()
            return out_path, fname_out, pdf_bytes, len(out_doc)

        if include_cover:
            draw_cover_page(out_doc, title, subtitle, p1_items, mc_items, edition_label=edition_label, student_name=student_name)

        cur_page = None
        cur_y = MARGIN_TOP

        # 1. Paper 1 Questions
        for i, q in enumerate(p1_items, 1):
            yr = str(q["year"])
            q_str = str(q["q"])
            q_box = idx_data.get(yr, {}).get("P1", {}).get(q_str)
            if not q_box:
                continue
            src = get_src(yr, "P1")
            y1_key = "y1_full" if layout_mode == "full_lines" else "y1_stem"
            clip_frac = {
                "x0": q_box["x0"],
                "x1": q_box["x1"],
                "y0": q_box["y0"],
                "y1": q_box[y1_key],
            }
            if layout_mode == "full_lines" or export_mode == "teacher_inline":
                cur_page = None  # Clean page break per question+MS unit in teacher inline / full lines mode
            banner = (
                f"#{i:02d}  |  {yr} HKDSE Paper 1 · Q{q['q']} ({q['section']}, {q['marks']} marks)",
                truncate_label(f"{q['topic_cn']} · {q['subtopics']}", 28),
                CRIMSON if q["section"] == "B" else NAVY,
            )
            ws_pt = 0.0 if layout_mode == "full_lines" else workspace_pt
            cur_page, cur_y = place_clip_on_doc(
                out_doc, cur_page, cur_y, src, q_box["page"], clip_frac,
                max_scale=1.08, banner=banner, workspace_pt=ws_pt,
            )
            if export_mode == "teacher_inline":
                cur_page, cur_y = place_p1_ms_and_cp(cur_page, cur_y, i, q, keep_first_on_page=True)

        # 2. Paper 2 MCs (Full 630 supported!)
        if mc_items:
            cur_page = None
            for i, m in enumerate(mc_items, 1):
                yr = str(m["year"])
                q_str = str(m["q"])
                m_box = idx_data.get(yr, {}).get("P2", {}).get(q_str)
                if not m_box:
                    continue
                src = get_src(yr, "P2")
                ans_str = m.get("ans", "")
                sec_str = m.get("section", "B" if int(m["q"]) > 30 else "A")
                sub_right = (
                    (f"Ans: {ans_str} · {m['correct_rate']}" if ans_str else f"全港答对率：{m['correct_rate']}")
                    if export_mode != "student"
                    else f"Section {sec_str} · {m['topic_cn']}"
                )
                banner = (
                    f"MC #{i:02d}  |  {yr} HKDSE Paper 2 · Q{m['q']}  ({m['topic_cn']})",
                    sub_right,
                    TEAL,
                )
                cur_page, cur_y = place_clip_on_doc(
                    out_doc, cur_page, cur_y, src, m_box["page"], m_box,
                    max_scale=1.02, banner=banner, workspace_pt=(6.0 if export_mode == "teacher_inline" else 14.0),
                )
                if export_mode == "teacher_inline":
                    user_note = (custom_notes.get(m["id"]) or {}).get("note", "").strip()
                    trap_part = f" | 最毒陷阱项 {m['top_distractor']}" if m.get("top_distractor") else ""
                    tip = f"【教师速查 · {yr} P2 Q{m['q']} · 官方答案 {ans_str}】全港答对率 {m['correct_rate']}{trap_part}：{user_note or m['concept_and_trap']}"
                    ny = draw_cp_tip_box(cur_page, cur_y, tip)
                    if ny is None:
                        cur_page = out_doc.new_page(width=A4_W, height=A4_H)
                        cur_y = MARGIN_TOP
                        cur_y = draw_cp_tip_box(cur_page, cur_y, tip) or cur_y
                    else:
                        cur_y = ny
                    for s_i, fn in enumerate(find_custom_solution_images(m["id"])):
                        cur_page, cur_y = place_image_file_on_doc(
                            out_doc, cur_page, cur_y, os.path.join(CUSTOM_SOL_DIR, fn),
                            banner=(f"自定义过程详解 · {yr} P2 Q{m['q']}", fn, TEAL) if s_i == 0 else None,
                        )

        # 3. Optional Marking Scheme & CP Tips Appendix (for combined mode)
        if include_ms and export_mode == "combined":
            div_page = out_doc.new_page(width=A4_W, height=A4_H)
            fname = ensure_page_font(div_page)
            div_page.draw_rect(pymupdf.Rect(MARGIN_X, 56, A4_W - MARGIN_X, 118), color=TEAL, fill=TEAL)
            div_page.insert_text((MARGIN_X + 16, 84), "APPENDIX · 官方评分标准 (Marking Scheme) 与 CP 避坑提示", fontname=fname, fontsize=13.5, color=WHITE)
            div_page.insert_text((MARGIN_X + 16, 104), "仅供教师备课与学生核对步骤使用 · 附 HKEAA 考生表现报告核心易错点", fontname=fname, fontsize=9, color=(204/255, 251/255, 241/255))
            cur_page = div_page
            cur_y = 136.0

            first_ms_placed = False
            for i, q in enumerate(p1_items, 1):
                cur_page, cur_y = place_p1_ms_and_cp(cur_page, cur_y, i, q, keep_first_on_page=(not first_ms_placed))
                first_ms_placed = True

            if mc_items:
                if cur_y > A4_H - 120:
                    cur_page = out_doc.new_page(width=A4_W, height=A4_H)
                    cur_y = MARGIN_TOP
                cur_y = draw_question_banner(cur_page, cur_y, "Paper 2 杀手 MC · 官方 CP 陷阱与错因速查", f"共 {len(mc_items)} 题", TEAL)
                for i, m in enumerate(mc_items, 1):
                    tip = f"MC #{i:02d} ({m['year']} P2 Q{m['q']} · {m['topic_cn']} | 答对率 {m['correct_rate']} | 陷阱项 {m['top_distractor']})：{m['concept_and_trap']}"
                    ny = draw_cp_tip_box(cur_page, cur_y, tip)
                    if ny is None:
                        cur_page = out_doc.new_page(width=A4_W, height=A4_H)
                        cur_y = MARGIN_TOP
                        cur_y = draw_cp_tip_box(cur_page, cur_y, tip) or cur_y
                    else:
                        cur_y = ny

        add_running_chrome(out_doc, header_title, skip_first=include_cover)
        try:
            out_doc.subset_fonts()
        except Exception:
            pass

        os.makedirs(OUTPUT_DIR, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        fname_out = f"{safe_filename(title)}{file_suffix}_{stamp}.pdf"
        out_path = os.path.join(OUTPUT_DIR, fname_out)
        out_doc.save(out_path, deflate=True, garbage=4)
        with open(out_path, "rb") as f:
            pdf_bytes = f.read()
        return out_path, fname_out, pdf_bytes, len(out_doc)
    finally:
        out_doc.close()
        for d in open_docs.values():
            d.close()


def _find_pdf_in_folder(folder_path, kind):
    base_name = os.path.basename(folder_path)
    for cand in (f"{base_name} {kind}.pdf", f"{kind}.pdf"):
        p = os.path.join(folder_path, cand)
        if os.path.exists(p):
            return p
    for fn in sorted(os.listdir(folder_path)):
        low = fn.lower()
        if low.endswith(".pdf") and kind.lower() in low:
            return os.path.join(folder_path, fn)
    return None


def _auto_index_pdf_questions(pdf_path, kind="P1"):
    """Auto-index questions in a newly dropped 2026 / Mock PDF (supports text layer + scan fallback)."""
    doc = pymupdf.open(pdf_path)
    results = {}
    max_q = 25 if kind in ("P1", "MS") else 45
    try:
        for pi in range(len(doc)):
            pg = doc[pi]
            sw, sh = pg.rect.width, pg.rect.height
            words = pg.get_text("words")
            hits = []
            for w in words:
                x0, y0, x1, y1, txt = w[0], w[1], w[2], w[3], w[4]
                if x0 < sw * 0.24 and y0 > sh * 0.05 and y0 < sh * 0.90:
                    m = re.match(r"^(\d{1,2})\.$", txt.strip())
                    if m:
                        qn = int(m.group(1))
                        if 1 <= qn <= max_q:
                            hits.append((y0 / sh, qn))
            hits.sort()
            dedup = []
            for yf, qn in hits:
                if not dedup or (qn != dedup[-1][1] and abs(yf - dedup[-1][0]) > 0.03):
                    dedup.append((yf, qn))
            for idx_h, (yf, qn) in enumerate(dedup):
                y_end = dedup[idx_h + 1][0] - 0.012 if idx_h + 1 < len(dedup) else 0.91
                if kind == "MS":
                    results.setdefault(str(qn), {"x0": 0.03, "x1": 0.97, "segments": []})
                    results[str(qn)]["segments"].append({
                        "page": pi, "y0": round(max(0.04, yf - 0.01), 4), "y1": round(min(0.95, y_end), 4)
                    })
                elif kind == "P1":
                    if str(qn) not in results:
                        stem_y1 = y_end
                        q_words = [w for w in words if (w[1] / sh) >= yf - 0.005 and (w[3] / sh) <= y_end and w[0] > sw * 0.08 and w[2] < sw * 0.92]
                        if q_words:
                            max_wy = max(w[3] / sh for w in q_words)
                            stem_y1 = min(y_end, max_wy + 0.025)
                        results[str(qn)] = {
                            "page": pi,
                            "y0": round(max(0.05, yf - 0.01), 4),
                            "y1_stem": round(min(0.92, max(yf + 0.08, stem_y1)), 4),
                            "y1_full": round(min(0.92, y_end), 4),
                            "x0": 0.08,
                            "x1": 0.92,
                        }
                else:
                    if str(qn) not in results:
                        results[str(qn)] = {
                            "page": pi,
                            "y0": round(max(0.05, yf - 0.01), 4),
                            "y1": round(min(0.93, y_end), 4),
                            "x0": 0.05,
                            "x1": 0.95,
                        }

        # Fallback for pure image-scan Mock PDFs: index each content page cleanly
        if not results and len(doc) > 0:
            start_p = 1 if len(doc) > 2 else 0
            for idx_p, pi in enumerate(range(start_p, len(doc)), 1):
                if kind == "MS":
                    results[str(idx_p)] = {"x0": 0.03, "x1": 0.97, "segments": [{"page": pi, "y0": 0.04, "y1": 0.94}]}
                elif kind == "P1":
                    results[str(idx_p)] = {"page": pi, "y0": 0.06, "y1_stem": 0.90, "y1_full": 0.92, "x0": 0.08, "x1": 0.92}
                else:
                    results[str(idx_p)] = {"page": pi, "y0": 0.06, "y1": 0.92, "x0": 0.05, "x1": 0.95}
    finally:
        doc.close()
    return results


def index_custom_paper_folder(folder_name):
    """Scan a new year (e.g. 2026) or Mock folder inside BASE_DIR, update crop index JSON, and return summary."""
    global _INDEX_CACHE
    safe_name = os.path.basename(folder_name.strip())
    if not safe_name or not re.match(r"^[A-Za-z0-9_\-\u4e00-\u9fff]+$", safe_name):
        raise ValueError("文件夹名称无效（仅支持字母、数字、下划线、短横线或中文）")
    folder_path = os.path.join(BASE_DIR, safe_name)
    if not os.path.isdir(folder_path):
        raise FileNotFoundError(f"未在根目录找到文件夹：{safe_name}/（请先将新卷 PDF 放入 {BASE_DIR}\\{safe_name}）")

    p1_pdf = _find_pdf_in_folder(folder_path, "P1")
    p2_pdf = _find_pdf_in_folder(folder_path, "P2")
    ms_pdf = _find_pdf_in_folder(folder_path, "MS")
    if not (p1_pdf or p2_pdf or ms_pdf):
        pdfs = [f for f in sorted(os.listdir(folder_path)) if f.lower().endswith(".pdf")]
        if pdfs:
            p1_pdf = os.path.join(folder_path, pdfs[0])
        else:
            raise FileNotFoundError(f"{safe_name}/ 文件夹中未找到任何 PDF 文件")

    entry = {"P1": {}, "P2": {}, "MS": {}}
    if p1_pdf:
        entry["P1"] = _auto_index_pdf_questions(p1_pdf, "P1")
    if p2_pdf:
        entry["P2"] = _auto_index_pdf_questions(p2_pdf, "P2")
    if ms_pdf:
        entry["MS"] = _auto_index_pdf_questions(ms_pdf, "MS")

    idx = load_index()
    idx[safe_name] = entry
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=2)
    _INDEX_CACHE = idx

    return {
        "ok": True,
        "folder": safe_name,
        "p1_count": len(entry["P1"]),
        "p2_count": len(entry["P2"]),
        "ms_count": len(entry["MS"]),
        "p1_questions": sorted([int(k) for k in entry["P1"].keys() if k.isdigit()]),
        "p2_questions": sorted([int(k) for k in entry["P2"].keys() if k.isdigit()]),
    }


class HandoutHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[HKDSE-PDF] {self.address_string()} - {fmt % args}", flush=True)

    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            with open(HTML_FILE, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if parsed.path == "/api/health":
            idx = load_index()
            p1_cnt = sum(len(v["P1"]) for v in idx.values())
            p2_cnt = sum(len(v["P2"]) for v in idx.values())
            ms_cnt = sum(len(v["MS"]) for v in idx.values())
            self._send_json({
                "ok": True,
                "years": len(idx),
                "p1_indexed": p1_cnt,
                "p2_indexed": p2_cnt,
                "ms_indexed": ms_cnt,
                "output_dir": OUTPUT_DIR,
            })
            return

        if parsed.path == "/api/list-folders":
            idx = load_index()
            folders = []
            for name in sorted(os.listdir(BASE_DIR)):
                fp = os.path.join(BASE_DIR, name)
                if not os.path.isdir(fp) or name.startswith(".") or name in ("__pycache__", "生成讲义"):
                    continue
                pdfs = [f for f in os.listdir(fp) if f.lower().endswith(".pdf")]
                if pdfs:
                    folders.append({
                        "name": name,
                        "pdf_count": len(pdfs),
                        "indexed": name in idx,
                        "p1": len(idx.get(name, {}).get("P1", {})),
                        "p2": len(idx.get(name, {}).get("P2", {})),
                        "ms": len(idx.get(name, {}).get("MS", {})),
                    })
            self._send_json({"ok": True, "folders": folders})
            return

        if parsed.path == "/api/custom-solutions":
            ensure_custom_sol_dir()
            qs = urllib.parse.parse_qs(parsed.query)
            qid = (qs.get("id") or [""])[0].strip()
            imgs = find_custom_solution_images(qid)
            self._send_json({"ok": True, "id": qid, "folder": CUSTOM_SOL_DIR, "images": imgs})
            return

        if parsed.path == "/api/custom-solution-file":
            qs = urllib.parse.parse_qs(parsed.query)
            fn = os.path.basename((qs.get("name") or [""])[0].strip())
            fp = os.path.join(CUSTOM_SOL_DIR, fn)
            if not fn or not os.path.isfile(fp):
                self.send_error(404, "Not Found")
                return
            ext = os.path.splitext(fn)[1].lower()
            ctype = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext, "application/octet-stream")
            with open(fp, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if parsed.path == "/api/crop-image":
            qs = urllib.parse.parse_qs(parsed.query)
            qid = (qs.get("id") or [""])[0].strip()
            m = re.match(r"^(P1|P2)-([A-Za-z0-9_\-\u4e00-\u9fff]+)-Q(\d+)$", qid)
            if not m:
                self._send_json({"ok": False, "error": "Invalid question id"}, 400)
                return
            kind, yr, qnum = m.group(1), m.group(2), m.group(3)
            idx = load_index()
            box = idx.get(yr, {}).get(kind, {}).get(qnum)
            if not box:
                self._send_json({"ok": False, "error": "Not indexed"}, 404)
                return
            pdf_path = _find_pdf_in_folder(os.path.join(BASE_DIR, yr), kind) if os.path.isdir(os.path.join(BASE_DIR, yr)) else None
            if not pdf_path or not os.path.exists(pdf_path):
                self._send_json({"ok": False, "error": "Source PDF missing"}, 404)
                return
            doc = pymupdf.open(pdf_path)
            try:
                pg = doc[box["page"]]
                sw, sh = pg.rect.width, pg.rect.height
                y1_key = "y1_stem" if kind == "P1" else "y1"
                clip = pymupdf.Rect(sw * box["x0"], sh * box["y0"], sw * box["x1"], sh * box[y1_key])
                pix = pg.get_pixmap(dpi=200, clip=clip, alpha=False, colorspace=pymupdf.csGRAY)
                png_bytes = pix.tobytes("png")
            finally:
                doc.close()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "max-age=3600")
            self.send_header("Content-Length", str(len(png_bytes)))
            self.end_headers()
            self.wfile.write(png_bytes)
            return

        if parsed.path == "/api/ms-image":
            qs = urllib.parse.parse_qs(parsed.query)
            qid = (qs.get("id") or [""])[0].strip()
            m = re.match(r"^P1-([A-Za-z0-9_\-\u4e00-\u9fff]+)-Q(\d+)$", qid)
            if not m:
                self._send_json({"ok": False, "error": "Invalid P1 question id"}, 400)
                return
            yr, qnum = m.group(1), m.group(2)
            idx = load_index()
            ms_entry = idx.get(yr, {}).get("MS", {}).get(qnum)
            if not ms_entry or not ms_entry.get("segments"):
                self._send_json({"ok": False, "error": "MS not indexed for this question"}, 404)
                return
            pdf_path = _find_pdf_in_folder(os.path.join(BASE_DIR, yr), "MS") if os.path.isdir(os.path.join(BASE_DIR, yr)) else None
            if not pdf_path or not os.path.exists(pdf_path):
                self._send_json({"ok": False, "error": "Source MS PDF missing"}, 404)
                return
            doc = pymupdf.open(pdf_path)
            try:
                segs = ms_entry["segments"]
                x0_f = ms_entry.get("x0", 0.03)
                x1_f = ms_entry.get("x1", 0.96)
                if len(segs) == 1:
                    seg = segs[0]
                    pg = doc[seg["page"]]
                    sw, sh = pg.rect.width, pg.rect.height
                    clip = pymupdf.Rect(sw * x0_f, sh * seg["y0"], sw * x1_f, sh * seg["y1"])
                    pix = pg.get_pixmap(dpi=190, clip=clip, alpha=False, colorspace=pymupdf.csGRAY)
                    png_bytes = pix.tobytes("png")
                else:
                    rendered = []
                    max_w = 0.0
                    tot_h = 0.0
                    gap = 10.0
                    for seg in segs:
                        pg = doc[seg["page"]]
                        sw, sh = pg.rect.width, pg.rect.height
                        clip = pymupdf.Rect(sw * x0_f, sh * seg["y0"], sw * x1_f, sh * seg["y1"])
                        pix = pg.get_pixmap(dpi=190, clip=clip, alpha=False, colorspace=pymupdf.csGRAY)
                        img_b = pix.tobytes("jpg", jpg_quality=92)
                        cw, ch = max(1.0, clip.width), max(1.0, clip.height)
                        rendered.append((img_b, cw, ch))
                        max_w = max(max_w, cw)
                        tot_h += ch
                    tot_h += gap * (len(rendered) - 1)
                    tmp_doc = pymupdf.open()
                    try:
                        tpg = tmp_doc.new_page(width=max_w, height=tot_h)
                        cy = 0.0
                        for idx_r, (img_b, cw, ch) in enumerate(rendered):
                            tpg.insert_image(pymupdf.Rect(0, cy, cw, cy + ch), stream=img_b)
                            cy += ch
                            if idx_r < len(rendered) - 1:
                                tpg.draw_line((0, cy + gap / 2), (max_w, cy + gap / 2), color=BORDER_COL, width=0.8, dashes="[4 4]")
                                cy += gap
                        out_pix = tpg.get_pixmap(dpi=175, alpha=False, colorspace=pymupdf.csGRAY)
                        png_bytes = out_pix.tobytes("png")
                    finally:
                        tmp_doc.close()
            finally:
                doc.close()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "max-age=3600")
            self.send_header("Content-Length", str(len(png_bytes)))
            self.end_headers()
            self.wfile.write(png_bytes)
            return

        self.send_error(404, "Not Found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json({"ok": False, "error": "无效的 JSON 请求"}, 400)
            return

        if parsed.path == "/api/export-pdf":
            try:
                ids = body.get("ids", [])
                out_path, fname_out, pdf_bytes, page_cnt = generate_handout_pdf(ids, body)
                print(f"[SUCCESS] Generated {out_path} ({page_cnt} pages, {len(pdf_bytes)//1024} KB)", flush=True)
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Expose-Headers", "X-Saved-Filename, X-Page-Count")
                self.send_header("X-Saved-Filename", urllib.parse.quote(fname_out))
                self.send_header("X-Page-Count", str(page_cnt))
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(fname_out)}")
                self.send_header("Content-Length", str(len(pdf_bytes)))
                self.end_headers()
                self.wfile.write(pdf_bytes)
            except Exception as e:
                import traceback
                traceback.print_exc()
                self._send_json({"ok": False, "error": str(e)}, 500)
            return

        if parsed.path == "/api/open-folder":
            os.makedirs(OUTPUT_DIR, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(OUTPUT_DIR)
            self._send_json({"ok": True, "path": OUTPUT_DIR})
            return

        if parsed.path == "/api/open-custom-sol-folder":
            ensure_custom_sol_dir()
            if sys.platform == "win32":
                os.startfile(CUSTOM_SOL_DIR)
            self._send_json({"ok": True, "path": CUSTOM_SOL_DIR})
            return

        if parsed.path == "/api/import-paper":
            try:
                folder_name = body.get("folder", "")
                res = index_custom_paper_folder(folder_name)
                print(f"[IMPORT] Indexed folder {folder_name}: P1={res['p1_count']} P2={res['p2_count']} MS={res['ms_count']}", flush=True)
                self._send_json(res, 200)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 400)
            return

        self.send_error(404, "Not Found")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--test", action="store_true", help="Run smoke test generating sample handout")
    parser.add_argument("--import-folder", type=str, default="", help="Auto-index a new year or Mock folder (e.g. 2026 or Mock2026)")
    args = parser.parse_args()

    if args.import_folder:
        res = index_custom_paper_folder(args.import_folder)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    if args.test:
        sample = [
            "P1-2025-Q18", "P1-2025-Q19", "P1-2024-Q17", "P1-2024-Q18",
            "P2-2025-Q34", "P2-2025-Q36", "P2-2024-Q41", "P2-2023-Q39",
        ]
        out_path, fname, pdf_bytes, pages = generate_handout_pdf(sample, {
            "title": "HKDSE 数学圣诞冲刺精选讲义（实测样例）",
            "subtitle": "圆与四心 · 二次函数变换 · 3D三角 · 杀手MC",
            "include_cover": True,
            "include_ms": True,
            "include_cp_tips": True,
            "layout_mode": "compact",
            "workspace_pt": 95,
        })
        print(f"TEST PASSED -> {out_path} ({pages} pages, {len(pdf_bytes)//1024} KB)")
        return

    ensure_custom_sol_dir()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), HandoutHandler)
    except OSError:
        url = f"http://127.0.0.1:{args.port}/"
        print("=" * 62)
        print(f"  检测到本地 PDF 引擎已在 {url} 运行中，直接为您打开看板！")
        print("=" * 62, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        return

    url = f"http://127.0.0.1:{args.port}/"
    print("=" * 62)
    print(f"  HKDSE 数学交互备课看板 & 原版 PDF 自动裁切拼接引擎已启动！")
    print(f"  访问地址：{url}")
    print(f"  讲义输出目录：{OUTPUT_DIR}")
    print("  （使用完毕直接关闭本黑色窗口即可）")
    print("=" * 62, flush=True)
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
