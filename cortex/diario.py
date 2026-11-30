"""Grava métricas do diário no banco (o dono) e as reflete no frontmatter da nota diária.

Com o vault ligado, a nota do dia é sincronizada antes (para trazer edições feitas à mão) e
depois da gravação, e a nota da obra citada (leitura, filme, série) tem status/progresso
atualizados. Sem vault, grava só no banco.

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
  uv run python -m cortex.diario remover gastos 0      # índice na ordem do `mostrar`

Saída: JSON {"status": "gravado"|"duplicado"|"erro", ...}. Código 1 em erro.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys

from ruamel.yaml.scalarstring import DoubleQuotedScalarString as Q

from . import db, entidades as E
from .config import PASTA_ENTRETENIMENTO, TZ
from .schema import CATEGORIAS_GASTO, HORA, TIPOS_EXERCICIO
from .vault import gravar, ler, normalizar, resolver_midia

ORDEM = ["tipo", "data", "sono", "humor", "exercicio", "gastos", "leitura", "filmes", "series"]
LISTA = {"exercicio": "exercicios", "gastos": "gastos", "leitura": "livro", "filmes": "filme", "series": "serie"}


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


def item(**kw) -> dict:
    return {k: v for k, v in kw.items() if v not in (None, "")}


def link(path_ou_nome) -> str:
    return f"[[{nome_da_obra(path_ou_nome)}]]"


def nome_da_obra(path_ou_nome) -> str:
    return path_ou_nome.stem if hasattr(path_ou_nome, "stem") else str(path_ou_nome).strip().strip("[]")


def atualizar_midia(path, data: dt.date, **mudancas) -> dict:
    """Atualiza status/datas/progresso da nota de mídia; devolve o que mudou.
    (A nota da obra ainda é a dona desses dados: passa para o banco na F4.)"""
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


# ---------------------------------------------------------------- registros do dia no banco

def _linhas(con, tabela: str, data: str, **filtro) -> list:
    onde = "".join(f" AND {k} = ?" for k in filtro)
    return con.execute(f"SELECT * FROM {tabela} WHERE data = ? AND apagado IS NULL{onde} ORDER BY rowid",
                       (data, *filtro.values())).fetchall()


def _dia(con, data: str, origem: str) -> str:
    """id do registro de `dias` da data (cria se não houver)."""
    linhas = _linhas(con, "dias", data)
    return linhas[0]["id"] if linhas else E.inserir(con, "dias", {"data": data}, origem)


def _consumo(con, data: str, tipo: str, titulo: str):
    alvo = normalizar(titulo)
    return next((r for r in _linhas(con, "consumos", data, tipo=tipo) if normalizar(r["titulo"]) == alvo), None)


def _como_frontmatter(chave: str, r) -> dict | str:
    """Registro do banco no formato do item do frontmatter (saída do `remover`)."""
    if chave == "exercicio":
        return item(tipo=r["tipo"], hora=r["hora"], distancia_km=r["distancia_km"], duracao_min=r["duracao_min"],
                    obs=r["obs"])
    if chave == "gastos":
        return item(valor=r["valor"], descricao=r["descricao"], categoria=r["categoria"], hora=r["hora"])
    if chave == "filmes":
        return link(r["titulo"])
    if chave == "leitura":
        return item(livro=link(r["titulo"]), progresso=r["progresso"])
    return item(serie=link(r["titulo"]), episodios=r["episodios"], ate=r["ate"])


def _vault_ligado() -> bool:
    from .conectores import estado
    return estado("vault")[0]


def executar(a, con=None, origem: str = "cli") -> dict:
    """Grava no banco (dono das métricas do diário) e, com o vault ligado, sincroniza o
    frontmatter da nota do dia. Tudo numa transação: se algo falhar, nada fica gravado."""
    data = resolver_data(a.data)
    proprio = con is None
    con = con or db.conectar()
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    try:
        r = _executar(con, a, data, origem)
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        if proprio:
            con.close()
    return r


def _executar(con, a, data: dt.date, origem: str) -> dict:
    from .conectores import vault as cv

    d = data.isoformat()
    vault = _vault_ligado()
    if vault:  # primeiro traz edições manuais do frontmatter, para não sobrescrevê-las
        cv.sincronizar_data(con, d)
    r = {"status": "gravado", "data": d, "arquivo": None, "campo": a.cmd}
    midia = None  # (nota da obra, mudanças) para atualizar depois

    if a.cmd == "mostrar":
        from .consultas import dias_registrados
        r["status"] = "ok"
        dias = dias_registrados(con, d, d)
        r["metricas"] = dias[0][2] if dias else {}
        if vault:
            r["arquivo"] = str(cv.vault_diario.arquivo_da_data(con, d).relative_to(cv.VAULT))
        return r

    if a.cmd == "sono":
        dia = E.ler(con, "dias", _dia(con, d, origem))
        novos = item(dormiu=hora(a.dormiu), acordou=hora(a.acordou), sono_qualidade=a.qualidade)
        if not novos:
            raise Erro("informe --acordou, --dormiu ou --qualidade")
        if all(dia[k] == v for k, v in novos.items()):
            r["status"] = "duplicado"
        E.alterar(con, "dias", dia["id"], novos, origem)
        dia = E.ler(con, "dias", dia["id"])
        r["valor"] = item(dormiu=dia["dormiu"], acordou=dia["acordou"], qualidade=dia["sono_qualidade"])

    elif a.cmd == "humor":
        if not 1 <= a.valor <= 5:
            raise Erro("humor deve ser 1–5")
        dia = E.ler(con, "dias", _dia(con, d, origem))
        r["status"] = "duplicado" if dia["humor"] == a.valor else "gravado"
        E.alterar(con, "dias", dia["id"], {"humor": a.valor}, origem)
        r["valor"] = a.valor

    elif a.cmd == "exercicio":
        if a.tipo not in TIPOS_EXERCICIO:
            raise Erro(f"tipo deve ser um de {TIPOS_EXERCICIO}")
        km = int(a.km) if a.km is not None and a.km.is_integer() else a.km
        novo = item(tipo=a.tipo, hora=hora(a.hora), distancia_km=km, duracao_min=a.min, obs=a.obs)
        _dia(con, d, origem)
        v = E.normal("exercicios", {"data": d, **novo})
        if any(E.valores_de("exercicios", x) == v for x in _linhas(con, "exercicios", d)):
            r["status"] = "duplicado"
        else:
            E.inserir(con, "exercicios", v, origem)
        r["valor"] = novo

    elif a.cmd == "gasto":
        if a.categoria not in CATEGORIAS_GASTO:
            raise Erro(f"categoria deve ser uma de {CATEGORIAS_GASTO}")
        valor = round(float(str(a.valor).replace(",", ".")), 2)
        novo = item(valor=valor, descricao=a.descricao, categoria=a.categoria, hora=hora(a.hora))
        _dia(con, d, origem)
        if any(g["valor"] == valor and g["descricao"] == a.descricao for g in _linhas(con, "gastos", d)):
            r["status"] = "duplicado"
        else:
            E.inserir(con, "gastos", {"data": d, **novo}, origem)
        r["valor"] = novo

    elif a.cmd in ("leitura", "filme", "serie"):
        tipo = {"leitura": "livro"}.get(a.cmd, a.cmd)
        nome = a.livro if a.cmd == "leitura" else a.titulo
        nota = resolver_midia(nome, tipo) if vault else None
        titulo = nome_da_obra(nota or nome)
        _dia(con, d, origem)
        atual = _consumo(con, d, tipo, titulo)
        if a.cmd == "leitura":
            novo = item(progresso=a.progresso)
            r["valor"] = {"livro": link(titulo), "progresso": a.progresso}
            st = "concluido" if a.terminei else "em_andamento"
            mud = {"progresso": a.progresso}
        elif a.cmd == "filme":
            novo = {}
            r["valor"] = link(titulo)
            st, mud = ("em_andamento" if a.comecei else "concluido"), {}
        else:
            novo = item(episodios=a.episodios, ate=a.ate)
            r["valor"] = {"serie": link(titulo), **novo}
            st = "concluido" if a.terminei else "em_andamento"
            m = re.match(r"^T(\d+)E(\d+)$", a.ate or "", re.I)
            mud = {"temporada": int(m.group(1)), "episodio": int(m.group(2))} if m else {}
        if atual is None:
            E.inserir(con, "consumos", {"data": d, "tipo": tipo, "titulo": titulo, **novo}, origem)
        elif not E.alterar(con, "consumos", atual["id"], novo, origem) and a.cmd != "leitura":
            r["status"] = "duplicado"
        if nota:
            midia = (nota, st, mud)
        elif vault:
            pasta = {"livro": "livros", "filme": "filmes", "serie": "series"}[tipo]
            r["aviso"] = f"{a.cmd if a.cmd != 'leitura' else 'livro'} sem nota em {PASTA_ENTRETENIMENTO}/{pasta}: {nome}"

    elif a.cmd == "remover":
        if a.chave in ("sono", "humor"):
            linhas = _linhas(con, "dias", d)
            dia = linhas[0] if linhas else None
            campos = ("dormiu", "acordou", "sono_qualidade") if a.chave == "sono" else ("humor",)
            if dia is None or all(dia[k] is None for k in campos):
                raise Erro(f"campo {a.chave!r} não existe nesse dia")
            r["valor"] = (item(dormiu=dia["dormiu"], acordou=dia["acordou"], qualidade=dia["sono_qualidade"])
                          if a.chave == "sono" else dia["humor"])
            E.alterar(con, "dias", dia["id"], dict.fromkeys(campos), origem)
        else:
            alvo = LISTA[a.chave]
            linhas = (_linhas(con, alvo, d) if alvo in ("exercicios", "gastos")
                      else _linhas(con, "consumos", d, tipo=alvo))
            if not linhas:
                raise Erro(f"campo {a.chave!r} não existe nesse dia")
            if a.indice is None:
                escolhidas = linhas
                r["valor"] = [_como_frontmatter(a.chave, x) for x in linhas]
            else:
                try:
                    escolhidas = [linhas[a.indice]]
                except IndexError:
                    raise Erro(f"{a.chave} tem {len(linhas)} itens nesse dia (índice começa em 0)") from None
                r["valor"] = _como_frontmatter(a.chave, escolhidas[0])
            for x in escolhidas:
                E.apagar(con, "exercicios" if alvo == "exercicios" else "gastos" if alvo == "gastos" else "consumos",
                         x["id"], origem)
        r["status"] = "removido"

    if vault:
        r["arquivo"] = cv.sincronizar_data(con, d)["arquivo"]
        if midia:
            nota, st, mud = midia
            r["midia"] = atualizar_midia(nota, data, status=st, **mud)
            cv.importar_arquivo(con, nota)
    E.resolver_consumos(con)
    return json.loads(json.dumps(r, default=str))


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
