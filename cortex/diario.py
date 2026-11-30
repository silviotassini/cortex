"""Grava métricas no frontmatter da nota diária (e atualiza a nota da mídia citada).

Exemplos (rodar de dentro do projeto cortex):
  uv run python -m cortex.diario sono --acordou 04:30
  uv run python -m cortex.diario --data ontem sono --dormiu 22:30 --qualidade 3
  uv run python -m cortex.diario humor 4
  uv run python -m cortex.diario exercicio natacao --km 0.75 --hora 17:00
  uv run python -m cortex.diario gasto 7.80 "Lanche" --categoria alimentacao --hora 09:22
  uv run python -m cortex.diario leitura "O Avesso da Pele" --progresso "início do cap. 7"
  uv run python -m cortex.diario filme "Monstro Gentil"
  uv run python -m cortex.diario serie "East of Eden" --episodios 1 --ate T1E5
  uv run python -m cortex.diario mostrar
  uv run python -m cortex.diario remover gastos 0

Saída: JSON {"status": "gravado"|"duplicado"|"erro", ...}. Código 1 em erro.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import DoubleQuotedScalarString as Q

from .schema import CATEGORIAS_GASTO, HORA, TIPOS_EXERCICIO
from .config import PASTA_ENTRETENIMENTO, PASTA_TEMPLATES, TZ
from .vault import DIARIO, VAULT, ler, gravar, resolver_midia

ORDEM = ["tipo", "data", "sono", "humor", "exercicio", "gastos", "leitura", "filmes", "series"]
TEMPLATE = VAULT / PASTA_TEMPLATES / "log_diario.md"


class Erro(Exception):
    pass


def resolver_data(s: str | None) -> dt.date:
    hoje = dt.datetime.now(TZ).date()
    if s in (None, "", "hoje"):
        return hoje
    if s == "ontem":
        return hoje - dt.timedelta(days=1)
    return dt.date.fromisoformat(s)


def hora(s: str | None) -> str | None:
    if not s:
        return None
    m = re.match(r"^(\d{1,2})(?:[:h](\d{2})?)?$", s.strip())
    if not m:
        raise Erro(f"horário inválido: {s!r}")
    h = f"{int(m.group(1)):02d}:{m.group(2) or '00'}"
    if not HORA.match(h):
        raise Erro(f"horário inválido: {s!r}")
    return Q(h)  # entre aspas: 04:30 sem aspas vira número em parsers YAML 1.1


def abrir_dia(data: dt.date):
    path = DIARIO / f"{data.isoformat()}.md"
    if not path.exists():
        modelo = TEMPLATE.read_text(encoding="utf-8")
        path.write_text(modelo.replace("{{date:YYYY-MM-DD}}", data.isoformat()), encoding="utf-8")
    fm, corpo = ler(path)
    fm.setdefault("tipo", "diario")
    fm.setdefault("data", data.isoformat())
    return path, fm, corpo


def ordenar(fm: CommentedMap) -> CommentedMap:
    novo = CommentedMap()
    for k in ORDEM + [k for k in fm if k not in ORDEM]:
        if k in fm and fm[k] not in (None, [], {}):
            novo[k] = fm[k]
        elif k in ("tipo", "data"):
            novo[k] = fm.get(k)
    return novo


def lista(fm, chave) -> CommentedSeq:
    if not isinstance(fm.get(chave), list):
        fm[chave] = CommentedSeq()
    return fm[chave]


def item(**kw) -> CommentedMap:
    m = CommentedMap()
    for k, v in kw.items():
        if v not in (None, ""):
            m[k] = v
    return m


def link(path_ou_nome) -> str:
    nome = path_ou_nome.stem if hasattr(path_ou_nome, "stem") else str(path_ou_nome).strip("[]")
    return f"[[{nome}]]"


def atualizar_midia(path, data: dt.date, **mudancas) -> dict:
    """Atualiza status/datas/progresso da nota de mídia; devolve o que mudou."""
    fm, corpo = ler(path)
    mudou = {}
    status = fm.get("status")
    novo_status = mudancas.pop("status", None)
    if novo_status == "concluido" and status != "concluido":
        fm["status"] = "concluido"
        mudou["status"] = "concluido"
        if not fm.get("fim"):
            fm["fim"] = data
            mudou["fim"] = data.isoformat()
    elif novo_status == "em_andamento" and status in (None, "", "quero"):
        fm["status"] = "em_andamento"
        mudou["status"] = "em_andamento"
        if not fm.get("inicio"):  # só marca início quando de fato começou agora
            fm["inicio"] = data
            mudou["inicio"] = data.isoformat()
    for k, v in mudancas.items():
        if v not in (None, "") and fm.get(k) != v:
            fm[k] = v
            mudou[k] = v
    if mudou:
        gravar(path, fm, corpo)
    return mudou


def executar(a) -> dict:
    data = resolver_data(a.data)
    path, fm, corpo = abrir_dia(data)
    r = {"status": "gravado", "data": data.isoformat(), "arquivo": str(path.relative_to(VAULT)),
         "campo": a.cmd}

    if a.cmd == "mostrar":
        r["status"] = "ok"
        r["metricas"] = json.loads(json.dumps({k: fm[k] for k in fm if k not in ("tipo", "data")},
                                              default=str))
        return r

    if a.cmd == "sono":
        sono = fm.get("sono") if isinstance(fm.get("sono"), dict) else CommentedMap()
        novos = item(dormiu=hora(a.dormiu), acordou=hora(a.acordou), qualidade=a.qualidade)
        if not novos:
            raise Erro("informe --acordou, --dormiu ou --qualidade")
        if all(sono.get(k) == v for k, v in novos.items()):
            r["status"] = "duplicado"
        sono.update(novos)
        fm["sono"] = sono
        r["valor"] = dict(sono)

    elif a.cmd == "humor":
        if not 1 <= a.valor <= 5:
            raise Erro("humor deve ser 1–5")
        r["status"] = "duplicado" if fm.get("humor") == a.valor else "gravado"
        fm["humor"] = a.valor
        r["valor"] = a.valor

    elif a.cmd == "exercicio":
        if a.tipo not in TIPOS_EXERCICIO:
            raise Erro(f"tipo deve ser um de {TIPOS_EXERCICIO}")
        km = int(a.km) if a.km is not None and a.km.is_integer() else a.km
        novo = item(tipo=a.tipo, hora=hora(a.hora), distancia_km=km, duracao_min=a.min, obs=a.obs)
        exs = lista(fm, "exercicio")
        if any(dict(e) == dict(novo) for e in exs):
            r["status"] = "duplicado"
        else:
            exs.append(novo)
        r["valor"] = dict(novo)

    elif a.cmd == "gasto":
        if a.categoria not in CATEGORIAS_GASTO:
            raise Erro(f"categoria deve ser uma de {CATEGORIAS_GASTO}")
        valor = round(float(str(a.valor).replace(",", ".")), 2)
        novo = item(valor=valor, descricao=a.descricao, categoria=a.categoria, hora=hora(a.hora))
        gs = lista(fm, "gastos")
        if any(g.get("valor") == valor and g.get("descricao") == a.descricao for g in gs):
            r["status"] = "duplicado"
        else:
            gs.append(novo)
        r["valor"] = dict(novo)

    elif a.cmd == "leitura":
        nota = resolver_midia(a.livro, "livro")
        chave = link(nota or a.livro)
        ls = lista(fm, "leitura")
        existente = next((x for x in ls if x.get("livro") == chave), None)
        if existente is not None:
            if a.progresso:
                existente["progresso"] = a.progresso
        else:
            ls.append(item(livro=chave, progresso=a.progresso))
        r["valor"] = {"livro": chave, "progresso": a.progresso}
        if nota:
            st = "concluido" if a.terminei else "em_andamento"
            r["midia"] = atualizar_midia(nota, data, status=st, progresso=a.progresso)
        else:
            r["aviso"] = f"livro sem nota em {PASTA_ENTRETENIMENTO}/livros: {a.livro}"

    elif a.cmd == "filme":
        nota = resolver_midia(a.titulo, "filme")
        chave = link(nota or a.titulo)
        fs = lista(fm, "filmes")
        if chave in fs:
            r["status"] = "duplicado"
        else:
            fs.append(chave)
        r["valor"] = chave
        if nota:
            st = "em_andamento" if a.comecei else "concluido"
            r["midia"] = atualizar_midia(nota, data, status=st)
        else:
            r["aviso"] = f"filme sem nota em {PASTA_ENTRETENIMENTO}/filmes: {a.titulo}"

    elif a.cmd == "serie":
        nota = resolver_midia(a.titulo, "serie")
        chave = link(nota or a.titulo)
        ss = lista(fm, "series")
        existente = next((x for x in ss if x.get("serie") == chave), None)
        novo = item(serie=chave, episodios=a.episodios, ate=a.ate)
        if existente is not None:
            if all(existente.get(k) == v for k, v in novo.items()):
                r["status"] = "duplicado"
            existente.update(novo)
        else:
            ss.append(novo)
        r["valor"] = dict(novo)
        if nota:
            mud = {}
            m = re.match(r"^T(\d+)E(\d+)$", a.ate or "", re.I)
            if m:
                mud = {"temporada": int(m.group(1)), "episodio": int(m.group(2))}
            st = "concluido" if a.terminei else "em_andamento"
            r["midia"] = atualizar_midia(nota, data, status=st, **mud)
        else:
            r["aviso"] = f"série sem nota em {PASTA_ENTRETENIMENTO}/series: {a.titulo}"

    elif a.cmd == "remover":
        alvo = fm.get(a.chave)
        if alvo is None:
            raise Erro(f"campo {a.chave!r} não existe nesse dia")
        if a.indice is None or not isinstance(alvo, list):
            r["valor"] = json.loads(json.dumps(alvo, default=str))
            del fm[a.chave]
        else:
            r["valor"] = json.loads(json.dumps(alvo.pop(a.indice), default=str))
        r["status"] = "removido"

    gravar(path, ordenar(fm), corpo)
    return r


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cortex.diario", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", help="YYYY-MM-DD, hoje (padrão) ou ontem")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("sono")
    s.add_argument("--acordou")
    s.add_argument("--dormiu", help="hora em que foi dormir na noite deste dia")
    s.add_argument("--qualidade", type=int, choices=range(1, 6))

    s = sub.add_parser("humor")
    s.add_argument("valor", type=int)

    s = sub.add_parser("exercicio")
    s.add_argument("tipo", help=", ".join(TIPOS_EXERCICIO))
    s.add_argument("--km", type=float)
    s.add_argument("--min", type=int)
    s.add_argument("--hora")
    s.add_argument("--obs")

    s = sub.add_parser("gasto")
    s.add_argument("valor")
    s.add_argument("descricao")
    s.add_argument("--categoria", default="outros", help=", ".join(CATEGORIAS_GASTO))
    s.add_argument("--hora")

    s = sub.add_parser("leitura")
    s.add_argument("livro")
    s.add_argument("--progresso")
    s.add_argument("--terminei", action="store_true")

    s = sub.add_parser("filme")
    s.add_argument("titulo")
    s.add_argument("--comecei", action="store_true", help="começou a ver e não terminou")

    s = sub.add_parser("serie")
    s.add_argument("titulo")
    s.add_argument("--episodios", type=int, help="quantos episódios viu no dia (total do dia)")
    s.add_argument("--ate", help="último episódio visto, ex.: T1E5")
    s.add_argument("--terminei", action="store_true")

    sub.add_parser("mostrar")

    s = sub.add_parser("remover")
    s.add_argument("chave", choices=ORDEM[2:])
    s.add_argument("indice", type=int, nargs="?")
    return p


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    try:
        r = executar(a)
        code = 0
    except (Erro, ValueError) as e:
        r, code = {"status": "erro", "erro": str(e)}, 1
    print(json.dumps(r, ensure_ascii=False, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
