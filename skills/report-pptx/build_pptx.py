#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""report-pptx: reports/{종목명}.md 를 읽어 디자인된 PPTX 리포트로 변환한다.

사양(고정):
- 슬라이드 순서: 표지 → 종목 개요 → 재무 요약 → 가격/추세 → 뉴스·심리 → 리스크 → 한 줄 종합
- 디자인: KB 옐로우(#FFBC00) 포인트 + 그레이/화이트 본문, 차분한 금융 리포트 톤
- 한글 폰트: '맑은 고딕' 하나로 고정(글자 깨짐 방지)
- 표가 슬라이드 밖으로 잘리지 않게: 행이 넘치면 줄이고 "(이하 N행 생략)" 표기
- 컴플라이언스 린트: 매수/매도·목표가 단정 표현 발견 시 경고 출력(차단은 안 함)

입력 마크다운 계약(아래 H2 섹션 키워드로 슬라이드를 매핑):
  # {종목명} ...            (H1: 표지 제목)
  - 작성일: YYYY-MM-DD      (전문 어딘가의 작성일 메타)
  ## 종목 개요
  ## 재무 요약              (마크다운 표 + 선택적 ```chart 블록)
  ## 가격/추세              (선택적 ```chart 블록 + 불릿)
  ## 뉴스·심리
  ## 리스크
  ## 한 줄 종합

차트 블록(선택):
  ```chart
  {"type":"bar","title":"연간 실적(조원)","x":["2023","2024","2025"],
   "series":[{"name":"매출액","values":[258.9,300.9,333.6]}],
   "source":"출처: DART, 각 연도 사업보고서"}
  ```
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# ---------- 디자인 상수 ----------
KB_YELLOW = RGBColor(0xFF, 0xBC, 0x00)
DARK = RGBColor(0x33, 0x33, 0x33)
GRAY = RGBColor(0x66, 0x66, 0x66)
LIGHT = RGBColor(0xF4, 0xF4, 0xF4)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
FONT = "맑은 고딕"

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)
MARGIN = Inches(0.6)
CONTENT_W = SLIDE_W - MARGIN * 2
TITLE_BAR_H = Inches(1.0)
CONTENT_TOP = Inches(1.45)
CONTENT_BOTTOM = Inches(6.7)
FOOTER = "본 분석은 학습용입니다. 매수·매도 의견이 아니며 판단 근거 제시까지만 제공합니다."

# 컴플라이언스 금지 표현(단정형)
FORBIDDEN = [
    r"매수\s*(추천|권유|의견|하세요|하십시오|바람)",
    r"매도\s*(추천|권유|의견|하세요|하십시오|바람)",
    r"강력\s*매수",
    r"목표\s*주?가",
    r"비중\s*(확대|축소)",
    r"적정\s*주가",
]

# matplotlib 한글 폰트 고정
for _cand in ("Malgun Gothic", "맑은 고딕", "MalgunGothic"):
    try:
        import matplotlib.font_manager as fm

        fm.findfont(_cand, fallback_to_default=False)
        plt.rcParams["font.family"] = _cand
        break
    except Exception:
        continue
plt.rcParams["axes.unicode_minus"] = False


# ---------- 텍스트 유틸 ----------
def clean_inline(s: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)  # 링크 → 표시 텍스트
    s = s.replace("**", "").replace("__", "").replace("`", "")
    return s.strip()


def set_font(run, size, *, bold=False, color=DARK):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = FONT  # a:latin
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = rPr.makeelement(qn(tag), {})
            rPr.append(el)
        el.set("typeface", FONT)


def add_rect(slide, left, top, width, height, color):
    from pptx.enum.shapes import MSO_SHAPE

    shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
    shp.fill.solid()
    shp.fill.fore_color.rgb = color
    shp.line.fill.background()
    shp.shadow.inherit = False
    return shp


