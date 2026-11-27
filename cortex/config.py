"""Configuração do cortex (variáveis de ambiente com padrões para esta máquina)."""

from __future__ import annotations

import os
from pathlib import Path

from .vault import VAULT  # noqa: F401  (CORTEX_VAULT)

DADOS = Path(os.environ.get("CORTEX_DADOS", Path.home() / ".local/share/cortex"))
DB_PATH = Path(os.environ.get("CORTEX_DB", DADOS / "cerebro.db"))

# Embeddings: qualquer endpoint compatível com OpenAI (/v1/embeddings).
# Padrão: Ollama local. Para usar outro servidor, defina CORTEX_EMBED_URL,
# CORTEX_EMBED_MODEL e, se precisar de chave, CORTEX_EMBED_KEY_ENV (nome da variável).
EMBED_URL = os.environ.get("CORTEX_EMBED_URL", "http://127.0.0.1:11434/v1")
EMBED_MODEL = os.environ.get("CORTEX_EMBED_MODEL", "embeddinggemma")
EMBED_KEY_ENV = os.environ.get("CORTEX_EMBED_KEY_ENV", "")

# Google: reaproveita o token OAuth do auto-gct (escopos calendar + tasks).
GOOGLE_TOKEN = Path(os.environ.get(
    "CORTEX_GOOGLE_TOKEN", Path.home() / "Documentos/workspace/git/auto-gct/token.json"))
GOOGLE_DIAS_ANTES = 30
GOOGLE_DIAS_DEPOIS = 60

# Pastas/arquivos do vault que não entram no índice.
IGNORAR_PASTAS = {".obsidian", ".trash", ".git", ".stfolder", ".stversions", "99-Templates", "Excalidraw"}
IGNORAR_SUFIXOS = (".excalidraw.md",)
