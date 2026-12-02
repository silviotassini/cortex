"""Banco SQLite do cortex: entidades, notas, trechos (FTS5 + sqlite-vec), eventos do diário e Google."""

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


ENTIDADES = """
-- Modelo canônico (F2). Hoje é preenchido pelo conector do vault. A partir da F3 o banco
-- passa a ser o dono destes dados. Convenções: id = UUIDv7 (texto), datas ISO, `apagado`
-- é a lápide (o registro some das consultas, mas a sincronização sabe que existiu).
-- Sem ponto e vírgula nos comentários: _comandos separa os comandos por ele.
CREATE TABLE dias (
    id TEXT PRIMARY KEY, data TEXT NOT NULL,
    dormiu TEXT, acordou TEXT, sono_qualidade INTEGER, humor INTEGER, peso REAL,
    criado TEXT NOT NULL, atualizado TEXT NOT NULL, apagado TEXT) STRICT;
CREATE INDEX dias_data ON dias(data) WHERE apagado IS NULL;    -- sem UNIQUE: renomear a nota cria antes de apagar

CREATE TABLE exercicios (
    id TEXT PRIMARY KEY, data TEXT NOT NULL, hora TEXT, tipo TEXT,
    distancia_km REAL, duracao_min REAL, obs TEXT,
    criado TEXT NOT NULL, atualizado TEXT NOT NULL, apagado TEXT) STRICT;
CREATE INDEX exercicios_data ON exercicios(data) WHERE apagado IS NULL;

CREATE TABLE gastos (
    id TEXT PRIMARY KEY, data TEXT NOT NULL, hora TEXT, valor REAL, descricao TEXT, categoria TEXT,
    criado TEXT NOT NULL, atualizado TEXT NOT NULL, apagado TEXT) STRICT;
CREATE INDEX gastos_data ON gastos(data) WHERE apagado IS NULL;

CREATE TABLE midias (                       -- filmes, séries e livros
    id TEXT PRIMARY KEY, tipo TEXT NOT NULL, titulo TEXT NOT NULL, titulo_original TEXT,
    ano INTEGER, status TEXT, inicio TEXT, fim TEXT, nota REAL, nota_critica TEXT, plataforma TEXT,
    extra TEXT,                             -- JSON: autor, diretor, genero, temporada, progresso…
    criado TEXT NOT NULL, atualizado TEXT NOT NULL, apagado TEXT) STRICT;
CREATE INDEX midias_tipo ON midias(tipo, status) WHERE apagado IS NULL;

CREATE TABLE consumos (                     -- o que li/vi num dia (leitura, filmes, séries do diário)
    id TEXT PRIMARY KEY, data TEXT NOT NULL, tipo TEXT NOT NULL,      -- livro | filme | serie
    titulo TEXT NOT NULL,                   -- como foi escrito no registro
    midia_id TEXT REFERENCES midias(id),    -- obra reconhecida (NULL se não houver nota)
    progresso TEXT, episodios INTEGER, ate TEXT,
    criado TEXT NOT NULL, atualizado TEXT NOT NULL, apagado TEXT) STRICT;
CREATE INDEX consumos_data ON consumos(data) WHERE apagado IS NULL;

CREATE TABLE projetos (
    id TEXT PRIMARY KEY, titulo TEXT NOT NULL, status TEXT, prioridade TEXT, inicio TEXT, prazo TEXT,
    repo TEXT, extra TEXT,
    criado TEXT NOT NULL, atualizado TEXT NOT NULL, apagado TEXT) STRICT;

-- Proveniência: de onde veio cada registro e como ele estava no último sync.
CREATE TABLE vinculos (
    fonte TEXT NOT NULL,                    -- vault | google | …
    id_externo TEXT NOT NULL,               -- ex.: '01-Diario/2026-11-30.md#gastos[2]'
    origem TEXT NOT NULL,                   -- unidade de sync na fonte (arquivo do vault)
    entidade TEXT NOT NULL,                 -- nome da tabela
    entidade_id TEXT NOT NULL,
    hash_base TEXT,                         -- hash do registro no último sync (base das 3 vias, F3)
    sincronizado TEXT,
    PRIMARY KEY (fonte, id_externo)) STRICT;
CREATE INDEX vinculos_origem ON vinculos(fonte, origem);
CREATE INDEX vinculos_entidade ON vinculos(entidade, entidade_id);
"""


def _m002_entidades(con) -> None:
    for comando in _comandos(ENTIDADES):
        con.execute(comando)


