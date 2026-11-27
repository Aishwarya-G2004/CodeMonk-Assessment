"""Chat -> PDF (core requirement 7).

Every user and assistant message in order, each with its timestamp and web-search state; under each
answer its citations (document: file, date, version, section, page, version status; table: tables,
SQL and result rows; web: title and URL) and its chart, re-drawn from the same data.
DejaVu fonts (shipped with matplotlib) are embedded so symbols such as the rupee sign render.
"""

import io
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import matplotlib
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.models import ChatMessage, ChatSession

matplotlib.use("Agg")  # no display; must be set before pyplot is imported
import matplotlib.pyplot as plt  # noqa: E402

_FONT_DIR = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
_FONTS = {
    "Body": "DejaVuSans.ttf",
    "Body-Bold": "DejaVuSans-Bold.ttf",
    "Body-Italic": "DejaVuSans-Oblique.ttf",
    "Mono": "DejaVuSansMono.ttf",
}
for _name, _file in _FONTS.items():
    if _name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(_name, str(_FONT_DIR / _file)))
pdfmetrics.registerFontFamily(
    "Body", normal="Body", bold="Body-Bold", italic="Body-Italic", boldItalic="Body-Bold"
)

ROUTE_LABEL = {
    "sql": "tables",
    "documents": "documents",
    "hybrid": "tables + documents",
    "web": "web",
    "conversation": "conversation history",
}
STATUS_LABEL = {
    "latest": "latest version",
    "only_version": "only version",
    "superseded": "OLDER version",
    "not_yet_effective": "not yet effective",
    "undated": "undated",
}

BASE = ParagraphStyle("base", fontName="Body", fontSize=9.5, leading=13, alignment=TA_LEFT)
STYLES = {
    "title": ParagraphStyle(
        "title", parent=BASE, fontName="Body-Bold", fontSize=16, leading=20, spaceAfter=4
    ),
    "meta": ParagraphStyle("meta", parent=BASE, fontSize=8, textColor=colors.grey),
    "who": ParagraphStyle(
        "who", parent=BASE, fontName="Body-Bold", fontSize=9, textColor=colors.HexColor("#1f2937")
    ),
    "body": BASE,
    "bullet": ParagraphStyle("bullet", parent=BASE, leftIndent=12, bulletIndent=2),
    "heading": ParagraphStyle("heading", parent=BASE, fontName="Body-Bold", spaceBefore=4),
    "src_title": ParagraphStyle(
        "src",
        parent=BASE,
        fontName="Body-Bold",
        fontSize=8.5,
        spaceBefore=4,
        textColor=colors.HexColor("#374151"),
    ),
    "src": ParagraphStyle("srcitem", parent=BASE, fontSize=8, leading=10.5, leftIndent=8),
    "quote": ParagraphStyle(
        "quote",
        parent=BASE,
        fontName="Body-Italic",
        fontSize=7.5,
        leading=10,
        leftIndent=16,
        textColor=colors.HexColor("#4b5563"),
    ),
    "code": ParagraphStyle(
        "code",
        parent=BASE,
        fontName="Mono",
        fontSize=7,
        leading=9,
        leftIndent=16,
        textColor=colors.HexColor("#111827"),
        backColor=colors.HexColor("#f3f4f6"),
    ),
    "cell": ParagraphStyle("cell", parent=BASE, fontSize=7.5, leading=9.5),
    "error": ParagraphStyle("error", parent=BASE, textColor=colors.HexColor("#b91c1c")),
}

_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def inline(text: str) -> str:
    """Markdown inline -> reportlab mini-HTML (escaped first, so content can never inject markup)."""
    t = escape(text)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"`([^`]+)`", r'<font face="Mono">\1</font>', t)
    t = re.sub(r"\[([TEW]\d+)\]", r'<font color="#2563eb">[\1]</font>', t)
    return t


