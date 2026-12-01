"""Leitor da fatura do cartão Itaú (PDF).

O PDF tem duas colunas por página e um bloco por cartão ("NOME (final 1234)"), cada um com o
seu total ("Lançamentos no cartão (final 1234) 999,99"). O texto é extraído com as coordenadas
das palavras (`pdftotext -bbox-layout`, do poppler-utils) e lido coluna por coluna.

Conferência: a soma dos itens de cada cartão tem de bater com o total impresso daquele cartão,
e a soma de tudo com o "Total desta fatura". Se não bater (o banco mudou o layout), `ler`
recusa em vez de importar errado.
"""

from __future__ import annotations

import collections
import datetime as dt
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

BANCO = "itau"
DATA = re.compile(r"^\d{2}/\d{2}$")
# (o " L" no fim é a marca do "L Total dos lançamentos" que às vezes cai na mesma altura do item)
ITEM = re.compile(r"^(\d{2}/\d{2}) (.+?) (- ?)?([\d.]+,\d{2})(?: L)?$")
CARTAO = re.compile(r"^(.+?) \(final (\d{4})\)$")
TOTAL_CARTAO = re.compile(r"^Lançamentos no cartão \(final (\d{4})\) (- ?)?([\d.]+,\d{2})$")
IOF_INTER = re.compile(r"^Repasse de IOF em R\$ ([\d.]+,\d{2})$")
CATEGORIA = re.compile(r"^([A-ZÀ-Ú][A-ZÀ-Ú ]+?) ?\.")
PARCELA = re.compile(r"^(.*?)\s*(\d{2})/(\d{2})$")


class FaturaIlegivel(ValueError):
    pass


def reconhece(texto: str) -> bool:
    return "Itaú" in texto and "Lançamentos no cartão (final" in texto


def _num(s: str) -> float:
    return float(s.replace(".", "").replace(",", ".").replace(" ", ""))


def _linhas(pdf: Path, senha: str | None = None) -> list[str]:
    """Linhas do PDF na ordem de leitura: página, coluna da esquerda, coluna da direita."""
    try:
        xml = subprocess.run(["pdftotext", *(["-upw", senha] if senha else []), "-bbox-layout", str(pdf), "-"],
                             capture_output=True, text=True, check=True).stdout
    except FileNotFoundError:
        raise FaturaIlegivel("falta o pdftotext (instale o pacote poppler-utils)") from None
    except subprocess.CalledProcessError as e:
        if "password" in e.stderr.lower():
            raise FaturaIlegivel("PDF protegido por senha: " + ("senha incorreta" if senha else "informe a senha")) from None
        raise FaturaIlegivel(f"não consegui ler o PDF: {e.stderr.strip()[:200]}") from None
    xml = re.sub(r"<!DOCTYPE[^>]*>", "", xml).replace('xmlns="http://www.w3.org/1999/xhtml"', "")
    paginas = []
    for page in ET.fromstring(xml).iter("page"):
        palavras = [(float(w.get("xMin")), float(w.get("yMin")), w.text or "") for w in page.iter("word")]
        # Cada linha de item começa com a data (dd/mm): as duas posições x mais frequentes das datas são o
        # início das duas colunas (datas no meio da descrição, como a parcela "02/06", são raras em cada x).
        freq = collections.Counter(round(x / 4) * 4 for x, _, s in palavras if DATA.match(s))
        inicios = [x for x, _ in freq.most_common()]
        outra = next((x for x in inicios[1:] if abs(x - inicios[0]) >= 150), None)
        paginas.append((palavras, max(inicios[0], outra) - 3 if outra is not None else None, bool(inicios)))
    # Página com datas só numa coluna (ex.: a da direita tem só os limites de crédito): usa a divisa
    # das outras páginas do documento. Páginas sem nenhuma data (resumo, simulações) ficam inteiras.
    divisas = collections.Counter(c for _, c, _ in paginas if c is not None)
    padrao = divisas.most_common(1)[0][0] if divisas else None
    out = []
    for palavras, corte, tem_datas in paginas:
        corte = corte if corte is not None else (padrao if tem_datas and padrao is not None else float("inf"))
        for direita in (False, True):
            linhas: dict[float, list] = {}
            for x, y, s in palavras:
                if (x >= corte) != direita:
                    continue
                chave = next((k for k in linhas if abs(k - y) < 2.5), y)
                linhas.setdefault(chave, []).append((x, s))
            out += [" ".join(s for _, s in sorted(linhas[y])) for y in sorted(linhas)]
    return out


