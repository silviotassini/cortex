"""`cortex exportar`: todos os seus dados em formatos abertos (F5) — a saída contra o aprisionamento.

  <pasta>/dados/*.jsonl     um registro por linha: entidades vivas, notas do cortex, Google, histórico
  <pasta>/markdown/         um vault Obsidian completo: diário com as métricas no frontmatter,
                            obras, projetos e notas (texto livre). Pode ser aberto no Obsidian e até
                            usado como vault do cortex ([vault] caminho = ".../markdown").

As duas subpastas são refeitas a cada exportação (o que foi apagado no banco some delas). Com
`--git`, a pasta vira um repositório e cada exportação é um commit: backup legível com histórico.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.scalarstring import DoubleQuotedScalarString as Q

from . import config as cfg
from . import entidades as E
from .consultas import dias_registrados
from .conectores.vault_diario import ORDEM
from .notas import _nome
from .vault import PASTAS_MIDIA, texto as montar_texto

TABELAS_EXTRA = ("g_eventos", "g_tarefas", "mudancas", "conflitos")


def _jsonl(caminho: Path, linhas) -> int:
    n = 0
    with caminho.open("w", encoding="utf-8") as f:
        for linha in linhas:
            f.write(json.dumps(linha, ensure_ascii=False, sort_keys=True) + "\n")
            n += 1
    return n


def _registro(entidade: str, r) -> dict:
    d = {k: r[k] for k in r.keys() if k != "apagado"}
    if "extra" in d:
        d["extra"] = json.loads(d["extra"] or "{}")
    return d


def _data(v):
    try:
        return dt.date.fromisoformat(v)
    except (TypeError, ValueError):
        return v


def _corpo_por_origem(con) -> dict[str, str]:
    return {r["caminho"]: r["corpo"] or "" for r in con.execute("SELECT caminho, corpo FROM notas")}


def _diario_md(con, raiz: Path) -> int:
    textos = {}  # data → corpo do diário (vault ou cortex)
    for r in con.execute("SELECT data, corpo, fonte FROM notas WHERE tipo = 'diario' ORDER BY fonte DESC"):
        textos.setdefault(r["data"], r["corpo"] or "")
    metricas = {d: m for d, _, m in dias_registrados(con)}
    pasta = raiz / cfg.PASTA_DIARIO
    pasta.mkdir(parents=True, exist_ok=True)
    for data in sorted(set(textos) | set(metricas)):
        fm = CommentedMap(tipo="diario", data=_data(data))
        m = metricas.get(data) or {}
        for k in ORDEM:
            if k in m:
                fm[k] = _fm_metrica(k, m[k])
        (pasta / f"{data}.md").write_text(montar_texto(fm, textos.get(data) or f"# {data}\n"), encoding="utf-8")
    return len(set(textos) | set(metricas))


def _fm_metrica(chave: str, v):
    """Métrica no formato de dias_registrados → frontmatter do diário (horas entre aspas, [[obras]])."""
    def item(d: dict) -> CommentedMap:
        m = CommentedMap()
        for k, x in d.items():
            if k in ("hora", "dormiu", "acordou"):
                x = Q(x)
            elif k in ("livro", "serie"):
                x = f"[[{x}]]"
            m[k] = x
        return m
    if chave == "filmes":
        return [f"[[{x}]]" for x in v]
    if isinstance(v, list):
        return [item(x) for x in v]
    return item(v) if isinstance(v, dict) else v


def _notas_de_entidade(con, raiz: Path, entidade: str, corpos: dict) -> int:
    n = 0
    for r in con.execute(
            f"SELECT t.*, v.origem FROM {entidade} t LEFT JOIN vinculos v ON v.fonte = 'vault' "
            f"AND v.entidade = ? AND v.entidade_id = t.id WHERE t.apagado IS NULL ORDER BY t.rowid", (entidade,)):
        if entidade == "midias":
            pasta = raiz / cfg.PASTA_ENTRETENIMENTO / PASTAS_MIDIA.get(r["tipo"], r["tipo"])
            fm = CommentedMap(tipo=r["tipo"])
            colunas = CAMPOS_MD["midias"]
        else:
            pasta = raiz / cfg.PASTA_PROJETOS
            fm = CommentedMap(tipo="projeto")
            colunas = CAMPOS_MD["projetos"]
        for c in colunas:
            v = r[c]
            fm[c] = _data(v) if c in ("inicio", "fim", "prazo") else (
                int(v) if isinstance(v, float) and v.is_integer() else v)
        for k, v in json.loads(r["extra"] or "{}").items():
            fm.setdefault(k, v)
        nome = r["origem"].rsplit("/", 1)[-1][:-3] if r["origem"] else _nome(r["titulo"])
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / f"{nome}.md").write_text(
            montar_texto(fm, corpos.get(r["origem"]) or f"# {r['titulo']}\n"), encoding="utf-8")
        n += 1
    return n


CAMPOS_MD = {"midias": ("titulo", "titulo_original", "ano", "status", "inicio", "fim", "nota", "nota_critica",
                        "plataforma"),
             "projetos": ("titulo", "status", "prioridade", "inicio", "prazo", "repo")}


def _notas_livres(con, raiz: Path) -> int:
    n = 0
    for r in con.execute("SELECT * FROM notas WHERE fonte = 'cortex' AND COALESCE(tipo, '') != 'diario'"):
        fm = CommentedMap(titulo=r["titulo"])
        fm["data"] = _data(r["data"])
        rel = r["caminho"].removeprefix("@cortex/")
        destino = raiz / "Notas" / rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(montar_texto(fm, r["corpo"] or ""), encoding="utf-8")
        n += 1
    return n


def exportar(con, pasta: Path, markdown: bool = True, git: bool = False) -> dict:
    pasta = pasta.expanduser()
    pasta.mkdir(parents=True, exist_ok=True)
    out = {"pasta": str(pasta), "jsonl": {}}

    dados = pasta / "dados"
    shutil.rmtree(dados, ignore_errors=True)
    dados.mkdir()
    for entidade in E.ENTIDADES:
        out["jsonl"][entidade] = _jsonl(dados / f"{entidade}.jsonl", (
            _registro(entidade, r) for r in con.execute(
                f"SELECT * FROM {entidade} WHERE apagado IS NULL ORDER BY rowid")))
    out["jsonl"]["notas"] = _jsonl(dados / "notas.jsonl", (
        {"caminho": r["caminho"], "fonte": r["fonte"], "tipo": r["tipo"], "titulo": r["titulo"], "data": r["data"],
         "frontmatter": json.loads(r["fm"] or "{}"), "corpo": r["corpo"]}
        for r in con.execute("SELECT * FROM notas ORDER BY caminho")))
    for tabela in TABELAS_EXTRA:
        out["jsonl"][tabela] = _jsonl(dados / f"{tabela}.jsonl",
                                      (dict(r) for r in con.execute(f"SELECT * FROM {tabela} ORDER BY rowid")))

    if markdown:
        raiz = pasta / "markdown"
        shutil.rmtree(raiz, ignore_errors=True)
        raiz.mkdir()
        corpos = _corpo_por_origem(con)
        out["markdown"] = {"diario": _diario_md(con, raiz),
                           "midias": _notas_de_entidade(con, raiz, "midias", corpos),
                           "projetos": _notas_de_entidade(con, raiz, "projetos", corpos),
                           "notas": _notas_livres(con, raiz)}

    (pasta / "LEIAME.md").write_text(
        "# Exportação do cortex\n\n" + __doc__.split("\n\n", 1)[1], encoding="utf-8")  # sem data: o git já tem

    if git:
        def g(*args):
            return subprocess.run(["git", "-C", str(pasta), *args], capture_output=True, text=True, check=True)
        if not (pasta / ".git").exists():
            g("init", "-q")
        g("add", "-A")
        if g("status", "--porcelain").stdout.strip():
            ident = [] if subprocess.run(["git", "-C", str(pasta), "config", "user.email"],
                                         capture_output=True).returncode == 0 else \
                ["-c", "user.name=cortex", "-c", "user.email=cortex@localhost"]
            g(*ident, "commit", "-q", "-m", f"cortex exportar {dt.datetime.now():%Y-%m-%d %H:%M}")
            out["git"] = g("log", "--oneline", "-1").stdout.strip()
        else:
            out["git"] = "sem mudanças desde a última exportação"
    return out
