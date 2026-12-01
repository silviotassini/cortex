"""Configuração do cortex.

Ordem de precedência (a primeira que tiver o valor vence):
  1. variáveis de ambiente CORTEX_* (inclusive as lidas de ~/.config/cortex/env, para segredos);
  2. ~/.config/cortex/cortex.toml (CORTEX_CONFIG), para o resto;
  3. os padrões abaixo, genéricos (não dependem de uma máquina específica).

Exemplo comentado em deploy/cortex.toml.exemplo.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from zoneinfo import ZoneInfo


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

CONFIG_FILE = Path(os.environ.get("CORTEX_CONFIG", Path.home() / ".config/cortex/cortex.toml")).expanduser()
TOML: dict = tomllib.loads(CONFIG_FILE.read_text(encoding="utf-8")) if CONFIG_FILE.is_file() else {}


def _valor(env: str | None, chave: str, padrao):
    """Ambiente > cortex.toml (chave pontilhada, ex. 'vault.caminho') > padrão."""
    if env and os.environ.get(env):
        return os.environ[env]
    no = TOML
    for parte in chave.split("."):
        if not isinstance(no, dict) or parte not in no:
            return padrao
        no = no[parte]
    return no


def _caminho(env: str | None, chave: str, padrao) -> Path:
    return Path(str(_valor(env, chave, padrao))).expanduser()


FUSO_NOME = str(_valor("CORTEX_FUSO", "fuso", "America/Sao_Paulo"))
TZ = ZoneInfo(FUSO_NOME)

DADOS = _caminho("CORTEX_DADOS", "dados", Path.home() / ".local/share/cortex")
DB_PATH = _caminho("CORTEX_DB", "banco", DADOS / "cerebro.db")

# Vault Obsidian (opcional no futuro; hoje é a fonte das notas). Os nomes das pastas vêm do toml.
VAULT = _caminho("CORTEX_VAULT", "vault.caminho", Path.home() / "Documentos/obsidian")
PASTA_DIARIO = str(_valor(None, "vault.pastas.diario", "01-Diario"))
PASTA_ENTRETENIMENTO = str(_valor(None, "vault.pastas.entretenimento", "06-Entretenimento"))
PASTA_PROJETOS = str(_valor(None, "vault.pastas.projetos", "04-Projetos"))
PASTA_TEMPLATES = str(_valor(None, "vault.pastas.templates", "99-Templates"))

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

# Google: token OAuth com escopos calendar + tasks (renovado e regravado no mesmo arquivo).
GOOGLE_TOKEN = _caminho("CORTEX_GOOGLE_TOKEN", "google.token", Path.home() / ".config/cortex/google-token.json")
# Cliente OAuth ("App para computador") usado só pelo `cortex google login` para gerar o token.
GOOGLE_CREDENCIAIS = _caminho("CORTEX_GOOGLE_CREDENCIAIS", "google.credenciais",
                              Path.home() / ".config/cortex/google-credenciais.json")
GOOGLE_DIAS_ANTES = int(_valor(None, "google.dias_antes", 30))
GOOGLE_DIAS_DEPOIS = int(_valor(None, "google.dias_depois", 60))



# Fatura do cartão: finais dos cartões cujos gastos entram no cortex (os outros ficam de fora)
# e quantos dias de diferença a conciliação aceita entre o lançamento manual e o da fatura.
FATURA_CARTOES = [str(c) for c in _valor(None, "fatura.cartoes", [])]
FATURA_DIAS = int(_valor(None, "fatura.tolerancia_dias", 3))


def conector_ativo(nome: str) -> bool | None:
    """`<nome>.ativo` no toml: True, False ou None (= "auto", o padrão)."""
    v = _valor(None, f"{nome}.ativo", "auto")
    if isinstance(v, bool):
        return v
    if str(v).lower() == "auto":
        return None
    raise ValueError(f"{nome}.ativo no {CONFIG_FILE} deve ser true, false ou \"auto\" (está {v!r})")


# Backup do banco (cortex backup): cópias com VACUUM INTO, mantendo as N mais recentes.
BACKUP_PASTA = _caminho("CORTEX_BACKUP", "backup.pasta", DADOS / "backups")
BACKUP_MANTER = int(_valor(None, "backup.manter", 14))

# Pastas/arquivos do vault que não entram no índice.
IGNORAR_PASTAS = {".obsidian", ".trash", ".git", ".stfolder", ".stversions", PASTA_TEMPLATES, "Excalidraw"}
IGNORAR_SUFIXOS = (".excalidraw.md",)
