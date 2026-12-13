from __future__ import annotations

"""Minimal dependency-free PDF writer for brief export.

Renders the structured brief (+ stats when available) as a clean,
multi-page PDF with Helvetica. Deliberately tiny: text in, PDF bytes out,
no reportlab/fpdf dependency to install or break.
"""

import textwrap
from typing import Any

PAGE_W, PAGE_H = 595, 842  # A4 in points
MARGIN = 48
WIDTH_CHARS = 92


def _escape(text: str) -> str:
    # Core PDF fonts are Latin-1: map common glyphs instead of losing them.
    clean = (
        str(text)
        .replace("—", "-").replace("–", "-").replace("·", ".")
        .replace("₹", "Rs.").replace("✓", "").replace("→", "->")
        .replace("▾", "").replace("“", '"').replace("”", '"')
    )
    return clean.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(text: str, bold_prefix: str = "") -> list[str]:
    out: list[str] = []
    for chunk in str(text).splitlines() or [""]:
        out.extend(textwrap.wrap(chunk, WIDTH_CHARS) or [""])
    if bold_prefix:
        out = [bold_prefix + out[0]] + out[1:] if out else [bold_prefix]
    return out


def brief_to_lines(brief: dict[str, Any], stats: dict[str, Any] | None = None) -> list[tuple[str, int]]:
    """Return (line, font_size) pairs: 15=title, 12=heading, 10=body."""
    stats = stats or {}
    lines: list[tuple[str, int]] = []
    add = lambda text, size=10: lines.extend((l, size) for l in _wrap(text))  # noqa: E731

    lines.append((f"Talent Market Brief: {brief.get('role','')} — {brief.get('location','')}", 15))
    lines.append(("", 10))
    lines.append(("Summary", 12))
    add(brief.get("summary", ""))
    lines.append(("", 10))

    if stats:
        lines.append(("Market snapshot", 12))
        add(f"Postings analyzed: {stats.get('relevant_postings','-')} · Employers: {stats.get('unique_employers','-')} · "
            f"Recent (30d): {stats.get('recent_postings_30d','-')} · Salary disclosed: {round((stats.get('salary_disclosure_rate',0) or 0)*100,1)}%")
        if stats.get("salary_median") is not None:
            cur = stats.get("salary_currency", "")
            add(f"Compensation ({cur}, annual): median {stats['salary_median']:,.0f} "
                f"(P25 {stats.get('salary_p25') or 0:,.0f} - P75 {stats.get('salary_p75') or 0:,.0f})")
        lines.append(("", 10))

    lines.append(("Key insights", 12))
    for i, ins in enumerate(brief.get("insights", []), 1):
        add(f"{i}. [{ins.get('confidence','')} | evidence: {ins.get('evidence_count',0)}] {ins.get('text','')}")
        if ins.get("evidence_basis"):
            add(f"   Evidence: {ins['evidence_basis']}")
    lines.append(("", 10))

    rec = brief.get("recommendations") or {}
    lines.append(("Recommendations", 12))
    add(f"Suggested title: {rec.get('suggested_job_title','')}")
    add(f"Salary band: {rec.get('salary_band','')}")
    if rec.get("top_skills_to_lead"):
        add(f"Top skills: {', '.join(rec['top_skills_to_lead'])}")
    if rec.get("notes"):
        add(rec["notes"])
    lines.append(("", 10))

    outlook = brief.get("hiring_outlook") or {}
    lines.append(("Hiring outlook", 12))
    add(f"{outlook.get('label','')} — {outlook.get('reason','')}")
    lines.append(("", 10))

    lines.append(("Run notes", 12))
    for note in brief.get("run_notes", []):
        add(f"- {note}")
    lines.append(("", 10))

    top_emp = stats.get("top_employers") or []
    top_sk = stats.get("top_skills") or []
    if top_emp or top_sk:
        lines.append(("Evidence", 12))
        if top_emp:
            add("Top employers: " + ", ".join(f"{e.get('skill')}: {e.get('count')}" for e in top_emp[:8]))
        if top_sk:
            add("Top skills: " + ", ".join(f"{s.get('skill')}: {s.get('count')}" for s in top_sk[:10]))
    return lines


def render_pdf(brief: dict[str, Any], stats: dict[str, Any] | None = None) -> bytes:
    lines = brief_to_lines(brief, stats)
    # Paginate: ~52 body lines per A4 page at 10pt/14 leading.
    pages: list[list[tuple[str, int]]] = [[]]
    y = PAGE_H - MARGIN
    for text, size in lines:
        leading = size + 5
        if y - leading < MARGIN:
            pages.append([])
            y = PAGE_H - MARGIN
        pages[-1].append((text, size))
        y -= leading

    objects: list[bytes] = []

    def obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    n_pages = len(pages)
    font_regular = None
    font_bold = None
    page_obj_ids: list[int] = []
    content_ids: list[int] = []

    # Reserve ids: 1=catalog, 2=pages, 3=font regular, 4=font bold, then per page.
    objects.append(b"")  # 1 placeholder
    objects.append(b"")  # 2 placeholder
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    font_regular, font_bold = 3, 4

    for page_lines in pages:
        stream_parts: list[str] = []
        yy = PAGE_H - MARGIN
        for text, size in page_lines:
            font = font_bold if size > 10 else font_regular
            stream_parts.append(
                f"BT /F{font} {size} Tf 1 0 0 1 {MARGIN} {yy - size} Tm ({_escape(text)}) Tj ET"
            )
            yy -= size + 5
        stream = "\n".join(stream_parts).encode("latin-1", "replace")
        page_id = len(objects) + 1
        content_id = page_id + 1
        objects.append(b"")  # page placeholder, filled below
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        page_obj_ids.append(page_id)
        content_ids.append(content_id)

    kids = " ".join(f"{i} 0 R" for i in page_obj_ids)
    objects[1] = f"<< /Type /Catalog /Pages 2 0 R >>".encode()
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode()  # pages dict (id 2)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    for pid, cid in zip(page_obj_ids, content_ids):
        objects[pid - 1] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
            f"/Contents {cid} 0 R /Resources << /Font << /F{font_regular} {font_regular} 0 R /F{font_bold} {font_bold} 0 R >> >> >>"
        ).encode()

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    return bytes(out)
