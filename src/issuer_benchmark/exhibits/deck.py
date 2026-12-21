"""PowerPoint export of the exhibit set for one institution.

Every figure is the PNG returned by ``exhibits.render``, the same bytes the Streamlit app
shows. The deck draws nothing itself. Each slide's notes carry the exhibit's caption (period
and coverage) and the SHA-256 of its figure, which the app prints under the same figure.
"""

from __future__ import annotations

import io
from pathlib import Path

from pptx import Presentation
from pptx.util import Emu, Inches, Pt

from issuer_benchmark.exhibits.bundle import PEER_DEFINITIONS, Bundle
from issuer_benchmark.exhibits.render import PEER_LABELS, Exhibit, exhibit_set

__all__ = ["DIGEST_PREFIX", "build_deck", "deck_exhibits"]

DIGEST_PREFIX = "figure sha256 "
_WIDTH, _HEIGHT = Inches(13.333), Inches(7.5)


def deck_exhibits(b: Bundle, rssd: int, metric: str) -> list[tuple[str, Exhibit]]:
    """(slide title, exhibit) in deck order. Exhibits that depend on the peer definition
    appear once per definition, labelled; the others appear once."""
    out: list[tuple[str, Exhibit]] = []
    seen: set[str] = set()
    per = {p: exhibit_set(b, rssd, p, metric) for p in PEER_DEFINITIONS}
    for i, first in enumerate(per[PEER_DEFINITIONS[0]]):
        if first.key in ("peer_grouping", "oaxaca", "interchange_coverage"):
            if first.key not in seen:
                out.append((first.title, first))
                seen.add(first.key)
            continue
        for p in PEER_DEFINITIONS:
            e = per[p][i]
            out.append((f"{e.title}: {PEER_LABELS[p]}", e))
    return out


def _picture(slide, png: bytes, top: int) -> None:  # noqa: ANN001
    from PIL import Image

    w, h = Image.open(io.BytesIO(png)).size
    max_w, max_h = _WIDTH - Inches(0.6), _HEIGHT - top - Inches(0.2)
    scale = min(max_w / w, max_h / h)
    pw, ph = int(w * scale), int(h * scale)
    slide.shapes.add_picture(io.BytesIO(png), Emu((_WIDTH - pw) // 2), Emu(top), Emu(pw), Emu(ph))


def _text(slide, text: str, top: int, size: int, *, bold: bool = False) -> None:  # noqa: ANN001
    box = slide.shapes.add_textbox(Inches(0.3), Emu(top), _WIDTH - Inches(0.6), Inches(0.5))
    tf = box.text_frame
    tf.word_wrap = True
    for i, line in enumerate(text.split("\n")):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.text = line
        para.font.size = Pt(size)
        para.font.bold = bold


def build_deck(b: Bundle, rssd: int, metric: str, path: Path | str) -> Path:
    prs = Presentation()
    prs.slide_width, prs.slide_height = _WIDTH, _HEIGHT
    blank = prs.slide_layouts[6]
    exhibits = deck_exhibits(b, rssd, metric)

    s = prs.slides.add_slide(blank)
    _text(s, b.name(rssd), Inches(1.4), 32, bold=True)
    notes = b.meta.get("notes", {})
    hc = notes.get("holding_company") if isinstance(notes, dict) else None
    counts = b.panel_counts
    lines = [
        f"RSSD {rssd} · period {b.target} · rank migration {b.quarters[0]} to {b.quarters[-1]}",
        f"Holding company: {hc}" if hc else "",
        "Peer definitions, shown side by side and never substituted: medoid cluster and the 20 "
        "nearest neighbours (kNN).",
        f"Gate: {b.meta['gate']}.",
        f"Panel: {int(counts['banks'].iloc[-1]):,} banks at {b.target}; "
        f"{len(b.exclusions)} bank-quarter(s) excluded across the span for failing a "
        "data-quality check (listed in docs/exclusions.csv).",
        "Interchange is collected from FFIEC 051 filers in December only: three annual points "
        "across the span.",
        f"{len(exhibits)} exhibits follow. Each carries its period and coverage.",
    ]
    _text(s, "\n".join(x for x in lines if x), Inches(2.4), 14)

    for title, e in exhibits:
        slide = prs.slides.add_slide(blank)
        _text(slide, title, Inches(0.15), 18, bold=True)
        _picture(slide, e.png, Inches(0.75))
        slide.notes_slide.notes_text_frame.text = f"{e.caption}\n{DIGEST_PREFIX}{e.digest}"
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))
    return out
