"""Produit les 3 captures d'écran du livrable 2 (recherche texte, recherche avec photo, accès refusé).

Démarre l'API (uvicorn) et la page Streamlit, ouvre les pages avec Microsoft Edge piloté par Playwright,
puis arrête les serveurs. Prérequis : index construit (scripts/ingest.py), services Docker démarrés.
Usage : python scripts/captures.py [--out eval/captures]
"""

import argparse
import os
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
UI = "http://127.0.0.1:8501"
CAPTURES = [
    ("recherche_texte.png", {"user": "u_tech_p01", "q": "Quel couple de serrage appliquer aux boulons de bride de refoulement M16 ?",
                              "auto": "1"}, "résultats pour"),
    ("recherche_photo.png", {"user": "u_tech_p01", "q": "Que signifie ce voyant orange ?",
                              "photo": "photo_pupitre_mdp_orange_nette", "auto": "1"}, "résultats pour"),
    ("acces_refuse.png", {"user": "u_tech_c01", "q": "Contrat de maintenance : prix de la révision 8 000 h",
                           "open": "trans_contrat_maint/page_1", "auto": "1"}, "Accès refusé"),
]


def wait(url, timeout=600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if requests.get(url, timeout=5).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    raise TimeoutError(url)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "eval" / "captures"))
    ap.add_argument("--api-port", type=int, default=8000)
    args = ap.parse_args()
    out = Path(args.out)
    api = f"http://127.0.0.1:{args.api_port}"
    out.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1", "MAINTIDOC_API_URL": api}
    procs = [
        subprocess.Popen([sys.executable, "-m", "uvicorn", "maintidoc.api.app:app", "--port", str(args.api_port)],
                         cwd=ROOT, env=env),
        subprocess.Popen([sys.executable, "-m", "streamlit", "run", "app/streamlit_recherche.py", "--server.headless",
                          "true", "--server.port", "8501", "--browser.gatherUsageStats", "false"], cwd=ROOT, env=env),
    ]
    try:
        wait(api + "/health")
        # premier appel : charge les modèles avant les captures
        requests.post(api + "/search", headers={"X-Utilisateur": "u_resp_01"}, data={"question": "voyant"}, timeout=600)
        wait(UI)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 1100}, device_scale_factor=1)
            for name, params, marker in CAPTURES:
                page.goto(UI + "/?" + urllib.parse.urlencode(params))
                page.get_by_text(marker).first.wait_for(timeout=180_000)
                time.sleep(3)   # laisse charger les miniatures
                page.screenshot(path=str(out / name), full_page=True)
                print("capture :", name)
            browser.close()
    finally:
        for pr in procs:
            pr.terminate()
        for pr in procs:
            try:
                pr.wait(timeout=20)
            except subprocess.TimeoutExpired:
                pr.kill()


if __name__ == "__main__":
    main()
