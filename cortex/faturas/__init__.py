"""Fatura do cartão: importa o PDF, concilia com os gastos já lançados e deixa o resto para você confirmar.

Para cada item da fatura (só dos cartões em `[fatura] cartoes` do cortex.toml):
  conciliado  já existe um gasto lançado com o mesmo valor (ao centavo) e data a até N dias
              (`tolerancia_dias`, padrão 3). Parcela: casa com o "parcela k/n" lançado na data da
              compra, ou com o valor total da compra ("6x R$ 457,78"). Não cria nada.
  provavel    há um gasto parecido (valor a até 5% ou R$ 2, data a até 1 dia, ex.: "(aprox.)"):
              você confirma se é o mesmo (o valor lançado é corrigido para o da fatura) ou não.
  pendente    nenhum gasto corresponde: você inclui (com a categoria sugerida ou outra) ou descarta.
  ignorado    cartão de outra pessoa, ou ajuste de centavos do parcelamento.
Os gastos incluídos daqui ficam só no banco (não vão para o frontmatter do diário) e entram nas
Métricas por categoria. Cada confirmação ensina uma regra estabelecimento → categoria.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from pathlib import Path

from .. import entidades as E
from ..config import FATURA_CARTOES, FATURA_DIAS
from ..schema import CATEGORIAS_GASTO
from . import itau

LEITORES = (itau,)
PALAVRAS = [  # (regex na descrição, categoria): antes da categoria do banco
    (r"(\bBAR\b|\bPUB\b|CHOPP|BEER|BIER|BOTEC|CHURRASC|BURGU?ER|STEAKS?|GRILL|RESTAURANTE|GASTRO|PARRILLA|CERVEJ)",
     "lazer"),
    (r"(NETFLIX|SPOTIFY|YOUTUBE|GOOGLE ONE|APPLE\.COM|PARAMOUNT|HOSTGATOR|SMILES CLUB|MELIMAIS|ABACUS|IOF|ENCARGOS|JUROS|ANUIDADE)", "contas"),
    (r"(ACADEMIA|DROGA|RAIA|HAPVI|FARMAC)", "saude"),
    (r"(POSTO|SHELLBOX|ESTAC|PARK\b|^99\*|UBER)", "transporte"),
    (r"(MERCADOLIVRE|AMAZON|SHOPEE|MAGALU|SHEIN)", "compras"),
]
DO_BANCO = {"Alimentação": "alimentacao", "Veículos": "transporte", "Saúde": "saude", "Vestuário": "compras",
            "Educação": "educacao", "Hobby": "compras", "Turismo E Entretenim": "lazer", "Diversos": "outros"}


class FaturaInvalida(ValueError):
    pass


def padrao(descricao: str) -> str:
    """Chave do estabelecimento para as regras aprendidas: sem números, maiúsculas, espaços únicos."""
    return re.sub(r"\s+", " ", re.sub(r"\d+", "", descricao)).strip().upper()


def sugerir(con, item: dict) -> tuple[str, str]:
    """(categoria, origem): regra aprendida → palavras-chave → categoria do banco → outros."""
    r = con.execute("SELECT categoria FROM regras_categoria WHERE padrao = ?", (padrao(item["descricao"]),)).fetchone()
    if r:
        return r[0], "regra"
    for exp, cat in PALAVRAS:
        if re.search(exp, item["descricao"], re.I):
            return cat, "palavra"
    return DO_BANCO.get(item.get("categoria_banco") or "", "outros"), "banco"


def aprender(con, descricao: str, categoria: str) -> None:
    con.execute("INSERT INTO regras_categoria VALUES (?, ?, 1, ?) ON CONFLICT(padrao) DO UPDATE SET "
                "categoria = excluded.categoria, vezes = vezes + 1, atualizado = excluded.atualizado",
                (padrao(descricao), categoria, E.agora()))


def _dias(a: str, b: str) -> int:
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)


def _candidatos(con, item: dict, usados: set) -> list:
    """Gastos lançados perto da data do item que ainda não estão ligados a outro item de fatura."""
    d = dt.date.fromisoformat(item["data"])
    janela = (d - dt.timedelta(days=FATURA_DIAS)).isoformat(), (d + dt.timedelta(days=FATURA_DIAS)).isoformat()
    linhas = con.execute(
        "SELECT g.* FROM gastos g WHERE g.apagado IS NULL AND g.data BETWEEN ? AND ? AND NOT EXISTS ("
        "SELECT 1 FROM fatura_itens f WHERE f.gasto_id = g.id AND f.situacao IN ('conciliado', 'provavel', 'incluido') "
        "AND COALESCE(f.motivo, '') != 'total do parcelamento') ORDER BY g.data, g.rowid", janela).fetchall()
    pix = "PIX" in item["descricao"].upper()
    return [g for g in linhas if g["id"] not in usados and (g["categoria"] != "transferencia" or pix)]


def _escolher(cands: list, item: dict):
    """O mais próximo na data; entre parcelas iguais, o que cita "k/n" na descrição."""
    marca = f"{item['parcela']}/{item['parcelas']}" if item.get("parcela") else None
    return min(cands, key=lambda g: (not (marca and marca in (g["descricao"] or "")), _dias(g["data"], item["data"])))


def _conciliar(con, itens: list[dict]) -> None:
    """Define situacao/gasto_id/motivo de cada item (em memória), em passadas do mais certo ao menos."""
    usados: set = set()
    meus = set(FATURA_CARTOES)
    abertos = []
    for it in itens:
        if it["cartao"] not in meus:
            it.update(situacao="ignorado", motivo=f"cartão de outra pessoa (final {it['cartao']})")
        elif it["valor"] < 0 and abs(it["valor"]) < 1:
            it.update(situacao="ignorado", motivo="ajuste de centavos do parcelamento")
        else:
            abertos.append(it)
    # 1) valor exato ao centavo, data a até FATURA_DIAS
    for it in abertos:
        cands = [g for g in _candidatos(con, it, usados) if abs(g["valor"] - it["valor"]) < 0.005]
        if cands:
            g = _escolher(cands, it)
            usados.add(g["id"])
            it.update(situacao="conciliado", gasto_id=g["id"], motivo="mesmo valor e data próxima",
                      categoria=g["categoria"], categoria_origem="gasto")
    # 2) parcela coberta pelo lançamento do valor total da compra
    for it in (i for i in abertos if "situacao" not in i and i.get("parcelas")):
        total = it["valor"] * it["parcelas"]
        cands = [g for g in _candidatos(con, it, set()) if abs(g["valor"] - total) <= 0.05 * it["parcelas"]]
        if cands:
            g = _escolher(cands, it)
            it.update(situacao="conciliado", gasto_id=g["id"], motivo="total do parcelamento",
                      categoria=g["categoria"], categoria_origem="gasto")
    # 3) parecido: você confirma
    for it in (i for i in abertos if "situacao" not in i and i["valor"] > 0):
        cands = [g for g in _candidatos(con, it, usados)
                 if abs(g["valor"] - it["valor"]) <= max(2.0, 0.05 * it["valor"]) and _dias(g["data"], it["data"]) <= 1]
        if cands:
            g = min(cands, key=lambda g: (abs(g["valor"] - it["valor"]), _dias(g["data"], it["data"])))
            usados.add(g["id"])
            it.update(situacao="provavel", gasto_id=g["id"], motivo="valor parecido na mesma data")
    for it in abertos:
        if "situacao" not in it:
            it.update(situacao="pendente")


def ler(pdf: Path, senha: str | None = None) -> dict:
    erros = []
    for leitor in LEITORES:
        try:
            return leitor.ler(pdf, senha)
        except itau.FaturaIlegivel as e:
            erros.append(f"{leitor.BANCO}: {e}")
    raise FaturaInvalida("; ".join(erros))


def importar(con, pdf: Path, simular: bool = False, senha: str | None = None) -> dict:
    """Lê a fatura, concilia e grava (itens pendentes esperam confirmação). Faz commit, ou desfaz
    tudo com `simular`. `senha`: do PDF protegido (usada só na leitura, não é guardada)."""
    if not FATURA_CARTOES:
        raise FaturaInvalida('configure os seus cartões no cortex.toml: [fatura] cartoes = ["1234", …]')
    h = hashlib.sha256(Path(pdf).read_bytes()).hexdigest()
    ja = con.execute("SELECT id, vencimento FROM faturas WHERE arquivo_hash = ?", (h,)).fetchone()
    if ja:
        raise FaturaInvalida(f"esta fatura já foi importada (vencimento {ja['vencimento']})")
    dados = ler(Path(pdf), senha)
    if con.execute("SELECT 1 FROM faturas WHERE banco = ? AND vencimento = ?",
                   (dados["banco"], dados["vencimento"])).fetchone():
        raise FaturaInvalida(f"já há uma fatura {dados['banco']} com vencimento {dados['vencimento']}")
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    try:
        fid = E.uuid7()
        con.execute("INSERT INTO faturas VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (fid, dados["banco"], dados["emissao"], dados["vencimento"], dados["total"], h, E.agora()))
        itens = dados["itens"]
        _conciliar(con, itens)
        for it in itens:
            if it["situacao"] in ("pendente", "provavel"):
                it["categoria"], it["categoria_origem"] = sugerir(con, it)
            elif it["situacao"] == "conciliado":
                aprender(con, it["descricao"], it["categoria"])
            con.execute(
                "INSERT INTO fatura_itens (id, fatura_id, cartao, titular, secao, data, descricao, valor, parcela, "
                "parcelas, categoria_banco, categoria, categoria_origem, situacao, gasto_id, motivo) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (E.uuid7(), fid, it["cartao"], it["titular"], it["secao"], it["data"], it["descricao"], it["valor"],
                 it["parcela"], it["parcelas"], it["categoria_banco"], it.get("categoria"), it.get("categoria_origem"),
                 it["situacao"], it.get("gasto_id"), it.get("motivo")))
        r = resumo(con, fid)
    except BaseException:
        con.rollback()
        raise
    if simular:
        con.rollback()
        r["simulacao"] = True
    else:
        con.commit()
    return r


def resumo(con, fatura_id: str) -> dict:
    f = con.execute("SELECT * FROM faturas WHERE id = ?", (fatura_id,)).fetchone()
    cont = {s: (n, round(v, 2)) for s, n, v in con.execute(
        "SELECT situacao, count(*), sum(valor) FROM fatura_itens WHERE fatura_id = ? GROUP BY 1", (fatura_id,))}
    meus = con.execute("SELECT round(sum(valor), 2) FROM fatura_itens WHERE fatura_id = ? AND "
                       "COALESCE(motivo, '') NOT LIKE 'cartão de outra pessoa%'", (fatura_id,)).fetchone()[0] or 0
    por_cat: dict[str, float] = {}
    for cat, v in con.execute("SELECT categoria, sum(valor) FROM fatura_itens WHERE fatura_id = ? AND situacao IN "
                              "('conciliado', 'incluido', 'pendente', 'provavel') GROUP BY 1", (fatura_id,)):
        por_cat[cat or "outros"] = round(v, 2)
    return {"fatura": fatura_id, "banco": f["banco"], "vencimento": f["vencimento"], "total_fatura": f["total"],
            "seus_cartoes": meus, **{s: {"itens": n, "valor": v} for s, (n, v) in cont.items()},
            "por_categoria": dict(sorted(por_cat.items(), key=lambda x: -x[1])),
            "a_revisar": sum(cont.get(s, (0, 0))[0] for s in ("pendente", "provavel"))}


def faturas(con) -> list[dict]:
    return [resumo(con, r[0]) for r in con.execute("SELECT id FROM faturas ORDER BY vencimento DESC")]


def a_revisar(con, fatura_id: str | None = None) -> list[dict]:
    """Itens pendentes e prováveis (com o gasto lançado que parece ser o mesmo)."""
    sql = ("SELECT i.*, g.data AS g_data, g.hora AS g_hora, g.valor AS g_valor, g.descricao AS g_descricao, "
           "g.categoria AS g_categoria FROM fatura_itens i LEFT JOIN gastos g ON g.id = i.gasto_id "
           "WHERE i.situacao IN ('pendente', 'provavel')")
    args: tuple = ()
    if fatura_id:
        sql, args = sql + " AND i.fatura_id = ?", (fatura_id,)
    return [dict(r) for r in con.execute(sql + " ORDER BY i.situacao DESC, i.data, i.descricao", args)]


# ---------------------------------------------------------------- confirmações (sem commit)

def _item(con, item_id: str, situacoes: tuple):
    it = con.execute("SELECT * FROM fatura_itens WHERE id = ?", (item_id,)).fetchone()
    if not it:
        raise FaturaInvalida("item da fatura não encontrado")
    if it["situacao"] not in situacoes:
        raise FaturaInvalida(f"o item já está {it['situacao']}")
    return it


def incluir(con, item_id: str, categoria: str | None = None, origem: str = "web") -> str:
    """Cria o gasto a partir do item (pendente, ou provável que não era o mesmo). Devolve o id do gasto."""
    it = _item(con, item_id, ("pendente", "provavel"))
    categoria = categoria or it["categoria"] or "outros"
    if categoria not in CATEGORIAS_GASTO:
        raise FaturaInvalida(f"categoria deve ser uma de {CATEGORIAS_GASTO}")
    descricao = it["descricao"] + (f" - parcela {it['parcela']}/{it['parcelas']}" if it["parcela"] else "")
    gasto = E.inserir(con, "gastos", {"data": it["data"], "valor": it["valor"], "descricao": descricao,
                                      "categoria": categoria}, origem)
    mudou = categoria != it["categoria"]
    con.execute("UPDATE fatura_itens SET situacao = 'incluido', gasto_id = ?, categoria = ?, categoria_origem = ? "
                "WHERE id = ?", (gasto, categoria, "voce" if mudou else it["categoria_origem"], item_id))
    aprender(con, it["descricao"], categoria)
    return gasto


def descartar(con, item_id: str) -> None:
    _item(con, item_id, ("pendente", "provavel"))
    con.execute("UPDATE fatura_itens SET situacao = 'descartado', gasto_id = NULL WHERE id = ?", (item_id,))


def e_o_mesmo(con, item_id: str, origem: str = "web") -> None:
    """Provável confirmado: concilia e corrige o gasto lançado para o valor exato da fatura."""
    it = _item(con, item_id, ("provavel",))
    g = E.ler(con, "gastos", it["gasto_id"])
    E.alterar(con, "gastos", g["id"], {"valor": it["valor"]}, origem)
    con.execute("UPDATE fatura_itens SET situacao = 'conciliado', categoria = ?, categoria_origem = 'gasto', "
                "motivo = 'confirmado por você' WHERE id = ?", (g["categoria"], item_id))
    aprender(con, it["descricao"], g["categoria"])


def nao_e_o_mesmo(con, item_id: str) -> None:
    """Provável recusado: o item vira pendente (incluir ou descartar)."""
    _item(con, item_id, ("provavel",))
    con.execute("UPDATE fatura_itens SET situacao = 'pendente', gasto_id = NULL, motivo = NULL WHERE id = ?", (item_id,))


def incluir_pendentes(con, fatura_id: str, origem: str = "web") -> int:
    """Inclui todos os pendentes (não os prováveis) com a categoria sugerida."""
    ids = [r[0] for r in con.execute("SELECT id FROM fatura_itens WHERE fatura_id = ? AND situacao = 'pendente'",
                                     (fatura_id,))]
    for i in ids:
        incluir(con, i, origem=origem)
    return len(ids)


def cli(con, args) -> int:
    """`cortex fatura …` (o Hermes usa estes comandos). Saída em JSON."""
    import json

    def sai(x, code=0):
        print(json.dumps(x, ensure_ascii=False, indent=1, default=str))
        return code

    try:
        if args.acao == "importar":
            return sai(importar(con, Path(args.arquivo).expanduser(), simular=args.simular, senha=args.senha))
        if args.acao == "listar":
            return sai(faturas(con))
        if args.acao == "revisar":
            return sai([{"id": i["id"][-8:], "situacao": i["situacao"], "data": i["data"], "descricao": i["descricao"],
                         "valor": i["valor"], "parcela": f"{i['parcela']}/{i['parcelas']}" if i["parcela"] else None,
                         "categoria_sugerida": i["categoria"],
                         "parece_ser": (f"{i['g_descricao']} · {i['g_valor']} em {i['g_data']}"
                                        if i["situacao"] == "provavel" else None)} for i in a_revisar(con)])
        con.execute("BEGIN IMMEDIATE")
        try:
            if args.acao == "incluir-novos":
                ultima = con.execute("SELECT id FROM faturas ORDER BY vencimento DESC LIMIT 1").fetchone()
                if not ultima:
                    raise FaturaInvalida("nenhuma fatura importada")
                r = {"incluidos": incluir_pendentes(con, ultima[0], origem="cli")}
            else:
                item = _por_id(con, args.item)
                if args.acao == "incluir":
                    r = {"gasto": incluir(con, item, args.categoria, origem="cli")}
                else:
                    {"descartar": descartar, "diferente": nao_e_o_mesmo}.get(args.acao, lambda c, i: None)(con, item)
                    if args.acao == "mesmo":
                        e_o_mesmo(con, item, origem="cli")
                    elif args.acao == "desfazer":
                        desfazer(con, item, origem="cli")
                    r = {}
            con.commit()
        except BaseException:
            con.rollback()
            raise
        return sai({"status": "ok", "acao": args.acao, **r})
    except (FaturaInvalida, ValueError) as e:
        return sai({"status": "erro", "erro": str(e)}, 1)


def _por_id(con, parte: str) -> str:
    achados = [r[0] for r in con.execute("SELECT id FROM fatura_itens WHERE id LIKE ? OR id LIKE ?",
                                         (f"{parte}%", f"%{parte}"))]
    if len(achados) != 1:
        raise FaturaInvalida(f"id {parte!r}: {'nenhum item' if not achados else 'ambíguo'}")
    return achados[0]


def desfazer(con, item_id: str, origem: str = "web") -> None:
    """Volta um item incluído ou descartado para pendente (apaga o gasto criado a partir dele)."""
    it = _item(con, item_id, ("incluido", "descartado"))
    if it["situacao"] == "incluido" and it["gasto_id"]:
        E.apagar(con, "gastos", it["gasto_id"], origem)
    con.execute("UPDATE fatura_itens SET situacao = 'pendente', gasto_id = NULL WHERE id = ?", (item_id,))

