"""Cliente de embeddings para endpoints compatíveis com OpenAI (Ollama, vLLM…)."""

from __future__ import annotations

import json
import os
import urllib.request

from .config import EMBED_KEY_ENV, EMBED_MODEL, EMBED_URL


class EmbedIndisponivel(Exception):
    pass


def _prefixo(texto: str, consulta: bool) -> str:
    # embeddinggemma foi treinado com prompts de tarefa; outros modelos recebem o texto puro.
    if "embeddinggemma" in EMBED_MODEL:
        return f"task: search result | query: {texto}" if consulta else f"title: none | text: {texto}"
    return texto


def embed(textos: list[str], consulta: bool = False, timeout: int = 120) -> list[list[float]]:
    if not textos:
        return []
    corpo = json.dumps({"model": EMBED_MODEL, "input": [_prefixo(t, consulta) for t in textos]}).encode()
    headers = {"Content-Type": "application/json"}
    if EMBED_KEY_ENV and os.environ.get(EMBED_KEY_ENV):
        headers["Authorization"] = f"Bearer {os.environ[EMBED_KEY_ENV]}"
    req = urllib.request.Request(f"{EMBED_URL.rstrip('/')}/embeddings", data=corpo, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            dados = json.load(r)["data"]
    except Exception as e:  # servidor fora do ar, modelo ausente…
        raise EmbedIndisponivel(f"{EMBED_URL} ({EMBED_MODEL}): {e}") from e
    return [d["embedding"] for d in sorted(dados, key=lambda d: d["index"])]
