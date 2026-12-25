"""Seconde configuration d'inférence du benchmark : Transformers + quantification NF4 (bitsandbytes), dans le processus.

Même interface que ClientVLM. Transformers ne contraint pas le décodage : le schéma est ajouté au prompt et la
sortie est validée ensuite. Cette différence fait partie de ce que le benchmark mesure.
"""

from __future__ import annotations

import base64
import io
import json
import time

from PIL import Image

from maintidoc.generation.client_vlm import ModeleIndisponible, valider


class ClientTransformers:
    def __init__(self, modele: str = "Qwen/Qwen2.5-VL-7B-Instruct"):
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig
        self.torch, self.modele = torch, f"{modele} (Transformers, NF4)"
        self.proc = AutoProcessor.from_pretrained(modele, max_pixels=1280 * 28 * 28)
        self.reseau = AutoModelForImageTextToText.from_pretrained(
            modele, device_map={"": 0}, dtype=torch.float16, quantization_config=BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16))

    def generer(self, messages: list[dict], schema, delai_s: float, tokens_max: int):
        images, conv = [], []
        consigne = "\nSchéma JSON à respecter :\n" + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        for m in messages:
            if m["role"] == "system":
                conv.append({"role": "system", "content": [{"type": "text", "text": m["content"] + consigne}]})
                continue
            parties = []
            for p in m["content"]:
                if p["type"] == "image_url":
                    octets = base64.b64decode(p["image_url"]["url"].split(",", 1)[1])
                    images.append(Image.open(io.BytesIO(octets)).convert("RGB"))
                    parties.append({"type": "image"})
                else:
                    parties.append(p)
            conv.append({"role": m["role"], "content": parties})
        texte = self.proc.apply_chat_template(conv, tokenize=False, add_generation_prompt=True)
        entree = self.proc(text=[texte], images=images or None, return_tensors="pt").to(0)
        t0 = time.perf_counter()
        with self.torch.inference_mode():
            sortie = self.reseau.generate(**entree, max_new_tokens=tokens_max, do_sample=False, max_time=delai_s)
        if time.perf_counter() - t0 >= delai_s:
            raise ModeleIndisponible("delai")
        nouveau = sortie[0][entree["input_ids"].shape[1]:]
        return valider(self.proc.decode(nouveau, skip_special_tokens=True), schema)
