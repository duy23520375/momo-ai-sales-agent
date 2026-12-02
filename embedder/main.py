import os
import threading
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer

MODEL_NAME = os.getenv("MODEL_NAME", "intfloat/multilingual-e5-small")
# Các model họ e5 yêu cầu tiền tố query:/passage:; đặt rỗng "" nếu dùng model khác.
QUERY_PREFIX = os.getenv("QUERY_PREFIX", "query: ")
PASSAGE_PREFIX = os.getenv("PASSAGE_PREFIX", "passage: ")
MAX_BATCH = 64

app = FastAPI(title="Self-hosted 384d Embedder")
_model = SentenceTransformer(MODEL_NAME)
_dim = _model.get_sentence_embedding_dimension() or 384
_lock = threading.Lock()


class EmbedRequest(BaseModel):
    texts: list[str] = Field(..., min_length=1)
    kind: Literal["query", "passage"] = "passage"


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
    prefix = QUERY_PREFIX if req.kind == "query" else PASSAGE_PREFIX
    inputs = [f"{prefix}{t}" for t in req.texts]
    with _lock:
        vectors = _model.encode(
            inputs,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
    return EmbedResponse(vectors=[vec.tolist() for vec in vectors], dim=int(_dim))
