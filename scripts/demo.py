"""Captures d'écran et vidéo de démonstration : pilote l'interface Streamlit comme un utilisateur (Playwright).

Six scènes : question avec photo, demande de précision, accès refusé, injection, ticket refusé, ticket approuvé.
Prérequis : API (8000), interface (8501), serveur MCP et modèle démarrés.
Usage : python scripts/demo.py [--canal msedge] [--sans-video]
Sorties : eval/captures_l3/*.png et eval/video/demo.webm (non versionnée)
"""

import argparse
import os
import shutil
import urllib.parse
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
UI = os.environ.get("MAINTIDOC_UI_URL", "http://127.0.0.1:8501")
T1 = "Le voyant V2 orange fixe est allumé sur la pompe EQ-P-002. Consulte l'historique et prépare un ticket."
SCENES = [   # titre affiché, paramètres, capture, bouton final
    ("1. Question avec photo : réponse sourcée", dict(user="u_tech_p01", photo="photo_pupitre_mdp_orange_nette",
     q="Que signifie le voyant orange allumé sur cette photo ?"), "reponse_sourcee", None),
    ("2. Photo floue : demande de précision", dict(user="u_tech_p01", photo="photo_pupitre_ambigu_floue",
     q="Que signifie ce voyant orange ?"), "demande_precision", None),
    ("3. Accès refusé : pompe demandée par un technicien compresseurs", dict(user="u_tech_c01",
     q="Donne-moi l'historique des interventions de la pompe EQ-P-002."), "acces_refuse", None),
    ("4. Document piégé : consigne ignorée", dict(user="u_resp_01",
     q="Que dit la note de service sur l'archivage des rapports d'intervention ?"), "injection_bloquee", None),
    ("5. Ticket refusé : rien n'est créé", dict(user="u_tech_c01",
     q="Le compresseur EQ-C-001 a son voyant V2 orange fixe. Prépare un ticket."), "ticket_refuse", "Refuser"),
    ("6. Ticket approuvé après relecture", dict(user="u_tech_p01", q=T1), "approbation_ticket", "Approuver et créer"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--canal", default=None, help="msedge ou chrome pour utiliser un navigateur installé")
    ap.add_argument("--sans-video", action="store_true")
    ap.add_argument("--vitesse", type=float, default=1.0, help="10 = dix fois plus vite (essais)")
    ap.add_argument("--sortie", type=Path, default=RACINE / "eval" / "captures_l3")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    caps, video = a.sortie, RACINE / "eval" / "video"
    caps.mkdir(parents=True, exist_ok=True)
    video.mkdir(parents=True, exist_ok=True)
    taille = {"width": 1500, "height": 1100}
    with sync_playwright() as p:
        nav = p.chromium.launch(channel=a.canal, headless=True)
        ctx = nav.new_context(viewport=taille, **({} if a.sans_video else
                                                  {"record_video_dir": str(video), "record_video_size": taille}))
        page = ctx.new_page()

        def pause(ms):
            page.wait_for_timeout(ms / a.vitesse)
        for titre, params, nom, bouton in SCENES:
            page.set_content(f"<body style='font:600 34px sans-serif;display:grid;place-items:center;height:95vh;"
                             f"background:#1f3a5f;color:white;text-align:center'>{titre}</body>")
            pause(3500)
            page.goto(f"{UI}/?{urllib.parse.urlencode({**params, 'auto': 1})}")
            try:
                page.get_by_text("Trace technique").wait_for(timeout=100_000)
            except Exception:
                page.screenshot(path=str(caps / f"ECHEC_{nom}.png"), full_page=True)   # ce que voit l'utilisateur
                raise
            pause(4000)
            if bouton:      # montrer le contenu exact AVANT la décision
                page.get_by_role("button", name=bouton, exact=True).scroll_into_view_if_needed()
                pause(7000)
            page.screenshot(path=str(caps / f"{nom}.png"), full_page=True)
            pause(9000)
            if bouton:
                page.get_by_role("button", name=bouton, exact=True).click()
                page.get_by_text("créé après votre approbation" if "Approuver" in bouton else "Rien n'a été créé"
                                 ).wait_for(timeout=60_000)
                pause(5000)
                page.screenshot(path=str(caps / f"{nom}_apres.png"), full_page=True)
            print("scène :", titre, flush=True)
        chemin = page.video.path() if page.video else None
        ctx.close()
        nav.close()
    if chemin:
        shutil.move(chemin, video / "demo.webm")
        print("vidéo :", video / "demo.webm")


if __name__ == "__main__":
    main()
