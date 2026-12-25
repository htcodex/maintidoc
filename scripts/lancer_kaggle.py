"""Lance notebooks/kaggle/executer_l3.py sur Kaggle (GPU T4, notebook privé) avec le compte configuré localement.

Prérequis : pip install kaggle ; jeton dans ~/.kaggle/access_token (jamais dans le dépôt).
Usage : python scripts/lancer_kaggle.py [--rapide]
"""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
KAGGLE = Path(sys.executable).with_name("kaggle.exe" if sys.platform == "win32" else "kaggle")


def main():
    vue = subprocess.run([str(KAGGLE), "config", "view"], capture_output=True, text=True, check=True).stdout
    compte = re.search(r"username:\s*(\S+)", vue)[1]
    nom = "maintidoc-l3-essai" if "--rapide" in sys.argv else "maintidoc-l3"
    with tempfile.TemporaryDirectory() as d:
        code = (RACINE / "notebooks" / "kaggle" / "executer_l3.py").read_text(encoding="utf-8")
        if "--rapide" in sys.argv:
            code = code.replace('"main", False', '"main", True')
        (Path(d) / "executer_l3.py").write_text(code, encoding="utf-8")
        (Path(d) / "kernel-metadata.json").write_text(json.dumps({
            "id": f"{compte}/{nom}", "title": nom, "code_file": "executer_l3.py",
            "language": "python", "kernel_type": "script", "is_private": True, "enable_gpu": True,
            "enable_internet": True, "dataset_sources": [], "competition_sources": [], "kernel_sources": [],
            "model_sources": []}), encoding="utf-8")
        subprocess.run([str(KAGGLE), "kernels", "push", "-p", d, "--accelerator", "NvidiaTeslaT4", "-t", "14400"], check=True)


if __name__ == "__main__":
    main()
