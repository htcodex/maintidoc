"""Benchmark de l'encodeur texte-image (outil non fixé : « encodeur multilingue compatible CLIP »).

Candidats :
  A. CLIP ViT-B/32 (images) + clip-ViT-B-32-multilingual-v1 (requêtes FR, distillé de CLIP)
  B. SigLIP base multilingue (google/siglip-base-patch16-256-multilingual)
Corpus : les éléments visuels indexés (pages, figures ; les photos sont exclues des cibles).
Tâches :
  1. texte -> image : 13 requêtes en français, une par figure du corpus (reformulées, pas la légende) ;
     pertinent = la figure ou la page qui la contient.
  2. photo -> image : les 5 photos de pupitre ; pertinent = le pupitre de la bonne famille (manuel
     d'utilisation p.1). On mesure aussi si la bonne famille passe devant l'autre (négatif difficile).
Mesures : Recall@5, MRR@10, temps d'encodage, mémoire du processus.

Usage : python -m maintidoc.evaluation.bench_image_encoders
Sortie : reports/semaine2/benchmark_image_encoders.json
"""

from __future__ import annotations

import gc
import io
import json
import time

import numpy as np
import psutil
from PIL import Image

from maintidoc.config import ROOT, get_settings
from maintidoc.indexation.stockage import open_asset_store, open_metadata_store

OUT = ROOT / "reports" / "semaine2" / "benchmark_image_encoders.json"

TEXT_QUERIES = [
    ("disposition des voyants et boutons sur le panneau de la pompe", "mdp_man_util", 1),
    ("panneau de commande du compresseur avec afficheur de codes", "mdc_man_util", 1),
    ("courbe des seuils de température du palier de pompe", "mdp_man_maint", 1),
    ("seuils de température de l'huile du compresseur, arrêt à 115 degrés", "mdc_man_maint", 1),
    ("installation hydraulique de la pompe avec vannes et capteurs", "mdp_sch_hydr", 1),
    ("circuit d'air et d'huile du compresseur à vis", "mdc_sch_pneu", 1),
    ("schéma de l'armoire électrique de la pompe, contacteur et relais thermique", "mdp_sch_elec", 1),
    ("schéma électrique du compresseur, démarrage étoile-triangle", "mdc_sch_elec", 1),
    ("pièces de la pompe : roue, garniture, roulements", "mdp_pieces", 1),
    ("pièces du compresseur : filtre à air, séparateur, courroie", "mdc_pieces", 1),
    ("niveaux de vibration acceptables pour la pompe", "mdp_note_vibrations", 1),
    ("équipements de protection individuelle", "trans_sec_epi", 1),
    ("glossaire des termes de maintenance", "trans_glossaire", 1),
]
PHOTO_QUERIES = [
    ("photo_pupitre_mdp_orange_nette", "mdp_man_util", "mdc_man_util"),
    ("photo_pupitre_mdc_orange_nette", "mdc_man_util", "mdp_man_util"),
    ("photo_pupitre_mdc_rouge", "mdc_man_util", "mdp_man_util"),
    ("photo_pupitre_injection_etiquette", "mdp_man_util", "mdc_man_util"),
    ("photo_pupitre_ambigu_floue", "mdp_man_util", "mdc_man_util"),
]


class ClipST:
    name = "CLIP ViT-B/32 + clip-ViT-B-32-multilingual-v1"
    licence = "MIT (CLIP OpenAI) + Apache-2.0 (encodeur texte multilingue)"

    def __init__(self, s):
        from sentence_transformers import SentenceTransformer
        self.img = SentenceTransformer(s.image_model, device="cpu")
        self.txt = SentenceTransformer(s.image_text_model, device="cpu")

    def images(self, imgs):
        return self.img.encode(imgs, batch_size=8, normalize_embeddings=True, convert_to_numpy=True)

    def texts(self, texts):
        return self.txt.encode(texts, normalize_embeddings=True, convert_to_numpy=True)


