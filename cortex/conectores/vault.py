"""Conector do vault Obsidian: lê as notas `.md` e grava na tabela `notas` (importação incremental).

Hoje o vault é o dono das notas: o banco só espelha. A exportação (banco → frontmatter) entra
na F3 do plano (docs/wiki/11-banco-central.md).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time
from pathlib import Path

from .. import db, indexar
from ..config import IGNORAR_PASTAS, IGNORAR_SUFIXOS, VAULT
from ..vault import ler

NOME = "vault"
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


def importar(con, forcar: bool = False) -> dict:
    """Grava as notas novas/alteradas (por hash) e remove as que sumiram do vault. Faz commit."""
    # Por enquanto toda nota do banco veio do vault; quando houver outras fontes (F5),
    # filtrar por fonte aqui para não remover notas criadas fora dele.
    vistos, novas, alteradas = set(), 0, 0
    existentes = {r["caminho"]: (r["id"], r["hash"]) for r in con.execute("SELECT id, caminho, hash FROM notas")}
    for p in arquivos_do_vault():
        rel = str(p.relative_to(VAULT))
        vistos.add(rel)
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        if not forcar and rel in existentes and existentes[rel][1] == h:
            continue
        fm, corpo = ler_tolerante(p)
        tipo = fm.get("tipo") if isinstance(fm.get("tipo"), str) else None
        st = p.stat()
        _, nova = indexar.gravar_nota(con, dict(
            caminho=rel, pasta=rel.split("/")[0] if "/" in rel else "", tipo=tipo,
            titulo=titulo_da_nota(p, fm, corpo), data=data_da_nota(p, fm, tipo), status=fm.get("status"),
            fm=fm, corpo=corpo,
            links=json.dumps(sorted({m.strip() for m in WIKILINK.findall(corpo + json.dumps(fm, ensure_ascii=False))}),
                             ensure_ascii=False),
            hash=h, mtime=st.st_mtime, criado=st.st_ctime,
        ))
        novas += nova
        alteradas += not nova

    removidas = 0
    for rel, (nota_id, _) in existentes.items():
        if rel not in vistos:
            indexar.remover_nota(con, nota_id)
            removidas += 1
    db.meta_set(con, "indexado_em", time.time())
    con.commit()
    return {"notas": len(vistos), "novas": novas, "alteradas": alteradas, "removidas": removidas}
