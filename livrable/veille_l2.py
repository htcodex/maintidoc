"""Document de veille du livrable 2 : PDF produit depuis docs/veille/veille_rag.md (source versionnée).

Markdown pris en charge : titres #, ##, ###, paragraphes, **gras**, tableaux |…|, URL en fin de source.
"""

import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from rapport_l1 import S, table

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "veille" / "veille_rag.md"

ST = {
    "h1": ParagraphStyle("vh1", parent=S["h1"], fontSize=14.5, leading=18, spaceBefore=0, spaceAfter=3),
    "h2": ParagraphStyle("vh2", parent=S["h2"], fontSize=11.5, leading=14, spaceBefore=7, spaceAfter=2),
    "h3": ParagraphStyle("vh3", parent=S["h2"], fontSize=9.8, leading=12, spaceBefore=6, spaceAfter=1.5,
                         textColor=colors.HexColor("#1f3a5f")),
    "p": ParagraphStyle("vp", parent=S["p"], fontSize=8.6, leading=11.2, spaceAfter=2.5),
    "src": ParagraphStyle("vs", parent=S["p"], fontSize=7.4, leading=9.2, spaceAfter=1.2),
    "meta": ParagraphStyle("vm", parent=S["cap"], fontSize=8, spaceAfter=4),
}


def _inline(t: str) -> str:
    t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return re.sub(r"(https?://\S+)", r"<font color='#1f3a5f'>\1</font>", t)


def build(cfg, out_path: Path, source: Path = SRC, livrable: int = 2, sujet: str = "bonnes pratiques RAG"):
    team = cfg["nom_equipe"]
    lines = source.read_text(encoding="utf-8").splitlines()
    st, i, in_sources = [], 0, False
    while i < len(lines):
        ln = lines[i].rstrip()
        if not ln:
            i += 1
            continue
        if ln.startswith("# "):
            st.append(Paragraph(_inline(ln[2:]), ST["h1"]))
            st.append(Paragraph(f"Livrable {livrable} — MaintiDoc — équipe {team} — "
                                + ", ".join(f"{m['prenom']} {m['nom']}" for m in cfg["membres"])
                                + " — décembre 2026", ST["meta"]))
        elif ln.startswith("## "):
            in_sources = ln[3:].strip().endswith("Sources")
            st.append(Paragraph(_inline(ln[3:]), ST["h2"]))
        elif ln.startswith("### "):
            st.append(Paragraph(_inline(ln[4:]), ST["h3"]))
        elif ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip("|").split("|")]
                if not all(set(c) <= set("-: ") for c in cells):
                    rows.append([_inline(c) for c in cells])
                i += 1
            st.append(table(rows, [5.2, 2.0, 2.2, 7.6], font=7.2))
            st.append(Spacer(1, 3))
            continue
        else:
            st.append(Paragraph(_inline(ln), ST["src" if in_sources else "p"]))
        i += 1

    def footer(c, d):
        c.saveState()
        c.setFont("H", 7.5)
        c.setFillColor(colors.HexColor("#666666"))
        c.drawString(2 * cm, 1.0 * cm, f"L{livrable} MaintiDoc — équipe {team} — veille : {sujet}")
        c.drawRightString(19 * cm, 1.0 * cm, f"Page {d.page}")
        c.restoreState()

    SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.6 * cm,
                      bottomMargin=1.6 * cm, title=f"L{livrable} MaintiDoc — {team} — Veille").build(
        st, onFirstPage=footer, onLaterPages=footer)