def _data(ddmm: str, emissao: dt.date) -> str:
    """dd/mm da fatura → ISO. Datas depois da emissão são do ano anterior (parcelas antigas)."""
    d, m = map(int, ddmm.split("/"))
    ano = emissao.year - ((m, d) > (emissao.month, emissao.day))
    return dt.date(ano, m, d).isoformat()


def ler(pdf: Path, senha: str | None = None) -> dict:
    linhas = _linhas(pdf, senha)
    texto = "\n".join(linhas)
    if not reconhece(texto):
        raise FaturaIlegivel("não parece uma fatura de cartão Itaú")
    datas = {k: re.search(rf"{k}:\s*(\d{{2}}/\d{{2}}/\d{{4}})", texto) for k in ("Emissão", "Vencimento")}
    total = re.search(r"Total desta fatura\s+([\d.]+,\d{2})", texto)
    if not (datas["Emissão"] and datas["Vencimento"] and total):
        raise FaturaIlegivel("não achei emissão, vencimento ou total da fatura")
    emissao = dt.datetime.strptime(datas["Emissão"][1], "%d/%m/%Y").date()
    vencimento = dt.datetime.strptime(datas["Vencimento"][1], "%d/%m/%Y").date()

    cartao = titular = secao = None
    itens, totais = [], {}
    for i, linha in enumerate(linhas):
        if "Compras parceladas - próximas faturas" in linha:
            secao = None  # parcelas futuras: entram nas próximas faturas
            continue
        if linha.startswith("Lançamentos: compras e saques"):
            secao = "compras"
            continue
        if linha.startswith("Lançamentos internacionais"):
            secao = "internacional"
            continue
        if linha.startswith("Lançamentos: produtos e serviços"):
            secao = "servicos"
            continue
        if linha.startswith("Outros lançamentos"):  # ex.: encargos do Pix no cartão
            secao = "outros"
            continue
        # (o "Total lançamentos inter." fecha só o bloco de um cartão: pode vir outro cartão depois)
        if linha.startswith(("Limites de crédito", "Encargos cobrados", "Simulação", "Total dos lançamentos",
                             "L Total dos lançamentos", "Total de outros lançamentos")):
            secao = None
            continue
        if m := TOTAL_CARTAO.match(linha):
            totais[m[1]] = _num(m[3]) * (-1 if m[2] else 1)
            continue
        if (m := CARTAO.match(linha)) and not linha.startswith("Lançamentos"):
            titular, cartao = m[1].strip(), m[2]
            continue
        if secao == "internacional" and (m := IOF_INTER.match(linha)):
            itens.append({"cartao": cartao, "titular": titular, "secao": secao, "data": emissao.isoformat(),
                          "descricao": "IOF de compra internacional", "valor": _num(m[1]),
                          "parcela": None, "parcelas": None, "categoria_banco": None})
            continue
        if secao and (m := ITEM.match(linha)):
            descricao = re.sub(r"\s+", " ", m[2]).strip()
            parcela = parcelas = None
            if (p := PARCELA.match(descricao)) and 1 <= int(p[2]) <= int(p[3]) and int(p[3]) >= 2:
                descricao, parcela, parcelas = p[1].strip(), int(p[2]), int(p[3])
            seguinte = linhas[i + 1] if i + 1 < len(linhas) else ""
            cat = CATEGORIA.match(seguinte)
            itens.append({"cartao": cartao, "titular": titular, "secao": secao, "data": _data(m[1], emissao),
                          "descricao": descricao, "valor": round(_num(m[4]) * (-1 if m[3] else 1), 2),
                          "parcela": parcela, "parcelas": parcelas,
                          "categoria_banco": cat[1].strip().title() if cat else None})

    soma = collections.defaultdict(float)
    for it in itens:
        if it["secao"] == "compras":
            soma[it["cartao"]] += it["valor"]
    erradas = {c: (t, round(soma[c], 2)) for c, t in totais.items() if abs(t - soma[c]) > 0.005}
    erradas.update({c: ("sem total", round(v, 2)) for c, v in soma.items() if c not in totais})
    geral = round(sum(it["valor"] for it in itens), 2)
    if not totais or erradas or abs(geral - _num(total[1])) > 0.005:
        raise FaturaIlegivel(f"a soma dos itens não bate com a fatura (cartões {erradas or 'ok'}; "
                             f"total {geral} × {_num(total[1])}): o layout pode ter mudado")
    return {"banco": BANCO, "emissao": emissao.isoformat(), "vencimento": vencimento.isoformat(),
            "total": _num(total[1]), "itens": itens, "totais_cartao": totais}
