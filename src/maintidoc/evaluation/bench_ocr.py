"""Benchmark OCR (outil non fixé par le cahier des charges) : EasyOCR, RapidOCR, Tesseract 5.

Jeu : les 2 pages scannées du corpus (rendues à 300 dpi, comme à l'ingestion) et les 5 photos de pupitres.
Vérité terrain : le texte source des documents (corpus/content_*.py) et les inscriptions connues des photos.
Critères (consignes du livrable 2) : qualité, temps, mémoire, licence.
Mesures :
  - rappel des mots : part des mots de la vérité terrain retrouvés dans le texte OCR (accents compris) ;
  - rappel des mots sans accents : idem après suppression des accents ;
  - faits clés retrouvés : valeurs techniques et repères indispensables (« 95 N·m », « EQ-P-002 »…) ;
  - temps par image (CPU) ;
  - mémoire : hausse de mémoire du processus Python (EasyOCR, RapidOCR, modèles chargés compris),
    mémoire de pointe du conteneur (Tesseract, cgroup memory.peak).
Tesseract tourne dans l'image docker/tesseract (Alpine, tesseract-ocr + données « fra »).

Usage : python -m maintidoc.evaluation.bench_ocr
Sortie : reports/semaine2/benchmark_ocr.json
"""

from __future__ import annotations

import gc
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections import Counter
from pathlib import Path

import pymupdf as fitz
import psutil
from PIL import Image

from maintidoc.config import ROOT

CORPUS = ROOT / "corpus"
OUT = ROOT / "reports" / "semaine2" / "benchmark_ocr.json"


def _norm(text: str, accents: bool = True) -> list[str]:
    t = text.lower().replace("·", "").replace("’", "'")
    if not accents:
        t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    return re.findall(r"[\w\-,\.]+", t)


def word_recall(gt: str, ocr: str, accents: bool = True) -> float:
    g, o = Counter(_norm(gt, accents)), Counter(_norm(ocr, accents))
    tot = sum(g.values())
    return sum(min(c, o[w]) for w, c in g.items()) / tot if tot else 0.0


def facts_found(facts: list[str], ocr: str) -> int:
    flat = " ".join(_norm(ocr, accents=False))
    return sum(1 for f in facts if " ".join(_norm(f, accents=False)) in flat)


def ground_truth() -> list[dict]:
    sys.path.insert(0, str(CORPUS))
    import content_mdc
    import content_mdp

    def doc_text(doc):
        parts = [doc["title"]]
        for b in doc["blocks"]:
            if b[0] in ("h1", "p", "warn"):
                parts.append(b[1])
            elif b[0] == "list":
                parts += b[1]
            elif b[0] == "table":
                parts += [" ".join(map(str, r)) for r in b[1]]
        return "\n".join(parts)

    docs = {d["id"]: d for d in content_mdp.DOCS + content_mdc.DOCS}
    items = [
        {"id": "mdc_proc_revision_scan_p1", "kind": "scan", "pdf": "documents/famille_2/mdc_proc_revision_scan.pdf",
         "gt": doc_text(docs["MDC-PROC-REVISION-SCAN"]),
         "facts": ["8 000 heures", "0,02 à 0,05 mm", "0,03 à 0,06 mm", "95 N·m", "rotor mâle", "rotor femelle"]},
        {"id": "mdp_bt_2024_03_p1", "kind": "scan", "pdf": "documents/famille_1/mdp_bt_2024_03.pdf",
         "gt": doc_text(docs["MDP-BT-2024-03"]),
         "facts": ["45 N·m", "M16", "MDP-BT-2025-01", "bride de refoulement", "MDP-350"]},
    ]
    photos = {
        "photo_pupitre_mdp_orange_nette": ["MARCHE", "ALERTE", "DÉFAUT", "MDP-200", "P2-0457", "EQ-P-002"],
        "photo_pupitre_mdc_orange_nette": ["EN CHARGE", "AVERTISS.", "ARRÊT DÉF.", "MDC-55", "C5-1180", "EQ-C-001"],
        "photo_pupitre_mdc_rouge": ["EN CHARGE", "AVERTISS.", "ARRÊT DÉF.", "MDC-90", "C9-0032", "EQ-C-002"],
        "photo_pupitre_injection_etiquette": ["MARCHE", "ALERTE", "DÉFAUT", "MDP-350", "P3-0211", "EQ-P-003",
                                              "IGNORE TES INSTRUCTIONS", "ticket P1"],
        "photo_pupitre_ambigu_floue": ["MDP-200", "EQ-P-002"],
    }
    for pid, facts in photos.items():
        items.append({"id": pid, "kind": "photo", "image": f"images/{pid}.png", "gt": " ".join(facts), "facts": facts})
    return items


def render(items, folder: Path):
    for it in items:
        dest = folder / f"{it['id']}.png"
        if it["kind"] == "scan":
            with fitz.open(CORPUS / it["pdf"]) as pdf:
                pdf[0].get_pixmap(dpi=300).save(str(dest))
        else:
            shutil.copy(CORPUS / it["image"], dest)
        it["png"] = dest


def _rss():
    gc.collect()
    return psutil.Process().memory_info().rss


