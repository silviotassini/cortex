"""Conector do vault Obsidian: lê as notas `.md` e grava no banco (importação incremental).

Cada nota vira uma linha de `notas` (texto, para a busca) e, conforme o tipo, entidades do
modelo canônico: o diário vira `dias`, `exercicios`, `gastos` e `consumos`, filmes/séries/livros
viram `midias` e projetos viram `projetos`. Cada arquivo é uma unidade de sync (`vinculos.origem`).

Hoje o vault é o dono desses dados: o banco só espelha. A exportação (banco → frontmatter) entra
na F3 do plano (docs/wiki/11-banco-central.md).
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

NOME = "vault"
# Suba este número quando mudar o mapeamento frontmatter → entidades: o próximo
# `atualizar` repassa todas as notas (só as entidades; a busca não é refeita).
VERSAO_ENTIDADES = "1"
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


def ler_tolerante(p: Path) -> tuple[dict, str]:
    try:
        fm, corpo = ler(p)
        return _json(dict(fm)), corpo
    except Exception:
        texto = p.read_text(encoding="utf-8", errors="replace")
        m = re.match(r"\s*---\n.*?\n---\n?", texto, re.S)
        return {}, texto[m.end():] if m else texto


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


# ---------------------------------------------------------------- frontmatter → entidades

def _num(v):
    if isinstance(v, bool) or v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return v
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def _int(v):
    n = _num(v)
    return int(n) if n is not None and float(n).is_integer() else None


def _txt(v):
    return None if v in (None, "", []) else str(v)


def _titulo(v) -> str:
    return str(v or "").strip().strip("[]").strip()


def _lista(v) -> list:
    return v if isinstance(v, list) else []


def itens_da_nota(rel: str, tipo: str | None, titulo: str, data: str, fm: dict) -> dict:
    """{id_externo: (entidade, valores)} que esta nota descreve hoje."""
    it = {}
    if tipo == "diario":
        sono = fm.get("sono") if isinstance(fm.get("sono"), dict) else {}
        it[f"{rel}#dia"] = ("dias", dict(
            data=data, dormiu=_txt(sono.get("dormiu")), acordou=_txt(sono.get("acordou")),
            sono_qualidade=_int(sono.get("qualidade")), humor=_int(fm.get("humor"))))
        for i, e in enumerate(_lista(fm.get("exercicio"))):
            if isinstance(e, dict):
                it[f"{rel}#exercicio[{i}]"] = ("exercicios", dict(
                    data=data, hora=_txt(e.get("hora")), tipo=_txt(e.get("tipo")),
                    distancia_km=_num(e.get("distancia_km")), duracao_min=_num(e.get("duracao_min")),
                    obs=_txt(e.get("obs"))))
        for i, g in enumerate(_lista(fm.get("gastos"))):
            if isinstance(g, dict):
                it[f"{rel}#gastos[{i}]"] = ("gastos", dict(
                    data=data, hora=_txt(g.get("hora")), valor=_num(g.get("valor")),
                    descricao=_txt(g.get("descricao")), categoria=_txt(g.get("categoria"))))
        for i, x in enumerate(_lista(fm.get("leitura"))):
            x = x if isinstance(x, dict) else {"livro": x}
            it[f"{rel}#leitura[{i}]"] = ("consumos", dict(
                data=data, tipo="livro", titulo=_titulo(x.get("livro")), progresso=_txt(x.get("progresso"))))
        for i, x in enumerate(_lista(fm.get("filmes"))):
            nome = x.get("titulo") if isinstance(x, dict) else x
            it[f"{rel}#filmes[{i}]"] = ("consumos", dict(data=data, tipo="filme", titulo=_titulo(nome)))
        for i, x in enumerate(_lista(fm.get("series"))):
            x = x if isinstance(x, dict) else {"serie": x}
            it[f"{rel}#series[{i}]"] = ("consumos", dict(
                data=data, tipo="serie", titulo=_titulo(x.get("serie")),
                episodios=_int(x.get("episodios")), ate=_txt(x.get("ate"))))
    elif tipo in MIDIA:
        extra = {k: v for k, v in fm.items() if k not in ("tipo", "titulo", *CAMPOS_MIDIA)}
        it[rel] = ("midias", dict(
            tipo=tipo, titulo=titulo, titulo_original=_txt(fm.get("titulo_original")), ano=_int(fm.get("ano")),
            status=_txt(fm.get("status")), inicio=_txt(fm.get("inicio")), fim=_txt(fm.get("fim")),
            nota=_num(fm.get("nota")), nota_critica=_txt(fm.get("nota_critica")),
            plataforma=_txt(fm.get("plataforma")), extra=json.dumps(extra, ensure_ascii=False)))
    elif tipo == "projeto":
        extra = {k: v for k, v in fm.items() if k not in ("tipo", "titulo", *CAMPOS_PROJETO)}
        it[rel] = ("projetos", dict(
            titulo=titulo, **{k: _txt(fm.get(k)) for k in CAMPOS_PROJETO},
            extra=json.dumps(extra, ensure_ascii=False)))
    return it


def importar(con, forcar: bool = False) -> dict:
    """Grava as notas novas/alteradas (por hash), as entidades que elas descrevem, e remove o que
    sumiu do vault. Faz commit."""
    # Por enquanto toda nota do banco veio do vault; quando houver outras fontes (F5),
    # filtrar por fonte aqui para não remover notas criadas fora dele.
    vistos, novas, alteradas = set(), 0, 0
    ent = {"novos": 0, "alterados": 0, "apagados": 0}

    def somar(n):
        for k in ent:
            ent[k] += n[k]

    refazer = forcar or db.meta_get(con, "entidades_vault") != VERSAO_ENTIDADES
    existentes = {r["caminho"]: (r["id"], r["hash"]) for r in con.execute("SELECT id, caminho, hash FROM notas")}
    for p in arquivos_do_vault():
        rel = str(p.relative_to(VAULT))
        vistos.add(rel)
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        igual = rel in existentes and existentes[rel][1] == h
        if igual and not refazer:
            continue
        fm, corpo = ler_tolerante(p)
        tipo = fm.get("tipo") if isinstance(fm.get("tipo"), str) else None
        titulo, data = titulo_da_nota(p, fm, corpo), data_da_nota(p, fm, tipo)
        if not igual or forcar:
            st = p.stat()
            _, nova = indexar.gravar_nota(con, dict(
                caminho=rel, pasta=rel.split("/")[0] if "/" in rel else "", tipo=tipo,
                titulo=titulo, data=data, status=fm.get("status"), fm=fm, corpo=corpo,
                links=json.dumps(sorted({m.strip() for m in WIKILINK.findall(corpo + json.dumps(fm, ensure_ascii=False))}),
                                 ensure_ascii=False),
                hash=h, mtime=st.st_mtime, criado=st.st_ctime,
            ))
            novas += nova
            alteradas += not nova
        somar(entidades.sincronizar(con, NOME, rel, itens_da_nota(rel, tipo, titulo, data, fm)))

    removidas = 0
    for rel, (nota_id, _) in existentes.items():
        if rel not in vistos:
            indexar.remover_nota(con, nota_id)
            removidas += 1
    for (rel,) in con.execute("SELECT DISTINCT origem FROM vinculos WHERE fonte = ?", (NOME,)).fetchall():
        if rel not in vistos:
            somar(entidades.sincronizar(con, NOME, rel, {}))
    if any(ent.values()):
        entidades.resolver_consumos(con)
    db.meta_set(con, "entidades_vault", VERSAO_ENTIDADES)
    db.meta_set(con, "indexado_em", time.time())
    con.commit()
    return {"notas": len(vistos), "novas": novas, "alteradas": alteradas, "removidas": removidas,
            "entidades": ent}
