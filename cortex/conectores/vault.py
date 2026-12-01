"""Conector do vault Obsidian: lê as notas `.md` e grava no banco (importação incremental).

Cada nota vira uma linha de `notas` (texto, para a busca) e, conforme o tipo, entidades do
modelo canônico: o diário vira `dias`, `exercicios`, `gastos` e `consumos`, filmes/séries/livros
viram `midias` e projetos viram `projetos`. Cada arquivo é uma unidade de sync (`vinculos.origem`).

Donos (docs/wiki/11-banco-central.md):
  - métricas do diário: o banco. O conector exporta para o frontmatter e importa as edições
    manuais em 3 vias (conectores/vault_diario.py);
  - campos do frontmatter de mídias e projetos: o banco (F4), também em 3 vias
    (conectores/vault_notas.py);
  - texto livre (corpo das notas): o vault.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time
from pathlib import Path

from .. import db, entidades, indexar
from ..config import IGNORAR_PASTAS, IGNORAR_SUFIXOS, VAULT
from ..vault import ler
from . import vault_diario, vault_notas
from .vault_diario import _int, _num, _txt

NOME = "vault"
# Suba este número quando mudar o mapeamento frontmatter → entidades: o próximo
# `atualizar` repassa todas as notas (só as entidades; a busca não é refeita).
VERSAO_ENTIDADES = "3"
MIDIA = ("filme", "serie", "livro")
CAMPOS_MIDIA = ("titulo_original", "ano", "status", "inicio", "fim", "nota", "nota_critica", "plataforma")
CAMPOS_PROJETO = ("status", "prioridade", "inicio", "prazo", "repo")
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")


def disponivel() -> str | None:
    return None if VAULT.is_dir() else f"vault não encontrado em {VAULT}"


def _json(v):
    return json.loads(json.dumps(v, default=str))


def arquivos_do_vault() -> list[Path]:
    out = []
    for p in VAULT.rglob("*.md"):
        rel = p.relative_to(VAULT)
        if any(parte in IGNORAR_PASTAS for parte in rel.parts[:-1]):
            continue
        if p.name.endswith(IGNORAR_SUFIXOS):
            continue
        out.append(p)
    return sorted(out)


def ler_tolerante(p: Path) -> tuple[dict, str, bool]:
    """(frontmatter, corpo, leu o frontmatter?). Frontmatter ilegível vira {} para a busca."""
    try:
        fm, corpo = ler(p)
        return _json(dict(fm)), corpo, True
    except Exception:
        texto = p.read_text(encoding="utf-8", errors="replace")
        m = re.match(r"\s*---\n.*?\n---\n?", texto, re.S)
        return {}, texto[m.end():] if m else texto, False


def titulo_da_nota(p: Path, fm: dict, corpo: str) -> str:
    if fm.get("titulo"):
        return str(fm["titulo"])
    m = re.search(r"^#\s+(.+)$", corpo, re.M)
    if m and m.group(1).strip().lower() not in ("untitled",):
        return re.sub(r"^[^\w\d]+\s*", "", m.group(1)).strip() or p.stem
    return p.stem


def data_da_nota(p: Path, fm: dict, tipo: str | None) -> str:
    candidatos = {
        "diario": ["data"],
        "filme": ["fim", "inicio"], "serie": ["fim", "inicio"], "livro": ["fim", "inicio"],
        "projeto": ["inicio"],
    }.get(tipo, ["data", "criado", "date", "created"])
    for c in candidatos:
        v = fm.get(c)
        if v:
            try:
                return dt.date.fromisoformat(str(v)[:10]).isoformat()
            except ValueError:
                pass
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.stem):
        return p.stem
    return dt.date.fromtimestamp(p.stat().st_mtime).isoformat()


# ---------------------------------------------------------------- mídias e projetos (o vault é o dono)

def itens_da_nota(rel: str, tipo: str | None, titulo: str, fm: dict) -> dict:
    """{id_externo: (entidade, valores)} que uma nota de mídia ou projeto descreve hoje."""
    if tipo in MIDIA:
        extra = {k: v for k, v in fm.items() if k not in ("tipo", "titulo", *CAMPOS_MIDIA)}
        return {rel: ("midias", dict(
            tipo=tipo, titulo=titulo, titulo_original=_txt(fm.get("titulo_original")), ano=_int(fm.get("ano")),
            status=_txt(fm.get("status")), inicio=_txt(fm.get("inicio")), fim=_txt(fm.get("fim")),
            nota=_num(fm.get("nota")), nota_critica=_txt(fm.get("nota_critica")),
            plataforma=_txt(fm.get("plataforma")), extra=json.dumps(extra, ensure_ascii=False, sort_keys=True)))}
    if tipo == "projeto":
        extra = {k: v for k, v in fm.items() if k not in ("tipo", "titulo", *CAMPOS_PROJETO)}
        return {rel: ("projetos", dict(
            titulo=titulo, **{k: _txt(fm.get(k)) for k in CAMPOS_PROJETO},
            extra=json.dumps(extra, ensure_ascii=False, sort_keys=True)))}
    return {}


# ---------------------------------------------------------------- importação

class _Rodada:
    """Estado de uma passada do conector: contagens, notas já vistas e o que seria exportado."""

    def __init__(self, con, forcar: bool, simular: bool):
        self.con, self.forcar, self.simular = con, forcar, simular
        self.refazer = forcar or db.meta_get(con, "entidades_vault") != VERSAO_ENTIDADES
        self.notas = {r["caminho"]: (r["id"], r["hash"]) for r in con.execute("SELECT id, caminho, hash FROM notas")}
        self.com_vinculo = {r[0] for r in con.execute("SELECT DISTINCT origem FROM vinculos WHERE fonte = ?", (NOME,))}
        self.vistos: set[str] = set()
        self.novas = self.alteradas = 0
        self.ent = {"novos": 0, "alterados": 0, "apagados": 0}
        self.conflitos = 0
        self.exportados: list[dict] = []
        self.erros: list[str] = []

    def somar(self, n: dict) -> None:
        for k in self.ent:
            self.ent[k] += n.get(k, 0)
        self.conflitos += n.get("conflitos", 0)
        if n.get("exportado"):
            self.exportados.append({"arquivo": n["arquivo"], "diff": n["exportado"]})

    def arquivo(self, p: Path, diario_tambem: bool = True) -> None:
        """Processa uma nota: diário em 3 vias (pode reescrever o arquivo), entidades das
        mídias/projetos, e a camada de busca se o conteúdo mudou."""
        rel = str(p.relative_to(VAULT))
        self.vistos.add(rel)
        bruto = p.read_bytes()
        h = hashlib.sha256(bruto).hexdigest()
        igual = rel in self.notas and self.notas[rel][1] == h
        if igual and not self.refazer:
            return
        fm, corpo, ok = ler_tolerante(p)
        tipo = fm.get("tipo") if isinstance(fm.get("tipo"), str) else None
        titulo, data = titulo_da_nota(p, fm, corpo), data_da_nota(p, fm, tipo)
        if not ok:
            self.erros.append(f"{rel}: frontmatter ilegível, registros mantidos como estavam")
        elif tipo == "diario":
            if diario_tambem:
                n = vault_diario.sincronizar(self.con, p, data, self.simular)
                self.somar(n)
                if n["exportado"] and not self.simular:  # o arquivo mudou: a busca usa o novo
                    bruto = p.read_bytes()
                    h = hashlib.sha256(bruto).hexdigest()
                    igual = rel in self.notas and self.notas[rel][1] == h
                    fm, corpo, _ = ler_tolerante(p)
        elif tipo in (*MIDIA, "projeto") or rel in self.com_vinculo:
            if diario_tambem:
                n = vault_notas.sincronizar(self.con, p, self.simular)
                self.somar(n)
                if n["exportado"] and not self.simular:
                    bruto = p.read_bytes()
                    h = hashlib.sha256(bruto).hexdigest()
                    igual = rel in self.notas and self.notas[rel][1] == h
                    fm, corpo, _ = ler_tolerante(p)
        if not igual or self.forcar:
            st = p.stat()
            _, nova = indexar.gravar_nota(self.con, dict(
                caminho=rel, pasta=rel.split("/")[0] if "/" in rel else "", tipo=tipo,
                titulo=titulo, data=data, status=fm.get("status"), fm=fm, corpo=corpo,
                links=json.dumps(sorted({m.strip() for m in WIKILINK.findall(corpo + json.dumps(fm, ensure_ascii=False))}),
                                 ensure_ascii=False),
                hash=h, mtime=st.st_mtime, criado=st.st_ctime,
            ))
            self.notas[rel] = (None, h)
            self.novas += nova
            self.alteradas += not nova

    def data(self, data: str, p: Path) -> None:
        """Sincroniza o diário de uma data: arquivo que mudou, registros do banco que o arquivo
        ainda não tem, ou arquivo que sumiu."""
        self.somar(vault_diario.sincronizar(self.con, p, data, self.simular))
        if p.exists() and not self.simular:
            self.refazer_busca(p)

    def nota(self, p: Path) -> None:
        """Mídia/projeto cujo registro mudou no banco, ou cuja nota sumiu."""
        self.somar(vault_notas.sincronizar(self.con, p, self.simular))
        if p.exists() and not self.simular:
            self.refazer_busca(p)

    def isolado(self, rotulo: str, fn, *args) -> None:
        """Roda fn num SAVEPOINT: se falhar, desfaz só aquele arquivo e segue para o próximo."""
        self.con.execute("SAVEPOINT arquivo")
        try:
            fn(*args)
        except Exception as e:
            self.con.execute("ROLLBACK TO arquivo")
            self.erros.append(f"{rotulo}: {type(e).__name__}: {str(e).splitlines()[0][:160]}")
        self.con.execute("RELEASE arquivo")

    def refazer_busca(self, p: Path) -> None:
        guardado, self.refazer = self.refazer, True
        try:
            self.arquivo(p, diario_tambem=False)
        finally:
            self.refazer = guardado


def _abrir_transacao(con) -> None:
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")  # um sync por vez (timer, web e cortex.diario)


def importar(con, forcar: bool = False, simular: bool = False) -> dict:
    """Sincroniza o vault com o banco: notas novas/alteradas (por hash), diário nas duas direções,
    mídias e projetos do vault para o banco, e remove o que sumiu. Faz commit (ou, com `simular`,
    desfaz tudo e não grava nenhum arquivo)."""
    # Por enquanto toda nota do banco veio do vault; quando houver outras fontes (F5),
    # filtrar por fonte aqui para não remover notas criadas fora dele.
    _abrir_transacao(con)
    try:
        r = _Rodada(con, forcar, simular)
        for p in arquivos_do_vault():
            r.isolado(str(p.relative_to(VAULT)), r.arquivo, p)
        for data, p in vault_diario.datas_pendentes(con).items():
            r.isolado(str(p.relative_to(VAULT)), r.data, data, p)
        for p in vault_notas.pendentes(con):
            r.isolado(str(p.relative_to(VAULT)), r.nota, p)
        removidas = 0
        for rel, (nota_id, _) in list(r.notas.items()):
            if rel not in r.vistos and nota_id is not None:
                indexar.remover_nota(con, nota_id)
                removidas += 1
        for rel, diario in con.execute("SELECT origem, max(instr(id_externo, '#') > 0) FROM vinculos "
                                       "WHERE fonte = ? GROUP BY origem", (NOME,)).fetchall():
            if rel not in r.vistos:
                if diario:  # o arquivo do diário sumiu: os registros vão junto
                    r.isolado(rel, r.data, rel.rsplit("/", 1)[-1][:-3], VAULT / rel)
                else:  # a nota de mídia/projeto sumiu
                    r.isolado(rel, r.nota, VAULT / rel)
        if any(r.ent.values()):
            entidades.resolver_consumos(con)
        db.meta_set(con, "entidades_vault", VERSAO_ENTIDADES)
        db.meta_set(con, "indexado_em", time.time())
    except BaseException:
        con.rollback()
        raise
    if simular:
        con.rollback()
    else:
        con.commit()
    out = {"notas": len(r.vistos), "novas": r.novas, "alteradas": r.alteradas, "removidas": removidas,
           "entidades": r.ent, "conflitos": r.conflitos, "exportados": len(r.exportados)}
    if simular:
        out["simulacao"] = True
        out["exportaria"] = r.exportados
    if r.erros:
        out["avisos"] = r.erros
    return out


def sincronizar_data(con, data: str) -> dict:
    """Sincroniza só o diário de uma data (antes e depois de gravar pelo `cortex.diario` ou pela web).
    Não faz commit: roda dentro da transação de quem chamou."""
    p = vault_diario.arquivo_da_data(con, data)
    r = _Rodada(con, False, False)
    try:
        r.data(data, p)
    except Exception as e:  # ex.: YAML inválido. Quem chamou desfaz a transação.
        raise ValueError(f"não consegui sincronizar {p.relative_to(VAULT)} ({type(e).__name__}: "
                         f"{str(e).splitlines()[0][:120]}); corrija a nota e tente de novo") from e
    if r.erros:
        raise ValueError("; ".join(r.erros))
    return {"arquivo": str(p.relative_to(VAULT)), "entidades": r.ent, "conflitos": r.conflitos,
            "exportado": bool(r.exportados)}


def sincronizar_nota(con, p: Path) -> dict:
    """Sincroniza só uma nota de mídia/projeto (depois de gravar no banco). Sem commit."""
    r = _Rodada(con, False, False)
    try:
        r.nota(p)
    except Exception as e:
        raise ValueError(f"não consegui sincronizar {p.relative_to(VAULT)} ({type(e).__name__}: "
                         f"{str(e).splitlines()[0][:120]}); corrija a nota e tente de novo") from e
    return {"arquivo": str(p.relative_to(VAULT)), "entidades": r.ent, "conflitos": r.conflitos,
            "exportado": bool(r.exportados)}
