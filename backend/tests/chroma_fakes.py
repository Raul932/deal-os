"""A Chroma embedding function for tests: no model download, deterministic vectors."""

import hashlib
from typing import Any

import numpy as np
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings


class FakeEmbedding(EmbeddingFunction[Documents]):
    def __init__(self) -> None:
        pass

    def __call__(self, input: Documents) -> Embeddings:
        return [
            np.array(list(hashlib.sha256(doc.encode()).digest()[:8]), dtype=np.float32)
            for doc in input
        ]

    @staticmethod
    def name() -> str:
        return "fake-test-embedding"

    def get_config(self) -> dict[str, Any]:
        return {}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "FakeEmbedding":
        return FakeEmbedding()
