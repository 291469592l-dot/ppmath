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
        fname = ensure_page_font(page)
        # Top subtle rule & header
        page.draw_line((MARGIN_X, 32), (A4_W - MARGIN_X, 32), color=BORDER_COL, width=0.6)
        page.insert_text((MARGIN_X, 25), title, fontname=fname, fontsize=8.5, color=SLATE)
        page.insert_textbox(
            pymupdf.Rect(A4_W - MARGIN_X - 180, 16, A4_W - MARGIN_X, 30),
            "HKDSE Mathematics (Compulsory Part)",
            fontname=fname, fontsize=8, color=SLATE, align=2,
        )
        # Bottom footer
        page.draw_line((MARGIN_X, A4_H - 30), (A4_W - MARGIN_X, A4_H - 30), color=BORDER_COL, width=0.6)
        page.insert_textbox(
            pymupdf.Rect(MARGIN_X, A4_H - 25, A4_W - MARGIN_X, A4_H - 10),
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
    layout_mode = options.get("layout_mode", "compact")  # "compact" or "full_lines"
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
        layout_mode = "compact"
        workspace_pt = 12.0
        edition_label = "教师讲课版 · TEACHER"
        file_suffix = "_教师讲课版"
        header_title = f"{title}（教师同页带解版）"
    else:
        edition_label = "合订讲义版 · COMBINED"
        file_suffix = ""
        header_title = title

    meta = load_metadata_from_html()
    idx_data = load_index()

    # Preserve requested order, separated into P1 and MC
    p1_items = [meta["p1"][i] for i in item_ids if i in meta["p1"]]
    mc_items = [meta["mc"][i] for i in item_ids if i in meta["mc"]]
    if not p1_items and not mc_items:
        raise ValueError("未勾选任何有效题目")

    out_doc = pymupdf.open()
    open_docs = {}

    def get_src(yr, kind):
        key = (str(yr), kind)
        if key not in open_docs:
            p1 = os.path.join(BASE_DIR, str(yr), f"{yr} {kind}.pdf")
            p2 = os.path.join(BASE_DIR, str(yr), f"{kind}.pdf")
            p = p1 if os.path.exists(p1) else p2
            if not os.path.exists(p):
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

        # 2. Paper 2 Killer MCs
        if mc_items:
            cur_page = None
            for i, m in enumerate(mc_items, 1):
                yr = str(m["year"])
                q_str = str(m["q"])
                m_box = idx_data.get(yr, {}).get("P2", {}).get(q_str)
                if not m_box:
                    continue
                src = get_src(yr, "P2")
                sub_right = (
                    f"全港答对率：{m['correct_rate']}（高危陷阱题）"
                    if export_mode != "student"
                    else f"专题：{m['topic_cn']}"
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
                    tip = f"【教师速查 · {yr} P2 Q{m['q']}】全港答对率 {m['correct_rate']} | 最毒陷阱项 {m['top_distractor']}：{m['concept_and_trap']}"
                    ny = draw_cp_tip_box(cur_page, cur_y, tip)
                    if ny is None:
                        cur_page = out_doc.new_page(width=A4_W, height=A4_H)
                        cur_y = MARGIN_TOP
                        cur_y = draw_cp_tip_box(cur_page, cur_y, tip) or cur_y
                    else:
                        cur_y = ny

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

        self.send_error(404, "Not Found")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--test", action="store_true", help="Run smoke test generating sample handout")
    args = parser.parse_args()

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