DONO_BANCO = """
-- F3: o banco passa a ser o dono das métricas do diário.
CREATE TABLE mudancas (                     -- histórico de cada gravação numa entidade
    id INTEGER PRIMARY KEY, quando TEXT NOT NULL,
    origem TEXT NOT NULL,                   -- cli | web | vault | conflito
    entidade TEXT NOT NULL, entidade_id TEXT NOT NULL,
    operacao TEXT NOT NULL,                 -- inserir | alterar | apagar
    antes TEXT, depois TEXT) STRICT;        -- JSON
CREATE INDEX mudancas_entidade ON mudancas(entidade, entidade_id);

CREATE TABLE conflitos (                    -- os dois lados mudaram o mesmo registro desde o último sync
    id INTEGER PRIMARY KEY, entidade TEXT NOT NULL, entidade_id TEXT NOT NULL,
    fonte TEXT NOT NULL, id_externo TEXT, data TEXT,
    valor_banco TEXT, valor_externo TEXT,   -- JSON, NULL = apagado naquele lado
    vencedor TEXT NOT NULL,                 -- banco | externo (o mais recente)
    detectado TEXT NOT NULL, resolvido TEXT, resolucao TEXT) STRICT;

-- O espelho do diário feito na F2 é refeito com os ids dos itens (o vault ainda era o dono,
-- então nada se perde: o próximo `atualizar` reimporta tudo).
DELETE FROM vinculos WHERE entidade IN ('dias', 'exercicios', 'gastos', 'consumos');
DELETE FROM consumos;
DELETE FROM gastos;
DELETE FROM exercicios;
DELETE FROM dias;
DELETE FROM meta WHERE chave = 'entidades_vault'
"""


def _m003_dono_banco(con) -> None:
    for comando in _comandos(DONO_BANCO):
        con.execute(comando)


def _m004_fonte_notas(con) -> None:
    # F5: notas de texto livre criadas no próprio cortex (sem vault) convivem com as do vault.
    con.execute("ALTER TABLE notas ADD COLUMN fonte TEXT NOT NULL DEFAULT 'vault'")
    con.execute("CREATE INDEX notas_fonte ON notas(fonte)")


FATURAS = """
-- Fatura do cartão (PDF do banco). Cada item é conciliado com um gasto já lançado ou espera
-- a sua confirmação. Os gastos incluídos a partir da fatura não vão para o frontmatter do diário.
CREATE TABLE faturas (
    id TEXT PRIMARY KEY, banco TEXT NOT NULL, emissao TEXT, vencimento TEXT, total REAL,
    arquivo_hash TEXT UNIQUE NOT NULL, importada TEXT NOT NULL) STRICT;
CREATE TABLE fatura_itens (
    id TEXT PRIMARY KEY, fatura_id TEXT NOT NULL REFERENCES faturas(id),
    cartao TEXT, titular TEXT, secao TEXT,      -- compras | internacional | servicos
    data TEXT NOT NULL,                         -- da compra (parcela: a compra original)
    descricao TEXT NOT NULL, valor REAL NOT NULL,
    parcela INTEGER, parcelas INTEGER, categoria_banco TEXT,
    categoria TEXT, categoria_origem TEXT,      -- sugerida: regra | banco | gasto | voce
    situacao TEXT NOT NULL,                     -- conciliado | provavel | pendente | incluido | descartado | ignorado
    gasto_id TEXT REFERENCES gastos(id),        -- o gasto lançado (conciliado/provável) ou criado (incluído)
    motivo TEXT) STRICT;
CREATE INDEX fatura_itens_fatura ON fatura_itens(fatura_id, situacao);
CREATE INDEX fatura_itens_gasto ON fatura_itens(gasto_id);
CREATE TABLE regras_categoria (            -- estabelecimento da fatura → categoria, aprendida com você
    padrao TEXT PRIMARY KEY, categoria TEXT NOT NULL, vezes INTEGER NOT NULL, atualizado TEXT NOT NULL) STRICT
"""


def _m005_faturas(con) -> None:
    for comando in _comandos(FATURAS):
        con.execute(comando)


def _m006_peso(con) -> None:
    # Peso do dia (kg) em `dias`, como o humor. Idempotente: bancos novos já criam a coluna.
    if "peso" not in {r[1] for r in con.execute("PRAGMA table_info(dias)")}:
        con.execute("ALTER TABLE dias ADD COLUMN peso REAL")


MIGRACOES = [_m001_base, _m002_entidades, _m003_dono_banco, _m004_fonte_notas, _m005_faturas, _m006_peso]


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


def copia_temporaria():
    """Copia o banco para um arquivo temporário (apagado ao sair) sem migrar o original."""
    import atexit
    import os
    import tempfile
    from pathlib import Path

    fd, nome = tempfile.mkstemp(prefix="cortex-simular-", suffix=".db")
    os.close(fd)
    destino = Path(nome)
    atexit.register(lambda: [Path(f"{nome}{s}").unlink(missing_ok=True) for s in ("", "-wal", "-shm")])
    if DB_PATH.exists():
        origem = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        with sqlite3.connect(destino) as d:
            origem.backup(d)
        origem.close()
    return destino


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
