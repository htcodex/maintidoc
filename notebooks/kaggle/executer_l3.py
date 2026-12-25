"""Exécution du livrable 3 sur Kaggle (GPU T4), sans rien exposer sur Internet.

Même déroulé que L3_execution_gpu.ipynb : tests, évaluation des 15 scénarios avec vLLM, captures et vidéo, puis
configuration Transformers du benchmark. Les résultats sont copiés dans /kaggle/working après chaque étape.
Envoi : voir scripts/lancer_kaggle.py
"""

import os
import secrets
import shutil
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

REF, RAPIDE = "main", False       # RAPIDE : évaluation vLLM seule (mise au point)
T, SORTIE = Path("/tmp/mt"), Path("/kaggle/working")
DEPOT, PY, VLLM = T / "maintidoc", str(T / "venv/bin/python"), str(T / "venv-vllm/bin/vllm")
MODELE = "Qwen/Qwen2.5-VL-7B-Instruct-AWQ"
RESULTATS = ["eval/resultats_scenarios.csv", "eval/resultats_scenarios.json", "eval/sorties", "eval/captures_l3",
             "eval/video/L3_MaintiDoc_demo.mp4", "eval/benchmark_outils.csv", "reports/semaine4"]
bilan, procs = [], {}
os.environ["CUDA_VISIBLE_DEVICES"] = "0"      # un seul T4, comme dans Colab


def sh(cmd: str, **kw):
    print(f"\n$ {cmd}", flush=True)
    subprocess.run(cmd, shell=True, check=True, executable="/bin/bash", **kw)


def lancer(nom: str, cmd: list, url: str, delai: int, env: dict):
    journal = SORTIE / f"journal_{nom}.txt"
    procs[nom] = subprocess.Popen(cmd, cwd=DEPOT, env=env, stdout=open(journal, "w"), stderr=subprocess.STDOUT)
    t0 = time.time()
    while time.time() - t0 < delai and procs[nom].poll() is None:
        try:
            urllib.request.urlopen(url, timeout=3)
            break
        except urllib.error.HTTPError:
            break
        except Exception:
            time.sleep(3)
    else:
        print(journal.read_text()[-5000:], flush=True)
        raise RuntimeError(f"{nom} n'a pas démarré")
    print(f"{nom} prêt en {time.time() - t0:.0f} s", flush=True)


def arreter(*noms):
    for n in noms:
        p = procs.pop(n, None)
        if p:
            p.terminate()
            try:
                p.wait(timeout=40)
            except subprocess.TimeoutExpired:
                p.kill()


def sauver():
    for r in RESULTATS:
        src, dst = DEPOT / r, SORTIE / "resultats" / r
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        elif src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def etape(nom: str, fn, bloquante: bool = False):
    print(f"\n{'=' * 20} {nom}", flush=True)
    t0 = time.time()
    try:
        fn()
        bilan.append((nom, "ok", time.time() - t0))
    except Exception:
        traceback.print_exc()
        bilan.append((nom, "ÉCHEC", time.time() - t0))
        if bloquante:
            raise SystemExit(1)
    finally:
        sauver()
        print("BILAN", [(n, e, round(d)) for n, e, d in bilan], flush=True)


def installer():
    T.mkdir(exist_ok=True)
    sh("nvidia-smi; df -h /tmp /kaggle/working | cat; free -g")
    sh(f"git clone -q --branch {REF} https://github.com/htcodex/maintidoc.git {DEPOT}")
    sh("git log -1 --format='commit évalué : %h %s'", cwd=DEPOT)
    sh(f"{sys.executable} -m pip install -q uv")
    uv = f"{sys.executable} -m uv"
    sh(f"{uv} venv -q --clear --python 3.12 {T}/venv-vllm && {uv} pip install -q --python {T}/venv-vllm/bin/python vllm==0.36.0")
    sh(f"{uv} venv -q --clear --python 3.13 {T}/venv")
    sh(f"grep -v -E '^(torch|torchvision)==|extra-index-url' requirements.txt > {T}/req.txt", cwd=DEPOT)
    sh(f"{uv} pip install -q --python {PY} torch==$(grep -oP '^torch==\\K[0-9.]+' requirements.txt) "
       "torchvision==$(grep -oP '^torchvision==\\K[0-9.]+' requirements.txt)", cwd=DEPOT)
    sh(f"{uv} pip install -q --python {PY} -r {T}/req.txt bitsandbytes accelerate mlflow==3.18.0")
    sh(f"{PY} -c \"import torch; print('torch', torch.__version__, 'GPU', torch.cuda.is_available())\"")