def _md_table(lines: list[str], width: float) -> Table:
    rows = [
        [Paragraph(inline(c.strip()), STYLES["cell"]) for c in ln.strip().strip("|").split("|")]
        for ln in lines
        if not _TABLE_RULE.match(ln)
    ]
    ncols = max(len(r) for r in rows)
    rows = [r + [Paragraph("", STYLES["cell"])] * (ncols - len(r)) for r in rows]
    table = Table(rows, colWidths=[width / ncols] * ncols, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d1d5db")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3f4f6")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return table


def markdown_flowables(text: str, width: float, style: ParagraphStyle = BASE) -> list:
    out: list = []
    lines = text.replace("\r\n", "\n").split("\n")
    para: list[str] = []
    i = 0

    def flush() -> None:
        if para:
            out.append(Paragraph(inline(" ".join(para)), style))
            para.clear()

    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()
        if stripped.startswith("|"):
            flush()
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            out.append(_md_table(block, width))
            continue
        if not stripped:
            flush()
        elif m := re.match(r"^#{1,6}\s+(.*)", stripped):
            flush()
            out.append(Paragraph(inline(m.group(1)), STYLES["heading"]))
        elif m := re.match(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)", line):
            flush()
            indent = 12 + 10 * (len(m.group(1)) // 2)
            out.append(
                Paragraph(
                    inline(m.group(2)),
                    ParagraphStyle("b", parent=STYLES["bullet"], leftIndent=indent),
                    bulletText="•",
                )
            )
        else:
            para.append(stripped)
        i += 1
    flush()
    return out


def chart_image(spec: dict[str, Any], width: float) -> Image:
    fig, ax = plt.subplots(figsize=(7, 3.4), dpi=150)
    labels = [str(d[spec["x_key"]]) for d in spec["data"]]
    series = spec["series"]
    if spec["type"] == "pie":
        ax.pie(
            [d[series[0]["key"]] for d in spec["data"]],
            labels=labels,
            autopct="%1.1f%%",
            textprops={"fontsize": 7},
        )
        ax.axis("equal")
    else:
        for n, s in enumerate(series):
            values = [d[s["key"]] for d in spec["data"]]
            if spec["type"] == "line":
                ax.plot(labels, values, marker="o", label=s["label"])
            else:
                step = 0.8 / len(series)
                xs = [k + n * step - 0.4 + step / 2 for k in range(len(labels))]
                ax.bar(xs, values, width=step, label=s["label"])
                ax.set_xticks(range(len(labels)), labels)
        ax.set_xlabel(spec["x_label"], fontsize=8)
        ax.set_ylabel(spec["y_label"], fontsize=8)
        ax.tick_params(labelsize=7)
        ax.grid(axis="y", alpha=0.3)
        plt.setp(
            ax.get_xticklabels(),
            rotation=30 if len(labels) > 5 else 0,
            ha="right" if len(labels) > 5 else "center",
        )
        if len(series) > 1:
            ax.legend(fontsize=7)
    ax.set_title(f"{spec['title']}  [{spec['citation_id']}]", fontsize=9)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    return Image(buf, width=width, height=width * 3.4 / 7)


def citation_flowables(c: dict[str, Any], width: float) -> list:
    cid = f'<font color="#2563eb">[{escape(c["id"])}]</font>'
    if c["type"] == "document":
        parts = [f"<b>{escape(c['filename'])}</b>"]
        if c.get("document_date"):
            parts.append(f"{escape(c.get('date_label') or 'Dated')}: {c['document_date']}")
        if c.get("version_label"):
            parts.append(f"version {escape(c['version_label'])}")
        if c.get("section"):
            parts.append(f"section “{escape(c['section'])}”")
        if c.get("page"):
            parts.append(f"page {c['page']}")
        status = STATUS_LABEL.get(c.get("version_status", ""), c.get("version_status", ""))
        if c.get("version_status") == "superseded" and c.get("latest_date"):
            status += f" (latest is {c['latest_date']}, {escape(c.get('latest_filename') or '')})"
        parts.append(status)
        return [
            Paragraph(f"{cid} Document - " + " - ".join(parts), STYLES["src"]),
            Paragraph(escape(c.get("quote", "")).replace("\n", "<br/>"), STYLES["quote"]),
        ]
    if c["type"] == "table":
        out = [
            Paragraph(
                f"{cid} Tables: <b>{escape(', '.join(c['tables']))}</b> - {c['row_count']} result row(s)"
                + (f" - {escape(c['explanation'])}" if c.get("explanation") else ""),
                STYLES["src"],
            )
        ]
        for a in c.get("assumptions") or []:
            out.append(Paragraph(f"Assumption: {escape(a)}", STYLES["quote"]))
        for r in c.get("business_rules") or []:
            where = f", section “{escape(r['section'])}”" if r.get("section") else ""
            out.append(
                Paragraph(
                    f"Business rule applied from <b>{escape(r['filename'])}</b>{where}", STYLES["quote"]
                )
            )
        if c.get("sql"):
            sql = escape(c["sql"]).replace("\n", "<br/>").replace("  ", "&nbsp;&nbsp;")
            out.append(Paragraph(sql, STYLES["code"]))
        if c.get("rows"):
            preview = [c["columns"], *c["rows"][:12]]
            lines = [
                "| " + " | ".join(str(v) if v is not None else "-" for v in row) + " |" for row in preview
            ]
            out.append(Spacer(1, 2))
            out.append(_md_table(lines, width - 16))
            if c.get("row_count", 0) > 12:
                out.append(Paragraph(f"... first 12 of {c['row_count']} rows shown", STYLES["quote"]))
        return out
    return [Paragraph(f"{cid} Web - <b>{escape(c['title'])}</b> - {escape(c['url'])}", STYLES["src"])]


def _when(m: ChatMessage) -> str:
    return m.created_at.astimezone().strftime("%d %b %Y, %H:%M:%S %Z").strip()


def render_chat_pdf(chat: ChatSession) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.6 * cm,
        bottomMargin=1.6 * cm,
        title=chat.title,
        author="VoltKart Assistant",
    )
    width = doc.width
    story: list = [
        Paragraph(escape(chat.title), STYLES["title"]),
        Paragraph(
            f"VoltKart Assistant - chat export - {len(chat.messages)} messages - exported "
            f"{datetime.now().astimezone().strftime('%d %b %Y, %H:%M %Z')}",
            STYLES["meta"],
        ),
        Spacer(1, 10),
    ]
    for m in chat.messages:
        web = f"web search {'on' if m.web_search_enabled else 'off'}"
        if m.role == "user":
            head = f"User - {_when(m)} - {web}"
            block = [Paragraph(head, STYLES["who"]), *markdown_flowables(m.content, width)]
            story.append(KeepTogether(block))
        else:
            route = ROUTE_LABEL.get(m.route or "", m.route or "")
            head = f"Assistant - {_when(m)} - {web}" + (f" - answered from {route}" if route else "")
            story.append(Paragraph(head, STYLES["who"]))
            story.extend(
                markdown_flowables(m.content, width, STYLES["error"] if m.status == "error" else BASE)
            )
            if m.chart:
                story.append(Spacer(1, 4))
                story.append(chart_image(m.chart, width * 0.9))
            if m.citations:
                story.append(Paragraph("Sources", STYLES["src_title"]))
                for c in m.citations:
                    story.extend(citation_flowables(c, width))
            elif m.status != "error" and m.role == "assistant":
                note = (
                    "Source: this conversation's history."
                    if m.route == "conversation"
                    else "No sources cited (nothing was found in the uploaded files)."
                )
                story.append(Paragraph(note, STYLES["quote"]))
        story.append(Spacer(1, 10))
    doc.build(story)
    return buf.getvalue()
