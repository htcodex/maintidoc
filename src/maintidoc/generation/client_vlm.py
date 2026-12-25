"""Client du modèle vision-langage : API compatible OpenAI (serveur vLLM ou Transformers, sur GPU distant).

Le schéma Pydantic est envoyé au serveur (décodage contraint) ET revalidé ici : un serveur qui ignore la
contrainte ne peut pas faire passer une sortie non conforme.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
from dataclasses import dataclass, field

from langchain_core.exceptions import OutputParserException
from langchain_core.output_parsers import PydanticOutputParser
from PIL import Image


class ModeleIndisponible(Exception):
    """Serveur injoignable, délai dépassé ou erreur HTTP."""


class SortieNonConforme(Exception):
    """La sortie du modèle ne respecte pas le schéma."""


@dataclass
class ClientVLM:
    url: str = field(default_factory=lambda: os.environ.get("VLM_BASE_URL", ""))
    modele: str = field(default_factory=lambda: os.environ.get("VLM_MODEL", "Qwen/Qwen2.5-VL-7B-Instruct-AWQ"))
    cle: str = field(default_factory=lambda: os.environ.get("VLM_API_KEY", ""), repr=False)
    tokens: dict = field(default_factory=lambda: {"entree": 0, "sortie": 0})

    def generer(self, messages: list[dict], schema, delai_s: float, tokens_max: int):
        if not self.url:
            raise ModeleIndisponible("VLM_BASE_URL non défini")
        from openai import OpenAI, OpenAIError
        try:
            rep = OpenAI(base_url=self.url, api_key=self.cle or "aucune", max_retries=0).chat.completions.create(
                model=self.modele, messages=avec_schema(messages, schema), temperature=0, seed=0, max_tokens=tokens_max, timeout=delai_s,
                response_format={"type": "json_schema", "json_schema": {
                    "name": schema.__name__, "schema": schema.model_json_schema(), "strict": True}})
        except OpenAIError as exc:
            raise ModeleIndisponible(type(exc).__name__) from exc
        if rep.usage:
            self.tokens["entree"] += rep.usage.prompt_tokens
            self.tokens["sortie"] += rep.usage.completion_tokens
        return valider(rep.choices[0].message.content if rep.choices else "", schema)


def avec_schema(messages: list[dict], schema) -> list[dict]:
    """Décrit le schéma dans le message système : le décodage contraint garantit la forme, mais le modèle répond mieux
    s'il connaît les champs (recommandation de la documentation vLLM). Même texte pour les deux moteurs comparés."""
    consigne = "\nSchéma JSON à respecter :\n" + json.dumps(schema.model_json_schema(), ensure_ascii=False)
    return [{**m, "content": m["content"] + consigne} if m["role"] == "system" else m for m in messages]


def valider(texte: str | None, schema):
    try:
        return PydanticOutputParser(pydantic_object=schema).parse(texte or "")
    except (OutputParserException, ValueError) as exc:
        raise SortieNonConforme(schema.__name__) from exc


def image_data_url(octets: bytes, pixels_max: int) -> str:
    img = Image.open(io.BytesIO(octets)).convert("RGB")
    if img.width * img.height > pixels_max:
        f = (pixels_max / (img.width * img.height)) ** 0.5
        img = img.resize((max(1, int(img.width * f)), max(1, int(img.height * f))))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def nettete(octets: bytes) -> float:
    """Variance du laplacien (image ramenée à 512 px) : faible = floue. Contrôle du code, avant le modèle."""
    import numpy as np
    img = Image.open(io.BytesIO(octets)).convert("L")
    img.thumbnail((512, 512))
    a = np.asarray(img, dtype=np.float32)
    lap = a[1:-1, :-2] + a[1:-1, 2:] + a[:-2, 1:-1] + a[2:, 1:-1] - 4 * a[1:-1, 1:-1]
    return float(lap.var())


def normaliser_repere(texte: str | None) -> str | None:
    """EQ-P-002, « EQ P 002 », « eq-p-002 » -> EQ-P-002 ; None si le format n'est pas reconnu."""
    m = re.search(r"EQ[\s\-]*([PC])[\s\-]*(\d{3})", (texte or "").upper())
    return f"EQ-{m[1]}-{m[2]}" if m else None
