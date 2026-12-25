"""Point d'entrée du conteneur API : construit l'index au premier démarrage, puis lance FastAPI."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def index_present() -> bool:
    from maintidoc.config import get_settings
    from maintidoc.indexation import index as idx
    from maintidoc.indexation.stockage import open_metadata_store
    s = get_settings()
    client = idx.open_client(s)
    try:
        return (client.collection_exists(idx.TEXT_COLLECTION) and client.collection_exists(idx.IMAGE_COLLECTION)
                and client.count(idx.TEXT_COLLECTION).count > 0 and bool(open_metadata_store(s).all_elements()))
    finally:
        client.close()


if __name__ == "__main__":
    if not index_present():
        print("Index absent : ingestion du corpus (plusieurs minutes sur CPU)…", flush=True)
        from maintidoc.ingestion.pipeline import build_index
        build_index()
    import uvicorn
    from maintidoc.api.app import app
    app.state.precharger()
    uvicorn.run(app, host="0.0.0.0", port=8000)
