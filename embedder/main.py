import os
import threading

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer

MODEL_NAME = os.getenv("MODEL_NAME", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
MAX_BATCH = 64

app = FastAPI(title="Self-hosted 384d Embedder")
_model = SentenceTransformer(MODEL_NAME)
_dim = _model.get_sentence_embedding_dimension() or 384
_lock = threading.Lock()


class EmbedRequest(BaseModel):
    texts: list[str] = Field(..., min_length=1)


class EmbedResponse(BaseModel):
    vectors: list[list[float]]
    dim: int


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "dim": int(_dim), "model": MODEL_NAME}


@app.post("/embed", response_model=EmbedResponse)
def embed(req: EmbedRequest) -> EmbedResponse:
    if len(req.texts) > MAX_BATCH:
        raise HTTPException(
            status_code=413,
            detail=f"Batch size {len(req.texts)} exceeds maximum allowed ({MAX_BATCH}).",
        )
    with _lock:
        vectors = _model.encode(
            req.texts,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
    return EmbedResponse(vectors=[vec.tolist() for vec in vectors], dim=int(_dim))
