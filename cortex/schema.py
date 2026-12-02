"""Schema canônico das notas do vault e validador.

Uso: uv run python -m cortex.schema   (código de saída 1 se houver erros)
"""

from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

from .vault import DIARIO, ENTRETENIMENTO, PASTAS_MIDIA, PROJETOS, ler

STATUS_MIDIA = ("quero", "em_andamento", "concluido", "abandonado")
STATUS_PROJETO = ("ideia", "ativo", "pausado", "concluido", "descartado")

# Campos de entretenimento, na ordem em que aparecem no frontmatter.
CAMPOS_COMUNS = ["tipo", "titulo", "titulo_original", "ano", "genero", "status",
                 "inicio", "fim", "nota", "nota_critica", "plataforma"]
CAMPOS_TIPO = {
    "filme": ["diretor"],
    "serie": ["criador", "diretor", "temporada", "episodio", "total_temporadas", "total_episodios"],
    "livro": ["autor", "paginas", "progresso"],
}

TIPOS_EXERCICIO = ("corrida", "natacao", "musculacao", "pilates", "bicicleta", "caminhada", "outro")
CATEGORIAS_GASTO = ("alimentacao", "lazer", "contas", "saude", "compras", "casa",
                    "transporte", "educacao", "transferencia", "outros")
HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _data_ok(v) -> bool:
    if v in (None, ""):
        return True
    if isinstance(v, dt.date):
        return True
    try:
        dt.date.fromisoformat(str(v))
        return True
    except ValueError:
        return False


def _nota_ok(v, maximo: int) -> bool:
    return v in (None, "") or (isinstance(v, (int, float)) and 0 <= v <= maximo)


def validar_midia(path: Path) -> list[tuple[str, str]]:
    """Retorna [(nivel, mensagem)] com nivel em {'erro', 'aviso'}."""
    fm, _ = ler(path)
    out = []
    tipo = fm.get("tipo")
    esperado = {v: k for k, v in PASTAS_MIDIA.items()}[path.parent.name]
    if tipo != esperado:
        out.append(("erro", f"tipo={tipo!r}, esperado {esperado!r}"))
    if not fm.get("titulo"):
        out.append(("erro", "sem titulo"))
    if fm.get("status") not in STATUS_MIDIA:
        out.append(("erro", f"status inválido {fm.get('status')!r}"))
    g = fm.get("genero")
    if g not in (None, "") and not isinstance(g, list):
        out.append(("erro", "genero deve ser lista"))
    for campo in ("inicio", "fim"):
        if not _data_ok(fm.get(campo)):
            out.append(("erro", f"{campo} não é data YYYY-MM-DD: {fm.get(campo)!r}"))
    if not _nota_ok(fm.get("nota"), 10):
        out.append(("erro", f"nota deve ser 0–10: {fm.get('nota')!r}"))
    if fm.get("status") == "concluido" and not fm.get("fim"):
        out.append(("aviso", "concluido sem data de fim"))
    if fm.get("status") == "em_andamento" and not fm.get("inicio") and tipo == "livro":
        out.append(("aviso", "em_andamento sem data de inicio"))
    conhecidos = set(CAMPOS_COMUNS) | set(CAMPOS_TIPO.get(tipo, [])) | {"tags", "capa"}
    extras = [k for k in fm if k not in conhecidos]
    if extras:
        out.append(("aviso", f"campos fora do schema: {', '.join(extras)}"))
    return out


def validar_diario(path: Path) -> list[tuple[str, str]]:
    fm, _ = ler(path)
    out = []
    if fm.get("tipo") != "diario":
        out.append(("erro", "tipo deve ser 'diario'"))
    if str(fm.get("data")) != path.stem:
        out.append(("erro", f"data {fm.get('data')!r} difere do nome do arquivo"))
    sono = fm.get("sono") or {}
    for k in ("dormiu", "acordou"):
        if sono.get(k) and not HORA.match(str(sono[k])):
            out.append(("erro", f"sono.{k} deve ser HH:MM"))
    if not _nota_ok(sono.get("qualidade"), 5):
        out.append(("erro", "sono.qualidade deve ser 1–5"))
    if not _nota_ok(fm.get("humor"), 5):
        out.append(("erro", "humor deve ser 1–5"))
    peso = fm.get("peso")
    if peso not in (None, "") and not isinstance(peso, (int, float)):
        out.append(("erro", f"peso deve ser numérico: {peso!r}"))
    for e in fm.get("exercicio") or []:
        if e.get("tipo") not in TIPOS_EXERCICIO:
            out.append(("erro", f"exercicio.tipo inválido {e.get('tipo')!r}"))
    for g in fm.get("gastos") or []:
        if g.get("valor") is not None and not isinstance(g["valor"], (int, float)):
            out.append(("erro", f"gasto com valor não numérico {g.get('valor')!r}"))
        if g.get("categoria") not in CATEGORIAS_GASTO:
            out.append(("erro", f"gasto.categoria inválida {g.get('categoria')!r}"))
    for lista in ("exercicio", "gastos"):  # o id liga o item ao registro do banco (F3)
        ids = [str(x.get("id")) for x in fm.get(lista) or [] if isinstance(x, dict) and x.get("id")]
        for repetido in sorted({i for i in ids if ids.count(i) > 1}):
            out.append(("erro", f"{lista}: id {repetido} repetido (item copiado?) — apague o id da cópia"))
    return out


def validar_projeto(path: Path) -> list[tuple[str, str]]:
    fm, _ = ler(path)
    out = []
    if fm.get("tipo") != "projeto":
        out.append(("erro", "tipo deve ser 'projeto'"))
    if fm.get("status") not in STATUS_PROJETO:
        out.append(("erro", f"status inválido {fm.get('status')!r}"))
    if fm.get("prioridade") not in (None, "", "baixa", "media", "alta"):
        out.append(("erro", f"prioridade inválida {fm.get('prioridade')!r}"))
    for campo in ("inicio", "prazo"):
        if not _data_ok(fm.get(campo)):
            out.append(("erro", f"{campo} não é data YYYY-MM-DD"))
    return out


def main() -> int:
    erros = avisos = 0
    alvos = [p for pasta in PASTAS_MIDIA.values() for p in sorted((ENTRETENIMENTO / pasta).glob("*.md"))]
    alvos += sorted(DIARIO.glob("*.md"))
    alvos += sorted(PROJETOS.glob("*.md"))
    for p in alvos:
        fn = (validar_diario if p.parent == DIARIO else
              validar_projeto if p.parent == PROJETOS else validar_midia)
        try:
            resultado = fn(p)
        except Exception as e:  # YAML inválido, chave duplicada etc.
            resultado = [("erro", f"frontmatter ilegível: {str(e).splitlines()[0]}")]
        for nivel, msg in resultado:
            print(f"{nivel.upper():5} {p.relative_to(p.parents[1])}: {msg}")
            erros += nivel == "erro"
            avisos += nivel == "aviso"
    print(f"\n{len(alvos)} notas verificadas — {erros} erros, {avisos} avisos")
    return 1 if erros else 0


if __name__ == "__main__":
    sys.exit(main())
