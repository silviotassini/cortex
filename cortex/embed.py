"""Cliente de embeddings para endpoints compatíveis com OpenAI (Ollama, vLLM, NIM…)."""

from __future__ import annotations

import json
import os
import re
import ssl
import urllib.error
import urllib.request

from .config import EMBED_CA, EMBED_KEY_ENV, EMBED_MODEL, EMBED_URL

_SSL = ssl.create_default_context(cafile=EMBED_CA) if EMBED_CA else None


class EmbedIndisponivel(Exception):
    pass


def resumo_http(e: urllib.error.HTTPError) -> str:
    """'HTTP 401 Authorization Required' em vez da página HTML inteira do proxy."""
    corpo = e.read(2000).decode(errors="replace")
    try:
        erro = json.loads(corpo)
        erro = erro.get("error", erro) if isinstance(erro, dict) else erro
        msg = erro.get("message") if isinstance(erro, dict) else str(erro)
    except ValueError:
        m = re.search(r"<title>(.*?)</title>", corpo, re.S | re.I)
        msg = m.group(1) if m else re.sub(r"<[^>]+>", " ", corpo)
    msg = " ".join(str(msg or "").split())
    msg = msg.removeprefix(str(e.code)).strip()[:160]  # "401 Authorization Required" → sem repetir o código
    return f"HTTP {e.code} {msg}".strip()


def _prefixo(texto: str, consulta: bool) -> str:
    # embeddinggemma foi treinado com prompts de tarefa; outros modelos recebem o texto puro.
    if "embeddinggemma" in EMBED_MODEL:
        return f"task: search result | query: {texto}" if consulta else f"title: none | text: {texto}"
    return texto


def _extras(consulta: bool) -> dict:
    # Nemotron Embed (NIM): distingue pergunta (query) de trecho indexado (passage).
    if "nemotron" in EMBED_MODEL.lower():
        return {"input_type": "query" if consulta else "passage", "modality": "text",
                "embedding_type": "float", "encoding_format": "float"}
    return {}


def embed(textos: list[str], consulta: bool = False, timeout: int = 120) -> list[list[float]]:
    if not textos:
        return []
    corpo = json.dumps({"model": EMBED_MODEL, "input": [_prefixo(t, consulta) for t in textos],
                        **_extras(consulta)}).encode()
    headers = {"Content-Type": "application/json"}
    if EMBED_KEY_ENV and os.environ.get(EMBED_KEY_ENV):
        headers["Authorization"] = f"Bearer {os.environ[EMBED_KEY_ENV]}"
    req = urllib.request.Request(f"{EMBED_URL.rstrip('/')}/embeddings", data=corpo, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as r:
            dados = json.load(r)["data"]
    except urllib.error.HTTPError as e:
        raise EmbedIndisponivel(f"{EMBED_URL} ({EMBED_MODEL}): {resumo_http(e)}") from e
    except Exception as e:  # servidor fora do ar, modelo ausente, certificado…
        raise EmbedIndisponivel(f"{EMBED_URL} ({EMBED_MODEL}): {e}") from e
    return [d["embedding"] for d in sorted(dados, key=lambda d: d["index"])]
