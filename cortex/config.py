"""Configuração do cortex (variáveis de ambiente com padrões para esta máquina)."""

from __future__ import annotations

import os
from pathlib import Path


def _carregar_env(arquivo: Path) -> None:
    """Lê KEY=valor de um arquivo fora do repositório (chaves, URLs); o ambiente tem precedência."""
    if not arquivo.is_file():
        return
    for linha in arquivo.read_text().splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip("\"'"))


ENV_FILE = Path(os.environ.get("CORTEX_ENV_FILE", Path.home() / ".config/cortex/env"))
_carregar_env(ENV_FILE)

from .vault import VAULT  # noqa: E402,F401  (CORTEX_VAULT)

DADOS = Path(os.environ.get("CORTEX_DADOS", Path.home() / ".local/share/cortex"))
DB_PATH = Path(os.environ.get("CORTEX_DB", DADOS / "cerebro.db"))

# Embeddings: qualquer endpoint compatível com OpenAI (/v1/embeddings).
# Padrão: Ollama local. Para usar outro servidor, defina CORTEX_EMBED_URL,
# CORTEX_EMBED_MODEL e, se precisar de chave, CORTEX_EMBED_KEY_ENV (nome da variável).
# CORTEX_EMBED_CA: certificado da autoridade (PEM) para servidores HTTPS com CA própria.
# Tudo isso pode ficar em ~/.config/cortex/env (CORTEX_ENV_FILE), lido acima.
EMBED_URL = os.environ.get("CORTEX_EMBED_URL", "http://127.0.0.1:11434/v1")
EMBED_MODEL = os.environ.get("CORTEX_EMBED_MODEL", "embeddinggemma")
EMBED_KEY_ENV = os.environ.get("CORTEX_EMBED_KEY_ENV", "")
EMBED_CA = os.path.expanduser(os.environ.get("CORTEX_EMBED_CA", ""))

# LLM para perguntas ao vault (RAG): endpoint compatível com OpenAI (/v1/chat/completions).
# Sem CORTEX_LLM_URL a função fica desligada (a busca continua funcionando).
LLM_URL = os.environ.get("CORTEX_LLM_URL", "")
LLM_MODEL = os.environ.get("CORTEX_LLM_MODEL", "")
LLM_KEY_ENV = os.environ.get("CORTEX_LLM_KEY_ENV", "")
LLM_CA = os.path.expanduser(os.environ.get("CORTEX_LLM_CA", ""))
LLM_MAX_TOKENS = int(os.environ.get("CORTEX_LLM_MAX_TOKENS", "4096"))

# Google: reaproveita o token OAuth do auto-gct (escopos calendar + tasks).
GOOGLE_TOKEN = Path(os.environ.get(
    "CORTEX_GOOGLE_TOKEN", Path.home() / "Documentos/workspace/git/auto-gct/token.json"))
GOOGLE_DIAS_ANTES = 30
GOOGLE_DIAS_DEPOIS = 60

# Pastas/arquivos do vault que não entram no índice.
IGNORAR_PASTAS = {".obsidian", ".trash", ".git", ".stfolder", ".stversions", "99-Templates", "Excalidraw"}
IGNORAR_SUFIXOS = (".excalidraw.md",)