ENV = {**os.environ, "PYTHONPATH": str(DEPOT / "src"), "PYTHONUTF8": "1", "QDRANT_URL": "", "DATABASE_URL": "",
       "S3_ENDPOINT": "", "MLFLOW_TRACKING_URI": f"sqlite:///{T}/mlflow.db",
       "APPROVAL_HMAC_SECRET": secrets.token_hex(32), "MCP_IDENTITY_SECRET": secrets.token_hex(32),
       "VLM_BASE_URL": "http://127.0.0.1:8001/v1", "VLM_MODEL": MODELE, "VLM_API_KEY": "",
       "MCP_URL": "http://127.0.0.1:8100/mcp"}


def py(*args):
    print("\n$ python", *[str(a)[:120] for a in args], flush=True)
    subprocess.run([PY, *args], cwd=DEPOT, env=ENV, check=True)


def ingestion():
    py("scripts/ingest.py", "--corpus", "corpus/")
    lancer("mcp", [PY, "-m", "maintidoc.mcp_server.server"], "http://127.0.0.1:8100/mcp", 90, ENV)


def modele():
    lancer("vllm", [VLLM, "serve", MODELE, "--port", "8001", "--dtype", "half", "--max-model-len", "12288",
                    "--gpu-memory-utilization", "0.80", "--max-num-seqs", "2", "--limit-mm-per-prompt", '{"image": 3}'],
           "http://127.0.0.1:8001/v1/models", 1500, {**os.environ, "PATH": f"{T}/venv-vllm/bin:{os.environ['PATH']}"})
    py("-c", """
from pathlib import Path
from maintidoc.generation.client_vlm import ClientVLM, image_data_url
from maintidoc.generation.prompts import charger_prompts
from maintidoc.schemas import AnalyseVisuelle
img = image_data_url(Path("corpus/images/photo_pupitre_mdp_orange_nette.png").read_bytes(), 1000000)
r = ClientVLM().generer(charger_prompts()["visual_analysis"].messages(images=[img]), AnalyseVisuelle, 180, 400)
print("LECTURE PHOTO", r)
""")


def demonstration():
    sh(f"{T}/venv/bin/playwright install --with-deps chromium > {T}/playwright.log 2>&1 || (tail -20 {T}/playwright.log; exit 1)")
    lancer("api", [PY, "-m", "uvicorn", "maintidoc.api.app:app", "--port", "8000"], "http://127.0.0.1:8000/health", 120, ENV)
    lancer("ui", [PY, "-m", "streamlit", "run", "src/maintidoc/interface/app.py", "--server.headless", "true",
                  "--server.port", "8501"], "http://127.0.0.1:8501", 90, ENV)
    sh("curl -s -o /dev/null -w 'préchauffage %{http_code}\\n' -H 'X-Utilisateur: u_resp_01' -F question=voyant "
       "http://127.0.0.1:8000/search")
    py("scripts/demo.py")
    sh("ffmpeg -y -loglevel error -i eval/video/demo.webm -c:v libx264 -crf 26 -pix_fmt yuv420p "
       "eval/video/L3_MaintiDoc_demo.mp4 && echo -n 'durée vidéo (s) : ' && ffprobe -v error -show_entries "
       "format=duration -of default=nk=1:nw=1 eval/video/L3_MaintiDoc_demo.mp4", cwd=DEPOT)


def transformers():
    arreter("ui", "api", "vllm")
    time.sleep(10)
    sh("nvidia-smi --query-gpu=index,memory.used --format=csv")
    py("-m", "maintidoc.evaluation.bench_inference", "--config", "transformers")


etape("installation", installer, bloquante=True)
etape("ingestion et serveur MCP", ingestion, bloquante=True)
if not RAPIDE:
    etape("tests automatiques", lambda: py("-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/"))
etape("modèle vLLM", modele, bloquante=True)
etape("évaluation vLLM (15 scénarios)", lambda: py("-m", "maintidoc.evaluation.bench_inference", "--config", "vllm"))
if not RAPIDE:
    etape("captures et vidéo", demonstration)
    etape("évaluation Transformers", transformers)
arreter(*list(procs))
