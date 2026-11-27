"""Migração única (Fase 1): normaliza o frontmatter de filmes, séries e livros.

uv run python scripts/migrar_entretenimento.py           # mostra o que mudaria
uv run python scripts/migrar_entretenimento.py --aplicar # grava
"""

from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

from ruamel.yaml.comments import CommentedMap, CommentedSeq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortex.schema import CAMPOS_COMUNS, CAMPOS_TIPO  # noqa: E402
from cortex.vault import ENTRETENIMENTO, PASTAS_MIDIA, dump_fm, gravar  # noqa: E402

STATUS = {
    "quero ver": "quero", "quero_ler": "quero", "quero ler": "quero", "planejado": "quero",
    "assistindo": "em_andamento", "lendo": "em_andamento",
    "já vi": "concluido", "concluido": "concluido", "concluído": "concluido",
}
RENOMEAR = {"notaCritica": "nota_critica"}
# Datas confirmadas no diário que divergem/completam a nota.
CORRECOES = {
    "Crônica de uma Morte Anunciada": {"fim": "2026-11-13"},  # diário 13/11 08:16 "Terminei de ler"
}


def parse_leniente(texto: str) -> tuple[dict, str]:
    """Lê frontmatter simples linha a linha (tolera ':' sem aspas e chaves duplicadas)."""
    texto = texto.lstrip("﻿\n ")  # BOM ou linha em branco antes do '---'
    assert texto.startswith("---\n")
    fim = texto.find("\n---", 4)
    linhas, corpo = texto[4:fim].splitlines(), texto[fim + 4:].lstrip("\n")
    fm: dict = {}
    chave = None
    for ln in linhas:
        m = re.match(r"^([A-Za-z_][\w]*):\s?(.*)$", ln)
        if m:
            chave, valor = m.group(1), m.group(2).strip()
            if chave in fm and fm[chave] not in (None, "", []):
                continue  # chave duplicada: mantém a primeira não vazia
            if valor.startswith("[") and valor.endswith("]"):
                fm[chave] = [v.strip().strip("\"'") for v in valor[1:-1].split(",") if v.strip()]
            else:
                fm[chave] = valor.strip("\"'") if valor else None
        elif chave and re.match(r"^\s+-\s+", ln):
            if not isinstance(fm.get(chave), list):
                fm[chave] = []
            fm[chave].append(re.sub(r"^\s+-\s+", "", ln).strip().strip("\"'"))
    return fm, corpo


def generos(v) -> list[str]:
    if not v:
        return []
    itens = v if isinstance(v, list) else re.split(r"\s*/\s*|\s*,\s*", str(v))
    return [i.lstrip("#").strip().lower() for i in itens if i.strip()]


def numero(v):
    if v in (None, ""):
        return None
    try:
        f = float(str(v).replace(",", "."))
        return int(f) if f.is_integer() else f
    except ValueError:
        return v


def migrar(path: Path) -> tuple[CommentedMap, str, list[str]]:
    texto = path.read_text(encoding="utf-8")
    velho, corpo = parse_leniente(texto)
    tipo = {v: k for k, v in PASTAS_MIDIA.items()}[path.parent.name]
    notas = []

    titulo = path.stem.replace(" - ", ": ")  # nome do arquivo é o título em PT
    original = velho.get("titulo") if tipo != "livro" else None
    if tipo == "livro":
        m = re.search(r"Original:\s*\*([^*]+)\*\s*\((\d{4})\)", corpo)
        if m:
            original = m.group(1).strip()
            velho.setdefault("ano", m.group(2))
    if original and original == titulo:
        original = None

    historico = {
        "inicio": re.search(r"\[x\] Comecei a ler ✅ (\d{4}-\d\d-\d\d)", corpo),
        "fim": re.search(r"\[x\] Finalizei leitura ✅ (\d{4}-\d\d-\d\d)", corpo),
    }
    status_velho = (velho.get("status") or "").strip()
    status = STATUS.get(status_velho.lower())
    if status is None:
        notas.append(f"status desconhecido {status_velho!r}")

    nova = CommentedMap()
    nova["tipo"] = tipo
    nova["titulo"] = titulo
    nova["titulo_original"] = original
    nova["ano"] = numero(velho.get("ano"))
    nova["genero"] = CommentedSeq(generos(velho.get("genero")))
    nova["genero"].fa.set_flow_style()
    nova["status"] = status
    for campo in ("inicio", "fim"):
        v = velho.get(campo) or (historico[campo].group(1) if historico[campo] else None)
        nova[campo] = dt.date.fromisoformat(v) if v else None
    nota = numero(velho.get("nota"))
    critica = velho.get("notaCritica") or velho.get("nota_critica")
    if nota is not None and status != "concluido":
        # nas notas de "quero ver", 'nota' era a avaliação de terceiros
        critica, nota = critica or str(nota), None
        notas.append("nota → nota_critica")
    nova["nota"] = nota
    nova["nota_critica"] = critica
    nova["plataforma"] = velho.get("plataforma")
    for campo in CAMPOS_TIPO[tipo]:
        v = velho.get(campo)
        nova[campo] = numero(v) if campo in ("paginas", "temporada", "episodio",
                                             "total_temporadas", "total_episodios") else v
    for k, v in CORRECOES.get(path.stem, {}).items():
        notas.append(f"{k}: {nova.get(k)} → {v} (diário)")
        nova[k] = dt.date.fromisoformat(v) if k in ("inicio", "fim") else v
    if velho.get("tags"):
        tags = CommentedSeq(velho["tags"] if isinstance(velho["tags"], list) else [velho["tags"]])
        tags.fa.set_flow_style()
        nova["tags"] = tags

    ignorados = set(velho) - set(CAMPOS_COMUNS) - set(CAMPOS_TIPO[tipo]) - {"tags", "notaCritica"}
    for k in ignorados:
        nova[k] = velho[k]
        notas.append(f"campo mantido fora do schema: {k}")

    # Remove a linha de status duplicada no corpo (o frontmatter passa a ser a fonte).
    corpo = re.sub(r"^- (\*\*)?Status:(\*\*)?.*\n", "", corpo, flags=re.M)
    return nova, corpo, notas


def main() -> None:
    aplicar = "--aplicar" in sys.argv
    for pasta in PASTAS_MIDIA.values():
        for p in sorted((ENTRETENIMENTO / pasta).glob("*.md")):
            fm, corpo, notas = migrar(p)
            print(f"=== {pasta}/{p.name}")
            if "-v" in sys.argv:
                print(dump_fm(fm))
            for n in notas:
                print(f"  · {n}")
            if aplicar:
                gravar(p, fm, corpo)
    print("\nAPLICADO" if aplicar else "\n(simulação — use --aplicar para gravar)")


if __name__ == "__main__":
    main()