def add_text(slide, left, top, width, height, lines, *, size=14, color=DARK,
             bold=False, bullet=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
    tb = slide.shapes.add_textbox(left, top, width, height)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    if isinstance(lines, str):
        lines = [lines]
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(4)
        run = p.add_run()
        run.text = ("• " + line) if bullet else line
        set_font(run, size, bold=bold, color=color)
    return tb


# ---------- 슬라이드 빌더 ----------
def blank_slide(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def add_footer(slide):
    add_text(slide, MARGIN, Inches(7.05), CONTENT_W, Inches(0.35),
             FOOTER, size=8.5, color=GRAY)


def add_title_bar(slide, title):
    # 좌측 옐로우 액센트 + 제목
    add_rect(slide, MARGIN, Inches(0.55), Inches(0.16), Inches(0.55), KB_YELLOW)
    add_text(slide, MARGIN + Inches(0.32), Inches(0.5), CONTENT_W - Inches(0.32),
             Inches(0.7), title, size=26, color=DARK, bold=True,
             anchor=MSO_ANCHOR.MIDDLE)
    # 하단 옐로우 구분선
    add_rect(slide, MARGIN, Inches(1.22), CONTENT_W, Pt(2.2), KB_YELLOW)


def cover_slide(prs, name, date_str):
    slide = blank_slide(prs)
    add_rect(slide, 0, 0, SLIDE_W, SLIDE_H, WHITE)
    # 좌측 옐로우 패널
    add_rect(slide, 0, 0, Inches(0.45), SLIDE_H, KB_YELLOW)
    add_rect(slide, 0, Inches(2.55), SLIDE_W, Inches(0.07), KB_YELLOW)
    add_text(slide, Inches(1.0), Inches(1.5), Inches(11), Inches(1.1),
             name, size=46, color=DARK, bold=True)
    add_text(slide, Inches(1.0), Inches(2.75), Inches(11), Inches(0.6),
             "종목 리서치 리포트 (학습용)", size=20, color=GRAY)
    meta = []
    if date_str:
        meta.append(f"작성일: {date_str}")
    meta.append("작성: 주식 분석팀 (펀더멘털·차트·뉴스·리스크)")
    add_text(slide, Inches(1.0), Inches(3.6), Inches(11), Inches(1.0),
             meta, size=14, color=DARK)
    add_text(slide, Inches(1.0), Inches(6.6), Inches(11.5), Inches(0.5),
             "본 리포트는 학습용 분석이며, 매수·매도 의견이나 목표가를 제시하지 않습니다.",
             size=11, color=GRAY)
    return slide


def render_chart(spec: dict) -> str:
    fig, ax = plt.subplots(figsize=(6.2, 3.4), dpi=150)
    x = spec.get("x", [])
    series = spec.get("series", [])
    ctype = spec.get("type", "bar")
    colors = ["#FFBC00", "#666666", "#BFBFBF", "#333333"]
    if ctype == "line":
        for i, s in enumerate(series):
            ax.plot(x, s.get("values", []), marker="o",
                    color=colors[i % len(colors)], label=s.get("name", ""))
    else:
        import numpy as np

        n = len(series)
        idx = np.arange(len(x))
        bw = 0.8 / max(n, 1)
        for i, s in enumerate(series):
            ax.bar(idx + i * bw, s.get("values", []), bw,
                   color=colors[i % len(colors)], label=s.get("name", ""))
        ax.set_xticks(idx + bw * (n - 1) / 2)
        ax.set_xticklabels(x)
    if spec.get("title"):
        ax.set_title(spec["title"], fontsize=12, color="#333333")
    if len(series) > 1 or series and series[0].get("name"):
        ax.legend(fontsize=9, frameon=False)
    ax.tick_params(colors="#666666", labelsize=9)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#CCCCCC")
    ax.grid(axis="y", color="#EEEEEE", linewidth=0.8)
    fig.tight_layout()
    tmp = Path(tempfile.gettempdir()) / f"chart_{abs(hash(json.dumps(spec)))}.png"
    fig.savefig(tmp, transparent=False, facecolor="white")
    plt.close(fig)
    return str(tmp)


def add_table(slide, rows, left, top, width, max_body_rows=7):
    header = rows[0]
    body = rows[1:]
    truncated = 0
    if len(body) > max_body_rows:
        truncated = len(body) - max_body_rows
        body = body[:max_body_rows]
    data = [header] + body
    nrows, ncols = len(data), len(header)
    row_h = Inches(0.42)
    height = row_h * nrows
    gt = slide.shapes.add_table(nrows, ncols, left, top, width, height).table
    gt.first_row = False
    col_w = int(width / ncols)
    for c in range(ncols):
        gt.columns[c].width = col_w
    fsize = 11 if ncols <= 5 else (9.5 if ncols <= 7 else 8)
    for r, row in enumerate(data):
        for c in range(ncols):
            cell = gt.cell(r, c)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = Inches(0.08)
            cell.margin_right = Inches(0.08)
            cell.margin_top = Inches(0.02)
            cell.margin_bottom = Inches(0.02)
            cell.text = clean_inline(row[c]) if c < len(row) else ""
            cell.fill.solid()
            if r == 0:
                cell.fill.fore_color.rgb = KB_YELLOW
            else:
                cell.fill.fore_color.rgb = WHITE if r % 2 else LIGHT
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER if (r == 0 or c == 0) else PP_ALIGN.LEFT
            for run in p.runs:
                set_font(run, fsize, bold=(r == 0),
                         color=(DARK if r == 0 else DARK))
    bottom = top + height
    if truncated:
        add_text(slide, left, bottom + Inches(0.05), width, Inches(0.3),
                 f"(이하 {truncated}행 생략 — 슬라이드 가독성 위해 축약)",
                 size=9, color=GRAY)
        bottom += Inches(0.35)
    return bottom


# ---------- 마크다운 파싱 ----------
def parse_markdown(text: str):
    lines = text.splitlines()
    title, date_str = None, None
    for ln in lines[:25]:
        if title is None and ln.startswith("# "):
            title = clean_inline(ln[2:])
        m = re.search(r"작성일\s*[:：]\s*(.+)", ln)
        if m:
            date_str = clean_inline(m.group(1))
    # 섹션 분할
    sections = []
    cur = None
    for ln in lines:
        if ln.startswith("## "):
            cur = {"heading": clean_inline(ln[3:]), "body": []}
            sections.append(cur)
        elif cur is not None:
            cur["body"].append(ln)
    return title, date_str, sections


def parse_blocks(body_lines):
    """섹션 본문을 (kind, payload) 블록 리스트로 분해."""
    blocks = []
    i = 0
    n = len(body_lines)
    while i < n:
        ln = body_lines[i]
        s = ln.strip()
        if s.startswith("```chart"):
            j = i + 1
            buf = []
            while j < n and not body_lines[j].strip().startswith("```"):
                buf.append(body_lines[j])
                j += 1
            try:
                blocks.append(("chart", json.loads("\n".join(buf))))
            except Exception:
                pass
            i = j + 1
            continue
        if s.startswith("|") and s.endswith("|"):
            tbl = []
            while i < n and body_lines[i].strip().startswith("|"):
                row = [c.strip() for c in body_lines[i].strip().strip("|").split("|")]
                tbl.append(row)
                i += 1
            # 구분선(---) 제거
            tbl = [r for r in tbl if not all(set(c) <= set("-: ") for c in r)]
            if tbl:
                blocks.append(("table", tbl))
            continue
        if s and not s.startswith("#"):
            txt = re.sub(r"^[-*]\s+", "", s)
            txt = re.sub(r"^\d+\.\s+", "", txt)
            blocks.append(("text", clean_inline(txt)))
        i += 1
    return blocks


def content_slide(prs, heading, body_lines, *, oneliner=False):
    slide = blank_slide(prs)
    add_rect(slide, 0, 0, SLIDE_W, SLIDE_H, WHITE)
    blocks = parse_blocks(body_lines)

    if oneliner:
        # "한 줄 종합" 전용 디자인
        add_rect(slide, 0, Inches(2.4), SLIDE_W, Inches(2.7), KB_YELLOW)
        texts = [b[1] for b in blocks if b[0] == "text"]
        msg = texts[0] if texts else heading
        add_text(slide, Inches(1.2), Inches(2.4), Inches(10.9), Inches(2.7),
                 msg, size=24, color=DARK, bold=True,
                 align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.MIDDLE)
        add_text(slide, MARGIN, Inches(0.5), CONTENT_W, Inches(0.7),
                 heading, size=26, color=DARK, bold=True)
        add_rect(slide, MARGIN, Inches(1.22), CONTENT_W, Pt(2.2), KB_YELLOW)
        add_footer(slide)
        return slide

    add_title_bar(slide, heading)
    y = CONTENT_TOP
    consumed = set()
    ROW = Inches(0.42)

    # 표 + 차트가 함께 있으면 좌(표)·우(차트) 2단 배치로 세로 공간 절약
    t_idx = next((i for i, b in enumerate(blocks) if b[0] == "table"), None)
    c_idx = next((i for i, b in enumerate(blocks) if b[0] == "chart"), None)
    if t_idx is not None and c_idx is not None:
        left_w = Inches(5.95)
        right_x = MARGIN + Inches(6.2)
        right_w = Inches(6.0)
        tb_bottom = add_table(slide, blocks[t_idx][1], MARGIN, y, left_w,
                              max_body_rows=8)
        img = render_chart(blocks[c_idx][1])
        slide.shapes.add_picture(img, right_x, y, width=right_w)
        cbottom = y + Inches(right_w / Inches(1) * 3.4 / 6.2)
        if blocks[c_idx][1].get("source"):
            add_text(slide, right_x, cbottom, right_w, Inches(0.3),
                     clean_inline(blocks[c_idx][1]["source"]), size=9, color=GRAY)
            cbottom += Inches(0.32)
        consumed = {t_idx, c_idx}
        y = max(tb_bottom, cbottom) + Inches(0.2)

    text_buf = []

    def flush_text():
        nonlocal y, text_buf
        if not text_buf:
            return
        avail = CONTENT_BOTTOM - y
        max_b = int(avail / ROW) if avail > 0 else 0
        if max_b <= 0:
            add_text(slide, MARGIN, min(y, CONTENT_BOTTOM), CONTENT_W, Inches(0.3),
                     f"(공간 제약으로 {len(text_buf)}개 항목 생략 — 원문 reports/*.md 참조)",
                     size=9, color=GRAY)
            text_buf = []
            return
        shown = text_buf[:max_b]
        h = ROW * len(shown)
        add_text(slide, MARGIN, y, CONTENT_W, h, shown, size=13, color=DARK,
                 bullet=True)
        y = y + h + Inches(0.1)
        if len(text_buf) > len(shown):
            add_text(slide, MARGIN, y, CONTENT_W, Inches(0.3),
                     f"(이하 {len(text_buf) - len(shown)}개 항목 생략)",
                     size=9, color=GRAY)
            y += Inches(0.3)
        text_buf = []

    for idx, (kind, payload) in enumerate(blocks):
        if idx in consumed:
            continue
        if kind == "text":
            text_buf.append(payload)
        elif kind == "table":
            flush_text()
            if y >= CONTENT_BOTTOM - ROW:
                continue
            avail = CONTENT_BOTTOM - y
            max_rows = max(2, int(avail / ROW) - 1)
            y = add_table(slide, payload, MARGIN, y, CONTENT_W,
                          max_body_rows=min(max_rows, 9))
            y += Inches(0.2)
        elif kind == "chart":
            flush_text()
            ch = Inches(3.45)
            if y + ch > CONTENT_BOTTOM:
                add_text(slide, MARGIN, y, CONTENT_W, Inches(0.3),
                         "(공간 제약으로 차트 생략)", size=9, color=GRAY)
                continue
            img = render_chart(payload)
            cw = Inches(6.3)
            slide.shapes.add_picture(img, MARGIN, y, width=cw)
            if payload.get("source"):
                add_text(slide, MARGIN, y + ch, cw, Inches(0.3),
                         clean_inline(payload["source"]), size=9, color=GRAY)
            y = y + ch + Inches(0.35)
    flush_text()
    add_footer(slide)
    return slide


# ---------- 섹션 매핑 ----------
SECTION_ORDER = [
    ("개요", "종목 개요"),
    ("재무", "재무 요약"),
    (("가격", "추세", "차트"), "가격 / 추세"),
    (("뉴스", "심리", "센티"), "뉴스 · 심리"),
    ("리스크", "리스크"),
    (("한 줄", "한줄", "종합"), "한 줄 종합"),
]


def match_section(heading, sections):
    for sec in sections:
        h = sec["heading"]
        if isinstance(heading, tuple):
            if any(k in h for k in heading):
                return sec
        elif heading in h:
            return sec
    return None


def lint_compliance(text):
    hits = []
    for pat in FORBIDDEN:
        for m in re.finditer(pat, text):
            hits.append(m.group(0))
    return hits


def main():
    if len(sys.argv) < 2:
        print("사용법: python build_pptx.py <reports/종목명.md | 종목명>", file=sys.stderr)
        sys.exit(2)
    arg = sys.argv[1]
    md_path = Path(arg)
    if md_path.suffix.lower() != ".md":
        md_path = Path("reports") / f"{arg}.md"
    if not md_path.exists():
        print(f"[오류] 입력 파일 없음: {md_path}", file=sys.stderr)
        sys.exit(1)

    text = md_path.read_text(encoding="utf-8")
    title, date_str, sections = parse_markdown(text)
    if not title:
        title = md_path.stem

    # 컴플라이언스 린트(경고만)
    hits = lint_compliance(text)
    if hits:
        print("[경고] 매수/매도·목표가 단정 표현 의심 발견 → 수정 검토 필요:",
              file=sys.stderr)
        for h in sorted(set(hits)):
            print(f"   · {h}", file=sys.stderr)

    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H

    cover_slide(prs, title, date_str)
    for key, display in SECTION_ORDER:
        sec = match_section(key, sections)
        body = sec["body"] if sec else ["(해당 섹션 내용이 리서치 원문에 없습니다.)"]
        is_one = display == "한 줄 종합"
        content_slide(prs, display, body, oneliner=is_one)

    out = md_path.with_suffix(".pptx")
    prs.save(out)
    print(f"[완료] {out}  (슬라이드 {len(prs.slides._sldIdLst)}장)")
    print(f"  제목: {title} / 작성일: {date_str or '미기재'}")


if __name__ == "__main__":
    main()
