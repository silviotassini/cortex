"""Banco SQLite do cortex: notas, trechos (FTS5 + sqlite-vec), eventos do diário e Google."""

from __future__ import annotations

import sqlite3

import sqlite_vec

from .config import BACKUP_PASTA, DB_PATH

ESQUEMA = """
CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);

CREATE TABLE IF NOT EXISTS notas (
    id        INTEGER PRIMARY KEY,
    caminho   TEXT UNIQUE NOT NULL,   -- relativo ao vault
    pasta     TEXT,                   -- primeira pasta (01-Diario, 06-Entretenimento…)
    tipo      TEXT,                   -- frontmatter tipo (diario, filme, livro, projeto…) ou NULL
    titulo    TEXT,
    data      TEXT,                   -- data de referência YYYY-MM-DD (ver indexar.data_da_nota)
    status    TEXT,
    fm        TEXT,                   -- frontmatter em JSON
    corpo     TEXT,
    links     TEXT,                   -- JSON com os [[wikilinks]] citados
    hash      TEXT,
    mtime     REAL,
    criado    REAL
);
CREATE INDEX IF NOT EXISTS notas_tipo ON notas(tipo, data);

CREATE TABLE IF NOT EXISTS trechos (
    id        INTEGER PRIMARY KEY,
    nota_id   INTEGER NOT NULL REFERENCES notas(id) ON DELETE CASCADE,
    ordem     INTEGER,
    secao     TEXT,
    texto     TEXT,
    vetor_ok  INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS trechos_nota ON trechos(nota_id);

CREATE VIRTUAL TABLE IF NOT EXISTS trechos_fts USING fts5(
    titulo, secao, texto, tokenize = 'unicode61 remove_diacritics 2');

CREATE TABLE IF NOT EXISTS eventos (       -- linhas "HH:MM — texto" do diário
    id      INTEGER PRIMARY KEY,
    nota_id INTEGER NOT NULL REFERENCES notas(id) ON DELETE CASCADE,
    data    TEXT,
    hora    TEXT,
    texto   TEXT
);
CREATE INDEX IF NOT EXISTS eventos_data ON eventos(data, hora);

CREATE TABLE IF NOT EXISTS g_eventos (
    id TEXT PRIMARY KEY, agenda TEXT, titulo TEXT, inicio TEXT, fim TEXT,
    dia_todo INTEGER, local TEXT, descricao TEXT, link TEXT);
CREATE INDEX IF NOT EXISTS g_eventos_inicio ON g_eventos(inicio);

CREATE TABLE IF NOT EXISTS g_tarefas (
    id TEXT PRIMARY KEY, lista TEXT, titulo TEXT, notas TEXT, vencimento TEXT,
    status TEXT, concluida TEXT, atualizada TEXT, lista_id TEXT);
CREATE INDEX IF NOT EXISTS g_tarefas_venc ON g_tarefas(status, vencimento);
"""


def conectar(path=DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    con.enable_load_extension(True)
    sqlite_vec.load(con)
    con.enable_load_extension(False)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    migrar(con)
    return con


# ── Migrações ──────────────────────────────────────────────────────────────
# Cada função leva o banco da versão i para i+1 (PRAGMA user_version). Regras:
#   - nunca editar uma migração já publicada: criar outra no fim da lista;
#   - usar só con.execute (executescript faz COMMIT e quebraria a transação).
# Bancos criados antes deste esquema estão na versão 0 com as tabelas já prontas,
# por isso a 1ª migração é idempotente.

def _comandos(sql: str) -> list[str]:
    return [c.strip() for c in sql.split(";") if c.strip()]


def _m001_base(con) -> None:
    for comando in _comandos(ESQUEMA):
        con.execute(comando)
    cols = {r[1] for r in con.execute("PRAGMA table_info(g_tarefas)")}
    if "lista_id" not in cols:  # v2 da web: necessário para concluir tarefas
        con.execute("ALTER TABLE g_tarefas ADD COLUMN lista_id TEXT")


MIGRACOES = [_m001_base]


class BancoMaisNovo(RuntimeError):
    """O banco foi migrado por uma versão mais nova do cortex (ex.: depois de voltar o código)."""


def versao(con) -> int:
    return con.execute("PRAGMA user_version").fetchone()[0]


def migrar(con) -> int:
    """Aplica as migrações pendentes, uma transação por migração. Devolve a versão final."""
    if versao(con) > len(MIGRACOES):
        raise BancoMaisNovo(
            f"banco na versão {versao(con)}, este código conhece até {len(MIGRACOES)}: "
            f"atualize o cortex ou restaure um backup ({BACKUP_PASTA})")
    while versao(con) < len(MIGRACOES):
        con.execute("BEGIN IMMEDIATE")  # trava contra outro processo migrando ao mesmo tempo
        try:
            v = versao(con)  # relê: outro processo pode ter migrado enquanto esperávamos
            if v < len(MIGRACOES):
                MIGRACOES[v](con)
                con.execute(f"PRAGMA user_version = {v + 1}")
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    return versao(con)


def meta_get(con, chave, padrao=None):
    r = con.execute("SELECT valor FROM meta WHERE chave = ?", (chave,)).fetchone()
    return r[0] if r else padrao


def meta_set(con, chave, valor) -> None:
    con.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                (chave, str(valor)))


def garantir_tabela_vetores(con, dim: int) -> None:
    """Cria a tabela vec0 na primeira vez; se a dimensão mudar (outro modelo), recria."""
    atual = meta_get(con, "embed_dim")
    if atual and int(atual) != dim:
        con.execute("DROP TABLE IF EXISTS trechos_vec")
        con.execute("UPDATE trechos SET vetor_ok = 0")
    con.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS trechos_vec USING vec0("
                f"embedding float[{dim}] distance_metric=cosine)")
    meta_set(con, "embed_dim", dim)


def tem_vetores(con) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE name = 'trechos_vec'").fetchone() is not None


def backup(con, pasta, manter: int) -> dict:
    """Cópia consistente do banco (VACUUM INTO, funciona com a web e o timer abertos) e rotação."""
    import datetime as dt
    from pathlib import Path

    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    pasta.chmod(0o700)
    destino = pasta / f"cerebro-{dt.datetime.now():%Y%m%d-%H%M%S}.db"
    con.execute("VACUUM INTO ?", (str(destino),))
    destino.chmod(0o600)
    copias = sorted(pasta.glob("cerebro-*.db"))
    apagadas = [c for c in copias[:-manter]] if manter > 0 else []
    for c in apagadas:
        c.unlink()
    return {"arquivo": str(destino), "bytes": destino.stat().st_size,
            "mantidas": len(copias) - len(apagadas), "apagadas": [c.name for c in apagadas]}