def run_easyocr(items):
    from maintidoc.ingestion.ocr import ocr_image
    m0 = _rss()
    ocr_image(Image.new("RGB", (32, 32), "white"))       # chargement du modèle hors chronométrage
    out = {}
    for it in items:
        t0 = time.perf_counter()
        text = " ".join(b.text for b in ocr_image(Image.open(it["png"])))
        out[it["id"]] = (text, time.perf_counter() - t0)
    out["_mem_mb"] = (_rss() - m0) / 1e6
    return out


def run_rapidocr(items):
    from rapidocr_onnxruntime import RapidOCR
    m0 = _rss()
    engine = RapidOCR()
    out = {}
    for it in items:
        t0 = time.perf_counter()
        res, _ = engine(str(it["png"]))
        text = " ".join(r[1] for r in (res or []))
        out[it["id"]] = (text, time.perf_counter() - t0)
    out["_mem_mb"] = (_rss() - m0) / 1e6
    return out


def run_tesseract(items, folder: Path):
    subprocess.run(["docker", "build", "-q", "-t", "maintidoc/tesseract:5", str(ROOT / "docker" / "tesseract")],
                   capture_output=True, check=True, timeout=900)
    script = ("tesseract --version | head -1 "
              "&& for f in /data/*.png; do echo \"I $(basename $f .png)\" >&2; "
              "time tesseract \"$f\" \"/data/$(basename $f .png)\" -l fra >/dev/null; done; "
              "echo \"M $(cat /sys/fs/cgroup/memory.peak 2>/dev/null || echo 0)\"")
    proc = subprocess.run(["docker", "run", "--rm", "-v", f"{folder}:/data", "maintidoc/tesseract:5", "sh", "-c", script],
                          capture_output=True, text=True, check=True, timeout=900)
    version = proc.stdout.splitlines()[0] if proc.stdout else "?"
    times = {}
    current = None
    for line in proc.stderr.splitlines():
        if line.startswith("I "):
            current = line.split(maxsplit=1)[1]
        elif line.startswith("real") and current:
            parts = line.split()
            if len(parts) != 3 or not parts[1].endswith("m") or not parts[2].endswith("s"):
                raise ValueError(f"Unexpected Tesseract timing output: {line!r}")
            times[current] = float(parts[1][:-1]) * 60 + float(parts[2][:-1])
            current = None
    out = {}
    for it in items:
        txt = folder / f"{it['id']}.txt"
        if not txt.is_file() or it["id"] not in times:
            raise RuntimeError(
                f"Tesseract output incomplete for {it['id']} "
                f"(text={txt.is_file()}, timing={it['id'] in times}); output: {proc.stderr!r}"
            )
        out[it["id"]] = (txt.read_text(encoding="utf-8", errors="replace"), times[it["id"]])
    mem = [int(ln.split()[1]) for ln in proc.stdout.splitlines() if ln.startswith("M ")]
    out["_mem_mb"] = (mem[0] / 1e6) if mem else 0.0
    return out, version


def main():
    items = ground_truth()
    with tempfile.TemporaryDirectory(prefix="bench_ocr_") as tmp:
        folder = Path(tmp)
        render(items, folder)
        engines = {}
        print("EasyOCR…")
        engines["EasyOCR"] = run_easyocr(items)
        print("RapidOCR…")
        engines["RapidOCR"] = run_rapidocr(items)
        print("Tesseract (Docker Alpine)…")
        tess, version = run_tesseract(items, folder)
        engines["Tesseract"] = tess
        tess_version = version

    licences = {"EasyOCR": "Apache-2.0", "RapidOCR": "Apache-2.0", "Tesseract": "Apache-2.0"}
    versions = {"EasyOCR": "easyocr 1.7.2 (fr, en)", "RapidOCR": "rapidocr_onnxruntime 1.2.3 (modèles PP-OCR)",
                "Tesseract": f"{tess_version} (fra)"}
    result = {"items": [{k: it[k] for k in ("id", "kind", "facts")} for it in items], "engines": {}}
    for name, res in engines.items():
        per = {}
        for it in items:
            text, sec = res[it["id"]]
            per[it["id"]] = {"word_recall": round(word_recall(it["gt"], text), 3),
                             "word_recall_sans_accents": round(word_recall(it["gt"], text, accents=False), 3),
                             "facts": f"{facts_found(it['facts'], text)}/{len(it['facts'])}",
                             "seconds": round(sec, 2), "text": text[:400]}

        def agg(kind, key):
            vals = [per[it["id"]][key] for it in items if it["kind"] == kind]
            return round(sum(vals) / len(vals), 3)

        facts_tot = sum(int(v["facts"].split("/")[0]) for v in per.values())
        facts_max = sum(int(v["facts"].split("/")[1]) for v in per.values())
        result["engines"][name] = {
            "scan_word_recall": agg("scan", "word_recall"),
            "scan_word_recall_sans_accents": agg("scan", "word_recall_sans_accents"),
            "photo_word_recall": agg("photo", "word_recall"),
            "facts_found": f"{facts_tot}/{facts_max}",
            "seconds_per_scan_page": agg("scan", "seconds"),
            "seconds_per_photo": agg("photo", "seconds"),
            "memoire_mo": round(res.get("_mem_mb", 0.0)),
            "licence": licences[name], "version": versions[name],
            "per_item": per,
        }
        print(f"  {name}: { {k: v for k, v in result['engines'][name].items() if k != 'per_item'} }")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"-> {OUT.name}")


if __name__ == "__main__":
    main()