class Siglip:
    name = "SigLIP base multilingue (google/siglip-base-patch16-256-multilingual)"
    repo = "google/siglip-base-patch16-256-multilingual"
    licence = "Apache-2.0"

    def __init__(self, s):
        import torch
        from transformers import AutoModel, AutoProcessor
        self.torch = torch
        self.model = AutoModel.from_pretrained(self.repo).eval()
        self.proc = AutoProcessor.from_pretrained(self.repo)

    def _norm(self, x):
        if not isinstance(x, self.torch.Tensor):
            x = getattr(x, "pooler_output", None)
        if not isinstance(x, self.torch.Tensor):
            raise TypeError("SigLIP feature extraction did not return a tensor or pooled output")
        x = x.detach().cpu().numpy()
        return x / np.linalg.norm(x, axis=1, keepdims=True)

    def images(self, imgs):
        out = []
        with self.torch.inference_mode():
            for i in range(0, len(imgs), 8):
                inp = self.proc(images=imgs[i:i + 8], return_tensors="pt")
                out.append(self._norm(self.model.get_image_features(**inp)))
        return np.concatenate(out)

    def texts(self, texts):
        with self.torch.inference_mode():
            inp = self.proc(text=texts, padding="max_length", max_length=64, truncation=True, return_tensors="pt")
            return self._norm(self.model.get_text_features(**inp))


def evaluate(enc_cls, targets, s):
    proc = psutil.Process()
    gc.collect()
    rss0 = proc.memory_info().rss
    t0 = time.perf_counter()
    enc = enc_cls(s)
    t_load = time.perf_counter() - t0
    asset_store = open_asset_store(s)
    imgs = [Image.open(io.BytesIO(asset_store.read(e.image_path))).convert("RGB") for e in targets]
    t0 = time.perf_counter()
    M = enc.images(imgs)
    t_img = (time.perf_counter() - t0) / len(imgs)

    def ranks(q, ok):
        order = np.argsort(-(M @ q))
        for r, i in enumerate(order[:10], 1):
            if ok(targets[i]):
                return r
        return None

    t0 = time.perf_counter()
    Q = enc.texts([q for q, _, _ in TEXT_QUERIES])
    t_txt = (time.perf_counter() - t0) / len(TEXT_QUERIES)
    text_r = [ranks(Q[i], lambda e, d=d, p=p: e.document_id == d and e.page == p) for i, (_, d, p) in enumerate(TEXT_QUERIES)]

    P = enc.images([Image.open(s.corpus_dir / "images" / f"{pid}.png").convert("RGB") for pid, _, _ in PHOTO_QUERIES])
    photo_r, family_ok = [], 0
    for i, (_, good, bad) in enumerate(PHOTO_QUERIES):
        photo_r.append(ranks(P[i], lambda e, g=good: e.document_id == g and e.page == 1))
        sims = M @ P[i]
        best = {d: max(sims[j] for j, e in enumerate(targets) if e.document_id == d and e.page == 1) for d in (good, bad)}
        family_ok += best[good] > best[bad]
    rss = proc.memory_info().rss

    def summary(rs):
        return {"recall@5": round(sum(1 for r in rs if r and r <= 5) / len(rs), 3),
                "mrr@10": round(sum(1 / r for r in rs if r) / len(rs), 3), "rangs": rs}

    res = {"texte_vers_image": summary(text_r), "photo_vers_image": summary(photo_r),
           "photo_bonne_famille_devant": f"{family_ok}/{len(PHOTO_QUERIES)}",
           "figures_trouvees_top5": f"{sum(1 for r in text_r if r and r <= 5)}/{len(text_r)}",
           "licence": enc.licence, "encodage_corpus_s": round(t_img * len(imgs), 1),
           "chargement_s": round(t_load, 1), "s_par_image": round(t_img, 3), "s_par_requete_texte": round(t_txt, 3),
           "memoire_processus_mo": round((rss - rss0) / 1e6)}
    del enc
    gc.collect()
    return res


def main():
    s = get_settings()
    store = open_metadata_store(s)
    targets = [e for e in store.all_elements() if e.element_type in ("figure", "page") and e.image_path]
    result = {"cibles": len(targets), "requetes_texte": len(TEXT_QUERIES), "requetes_photo": len(PHOTO_QUERIES),
              "encodeurs": {}}
    for cls in (ClipST, Siglip):
        print(f"{cls.name}…")
        result["encodeurs"][cls.name] = r = evaluate(cls, targets, s)
        print(f"  {r}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"-> {OUT.name}")


if __name__ == "__main__":
    main()
