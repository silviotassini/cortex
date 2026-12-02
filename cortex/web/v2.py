"""v2 da web app: Métricas (dados prontos para os gráficos), Pendências e ações.

Os gráficos são HTML/CSS (alturas em %) + uma linha SVG com traço que não escala:
o texto fica sempre no tamanho real, no celular e no desktop.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict

from .. import consultas as c
from .. import diario as d

NOMES_EXERCICIO = {"natacao": "Natação", "corrida": "Corrida", "musculacao": "Musculação", "pilates": "Pilates",
                   "bicicleta": "Bicicleta", "caminhada": "Caminhada", "outro": "Outro"}
# Ordem fixa das séries (a cor segue a entidade, nunca a posição): natação, corrida, o resto junto.
SERIES_EXERCICIO = [("natacao", "Natação", "s1"), ("corrida", "Corrida", "s2"), ("outros", "Outros", "s3")]
NOMES_CATEGORIA = {"alimentacao": "Alimentação", "lazer": "Lazer", "contas": "Contas", "saude": "Saúde",
                   "compras": "Compras", "casa": "Casa", "transporte": "Transporte", "educacao": "Educação",
                   "outros": "Outros"}
PERIODOS = {"30": ("Últimos 30 dias", 30), "90": ("Últimos 90 dias", 90), "mes": ("Este mês", None),
            "tudo": ("Tudo", None)}


def moeda(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def num(v: float) -> str:
    return f"{v:g}".replace(".", ",")


def _hhmm(m: float) -> str:
    m = round(m)
    return f"{m // 60:02d}:{m % 60:02d}"


def _escala(maximo: float, passos=(1, 2, 5)) -> tuple[float, list[float]]:
    """Topo 'redondo' do eixo e as marcas (3–5 linhas de grade)."""
    if maximo <= 0:
        return 1, [0, 1]
    base = 10 ** (len(str(int(maximo))) - 1) if maximo >= 1 else 0.1
    for mult in (1, 10):
        for p in passos:
            passo = p * base * mult / 10
            if passo > 0 and maximo / passo <= 4:
                topo = passo * -(-maximo // passo)
                n = int(round(topo / passo))
                return topo, [round(passo * i, 6) for i in range(n + 1)]
    return maximo, [0, maximo]


def periodo(p: str) -> tuple[str, str, str]:
    h = c.hoje()
    if p == "mes":
        d0 = h.replace(day=1)
    elif p == "tudo":
        d0 = dt.date(2000, 1, 1)
    else:
        d0 = h - dt.timedelta(days=PERIODOS.get(p, PERIODOS["30"])[1] - 1)
    return d0.isoformat(), h.isoformat(), PERIODOS.get(p, PERIODOS["30"])[0]


def _semanas(d0: str, d1: str) -> list[tuple[str, str]]:
    """(chave ISO da semana, rótulo 'dd/mm' da segunda-feira) cobrindo o período."""
    a = dt.date.fromisoformat(d0)
    a -= dt.timedelta(days=a.weekday())
    fim = dt.date.fromisoformat(d1)
    out = []
    while a <= fim:
        y, w, _ = a.isocalendar()
        out.append((f"{y}-W{w:02d}", f"{a.day:02d}/{a.month:02d}"))
        a += dt.timedelta(days=7)
    return out


def dados_metricas(cn, p: str) -> dict:
    d0, d1, rotulo = periodo(p)
    dias = [(data, m) for data, _, m in c.dias_registrados(cn, d0, d1)]
    if dias and dias[0][0] > d0:  # não desenha semanas anteriores ao primeiro diário
        d0 = dias[0][0]

    # exercício: sessões por semana, empilhadas por tipo
    sem = _semanas(d0, d1)
    sessoes = {k: defaultdict(int) for k, _ in sem}
    km = defaultdict(float)
    detalhes_ex = defaultdict(list)
    for data, fm in dias:
        k = c._semana(data)
        for e in fm.get("exercicio") or []:
            grupo = e["tipo"] if e["tipo"] in ("natacao", "corrida") else "outros"
            sessoes[k][grupo] += 1
            km[e["tipo"]] += e.get("distancia_km") or 0
            detalhes_ex[k].append(NOMES_EXERCICIO.get(e["tipo"], e["tipo"])
                                  + (f" {num(e['distancia_km'])} km" if e.get("distancia_km") else ""))
    maior = max([sum(v.values()) for v in sessoes.values()] or [0])
    topo, marcas = _escala(maior)
    colunas = []
    for k, rot in sem:
        segs = [{"classe": cls, "nome": nome, "v": sessoes[k][g], "pct": 100 * sessoes[k][g] / topo}
                for g, nome, cls in SERIES_EXERCICIO if sessoes[k][g]]
        total = sum(s["v"] for s in segs)
        dica = f"Semana de {rot}: {total} treino{'s' if total != 1 else ''}"
        if detalhes_ex[k]:
            dica += " — " + ", ".join(detalhes_ex[k])
        colunas.append({"rotulo": rot, "segs": segs, "total": total, "dica": dica, "semana": k})
    presentes = {s["classe"] for col in colunas for s in col["segs"]}
    exercicio = {"colunas": colunas, "marcas": [{"v": int(m), "pct": 100 * m / topo} for m in marcas],
                 "legenda": [(nome, cls) for g, nome, cls in SERIES_EXERCICIO if cls in presentes],
                 "total": sum(col["total"] for col in colunas),
                 "km": {NOMES_EXERCICIO[t]: num(round(v, 2)) for t, v in km.items() if v},
                 "rotulo_a_cada": max(1, -(-len(colunas) // 6))}

    # gastos por categoria (sem transferências, que não são consumo)
    cats = defaultdict(float)
    transferencias = 0.0
    for _, fm in dias:
        for g in fm.get("gastos") or []:
            if g.get("categoria") == "transferencia":
                transferencias += g.get("valor") or 0
            else:
                cats[g.get("categoria") or "outros"] += g.get("valor") or 0
    maior = max(cats.values() or [0]) or 1
    gastos = {"barras": [{"nome": NOMES_CATEGORIA.get(k, k), "chave": k, "v": v, "fmt": moeda(v), "pct": 100 * v / maior}
                         for k, v in sorted(cats.items(), key=lambda x: -x[1])],
              "total": sum(cats.values()), "transferencias": transferencias}

    # sono: hora em que acordou, dia a dia
    pontos = [(data, c._min(str((fm.get("sono") or {}).get("acordou"))))
              for data, fm in dias if (fm.get("sono") or {}).get("acordou")]
    sono = None
    if pontos:
        lo = min(m for _, m in pontos) // 60 * 60
        hi = -(-max(m for _, m in pontos) // 60) * 60
        hi = max(hi, lo + 60)
        a, b = dt.date.fromisoformat(d0), dt.date.fromisoformat(d1)
        span = max((b - a).days, 1)

        def xy(data, m):
            return (100 * (dt.date.fromisoformat(data) - a).days / span, 100 * (m - lo) / (hi - lo))

        pts = [{"x": x, "y": y, "dica": f"{data[8:10]}/{data[5:7]}: acordou {_hhmm(m)}"}
               for (data, m), (x, y) in zip(pontos, (xy(*p) for p in pontos))]
        passo = 60 if hi - lo <= 240 else 120
        sono = {"pontos": pts, "linha": " ".join(f"{p['x']:.2f},{100 - p['y']:.2f}" for p in pts),
                "marcas": [{"v": _hhmm(m), "pct": 100 * (m - lo) / (hi - lo)} for m in range(lo, hi + 1, passo)],
                "media": _hhmm(sum(m for _, m in pontos) / len(pontos)), "dias": len(pontos),
                "inicio": f"{a.day:02d}/{a.month:02d}", "fim": f"{b.day:02d}/{b.month:02d}"}

    # peso: kg no dia
    pontos = [(data, fm["peso"]) for data, fm in dias if fm.get("peso")]
    peso = None
    if pontos:
        lo = int(min(v for _, v in pontos)) - 1
        hi = int(max(v for _, v in pontos)) + 1
        hi = max(hi, lo + 2)
        a, b = dt.date.fromisoformat(d0), dt.date.fromisoformat(d1)
        span = max((b - a).days, 1)

        def xyp(data, v):
            return (100 * (dt.date.fromisoformat(data) - a).days / span, 100 * (v - lo) / (hi - lo))

        pts = [{"x": x, "y": y, "dica": f"{data[8:10]}/{data[5:7]}: {num(round(v, 2))} kg"}
               for (data, v), (x, y) in zip(pontos, (xyp(*p) for p in pontos))]
        passo = 1 if hi - lo <= 8 else 2
        peso = {"pontos": pts, "linha": " ".join(f"{p['x']:.2f},{100 - p['y']:.2f}" for p in pts),
                "marcas": [{"v": m, "pct": 100 * (m - lo) / (hi - lo)} for m in range(lo, hi + 1, passo)],
                "media": num(round(sum(v for _, v in pontos) / len(pontos), 2)),
                "primeiro": num(round(pontos[0][1], 2)), "ultimo": num(round(pontos[-1][1], 2)),
                "dias": len(pontos),
                "inicio": f"{a.day:02d}/{a.month:02d}", "fim": f"{b.day:02d}/{b.month:02d}"}

    # leitura e séries
    eps = defaultdict(int)
    leituras = defaultdict(int)
    filmes = []
    for data, fm in dias:
        for s in fm.get("series") or []:
            eps[str(s.get("serie", "")).strip("[]")] += s.get("episodios") or 1
        for l in fm.get("leitura") or []:
            leituras[str(l.get("livro", "")).strip("[]")] += 1
        filmes += [(data, str(f).strip("[]")) for f in fm.get("filmes") or []]

    com_diario = cn.execute("SELECT count(DISTINCT data) FROM dias WHERE apagado IS NULL AND data BETWEEN ? AND ?",
                            (d0, d1)).fetchone()[0]
    return {"d0": d0, "d1": d1, "rotulo": rotulo, "dias_com_diario": com_diario,
            "exercicio": exercicio, "gastos": gastos, "sono": sono, "peso": peso,
            "series": sorted(eps.items(), key=lambda x: -x[1]), "episodios": sum(eps.values()),
            "leitura": sorted(leituras.items(), key=lambda x: -x[1]), "filmes": filmes}


# ---------------------------------------------------------------- Métricas: listas detalhadas

def _dias_do_periodo(cn, p: str):
    d0, d1, rotulo = periodo(p)
    dias = c.dias_registrados(cn, d0, d1, desc=True)
    if dias and dias[-1][0] > d0:
        d0 = dias[-1][0]
    return d0, d1, rotulo, dias


def _chave_hora(item: dict) -> str:
    return str(item.get("hora") or "")


SEMANA_ISO = re.compile(r"^(\d{4})-W(\d{2})$")


def rotulo_semana(semana: str) -> str | None:
    """'2026-W47' → 'semana de 16/11'; None se a chave for inválida."""
    m = SEMANA_ISO.match(semana or "")
    if not m:
        return None
    try:
        seg = dt.date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
    except ValueError:
        return None
    return f"semana de {seg.day:02d}/{seg.month:02d}"


def lista_treinos(cn, p: str, semana: str | None = None) -> dict:
    """Todos os treinos do período (mesmo recorte do card), do mais recente ao mais antigo.
    semana ('2026-W47', vinda de uma coluna do gráfico) restringe a lista àquela semana."""
    d0, d1, rotulo, dias = _dias_do_periodo(cn, p)
    filtro = rotulo_semana(semana) if semana else None
    if filtro:
        dias = [x for x in dias if c._semana(x[0]) == semana]
    itens = []
    resumo = defaultdict(lambda: {"n": 0, "km": 0.0, "min": 0})
    for data, caminho, fm in dias:
        for e in sorted(fm.get("exercicio") or [], key=_chave_hora, reverse=True):
            nome = NOMES_EXERCICIO.get(e.get("tipo"), e.get("tipo") or "—")
            km, mins = e.get("distancia_km"), e.get("duracao_min")
            itens.append({"data": data, "caminho": caminho, "hora": str(e.get("hora") or ""), "tipo": nome,
                          "km": num(km) if km else "", "min": mins or "", "obs": e.get("obs") or ""})
            r = resumo[nome]
            r["n"] += 1
            r["km"] += km or 0
            r["min"] += mins or 0
    resumo_l = [{"tipo": t, "n": r["n"], "km": num(round(r["km"], 2)) if r["km"] else "",
                 "min": r["min"] or ""} for t, r in sorted(resumo.items(), key=lambda x: -x[1]["n"])]
    return {"d0": d0, "d1": d1, "rotulo": rotulo, "itens": itens, "resumo": resumo_l,
            "filtro": filtro, "semana": semana if filtro else None}


def _gastos_do_cartao(cn, p: str):
    """Gastos do período que vieram das faturas importadas (incluídos da fatura ou conciliados com ela)."""
    d0, d1, rotulo = periodo(p)
    linhas = cn.execute(
        "SELECT g.data, g.hora, g.descricao, g.categoria, g.valor, i.cartao, i.parcela, i.parcelas, "
        "f.id AS fatura_id, f.vencimento FROM gastos g "
        "JOIN fatura_itens i ON i.gasto_id = g.id AND i.situacao IN ('incluido', 'conciliado') "
        "JOIN faturas f ON f.id = i.fatura_id WHERE g.apagado IS NULL AND g.data BETWEEN ? AND ? "
        "ORDER BY g.data DESC, g.hora DESC, g.rowid DESC", (d0, d1)).fetchall()
    fonte = []
    for r in linhas:
        venc = r["vencimento"]
        rotulo = f"final {r['cartao']} · fatura {venc[8:10]}/{venc[5:7]}"
        if r["parcelas"]:
            rotulo += f" · parcela {r['parcela']}/{r['parcelas']}"
        fonte.append((r["data"], None, {"valor": r["valor"], "descricao": r["descricao"], "categoria": r["categoria"],
                                        "hora": r["hora"], "fatura": rotulo, "link": f"/fatura?f={r['fatura_id']}"}))
    if p == "tudo" and linhas:
        d0 = linhas[-1]["data"]
    return d0, d1, rotulo, fonte


def lista_gastos(cn, p: str, cat: str | None = None, cartao: bool = False) -> dict:
    """Todos os gastos do período; transferências aparecem marcadas e fora do total, como no card.
    cat (chave, ex. 'lazer' ou 'transferencia') restringe os lançamentos; o resumo continua completo."""
    if cartao:
        d0, d1, rotulo, fonte = _gastos_do_cartao(cn, p)
    else:
        d0, d1, rotulo, dias = _dias_do_periodo(cn, p)
        fonte = ((data, caminho, g) for data, caminho, fm in dias
                 for g in sorted(fm.get("gastos") or [], key=_chave_hora, reverse=True))
    itens = []
    cats = defaultdict(lambda: {"n": 0, "v": 0.0, "chave": ""})
    total = transferencias = 0.0
    for data, caminho, g in fonte:
        v = g.get("valor") or 0
        chave_g = g.get("categoria") or "outros"
        transf = chave_g == "transferencia"
        nome_cat = "Transferência" if transf else NOMES_CATEGORIA.get(chave_g, chave_g)
        itens.append({"data": data, "caminho": caminho, "hora": str(g.get("hora") or ""),
                      "descricao": g.get("descricao") or "", "categoria": nome_cat, "valor": moeda(v),
                      "v": v, "chave": chave_g, "transferencia": transf,
                      "fatura": g.get("fatura"), "link": g.get("link")})
        if transf:
            transferencias += v
        else:
            total += v
            cats[nome_cat]["n"] += 1
            cats[nome_cat]["v"] += v
            cats[nome_cat]["chave"] = chave_g
    resumo = [{"categoria": k, "chave": r["chave"], "n": r["n"], "valor": moeda(r["v"])}
              for k, r in sorted(cats.items(), key=lambda x: -x[1]["v"])]
    filtro = None
    if cat:
        escolhidos = [i for i in itens if i["chave"] == cat]
        nome = "Transferências" if cat == "transferencia" else NOMES_CATEGORIA.get(cat, cat)
        filtro = {"chave": cat, "nome": nome, "n": len(escolhidos),
                  "total": moeda(sum(i["v"] for i in escolhidos))}
        itens = escolhidos
    return {"d0": d0, "d1": d1, "rotulo": rotulo, "itens": itens, "resumo": resumo, "filtro": filtro,
            "total": moeda(total), "transferencias": moeda(transferencias) if transferencias else ""}


# ---------------------------------------------------------------- Pendências

DATA_LINK = re.compile(r"(\d{4}-\d{2}-\d{2})")


def pendencias(cn) -> dict:
    h = c.hoje()
    hs = h.isoformat()

    abertas = c.tarefas(cn, pendentes=True)["tarefas"]
    atrasadas = [t for t in abertas if t.get("vencimento") and t["vencimento"] < hs]
    sem_data = [t for t in abertas if not t.get("vencimento")]

    faltas = c.metricas_nao_registradas(cn, (h - dt.timedelta(days=29)).isoformat(), hs)["possiveis_faltas"]
    faltas.sort(key=lambda x: (x["data"], x["hora"] or ""), reverse=True)

    existentes = {r["data"] for r in cn.execute(
        "SELECT data FROM dias WHERE apagado IS NULL AND data >= ?", ((h - dt.timedelta(days=14)).isoformat(),))}
    sem_diario = [(h - dt.timedelta(days=i)).isoformat() for i in range(1, 15)
                  if (h - dt.timedelta(days=i)).isoformat() not in existentes]

    # mídia em andamento sem sinal de vida há 21+ dias (nem início, nem menção no diário)
    ultima = {}
    for r in cn.execute("SELECT data, titulo FROM consumos WHERE apagado IS NULL ORDER BY data, rowid"):
        ultima[c.normalizar(r["titulo"])] = r["data"]
    paradas = []
    for o in c.midia(cn, status="em_andamento")["itens"]:
        chave = c.normalizar(o["nota_arquivo"].rsplit("/", 1)[-1][:-3] if o.get("nota_arquivo") else o["titulo"])
        visto = max(filter(None, [ultima.get(chave), str(o.get("inicio") or "") or None]), default=None)
        if not visto or (h - dt.date.fromisoformat(visto[:10])).days >= 21:
            paradas.append({**o, "visto": visto})

    sem_nota = [o for o in c.midia(cn, status="concluido")["itens"] if o.get("nota") is None]
    sem_nota.sort(key=lambda o: str(o.get("fim") or ""), reverse=True)

    projetos = []
    for p in c.projetos(cn, "ativo")["itens"]:
        m = DATA_LINK.search(p.get("ultimo_registro") or "")
        dias = (h - dt.date.fromisoformat(m.group(1))).days if m else None
        if dias is None or dias >= 30:
            projetos.append({**p, "dias": dias})

    fatura = cn.execute("SELECT count(*) FROM fatura_itens WHERE situacao IN ('pendente', 'provavel')").fetchone()[0]
    grupos = {"fatura": [None] * fatura, "conflitos": conflitos(cn), "atrasadas": atrasadas, "sem_data": sem_data, "faltas": faltas,
              "sem_diario": sem_diario, "paradas": paradas, "sem_nota": sem_nota, "projetos": projetos}
    return {**grupos, "total": sum(len(v) for k, v in grupos.items() if k != "sem_data")}


def contar_pendencias(cn) -> int:
    """Só o que pede ação logo: conflitos de sincronização, tarefas atrasadas e métricas que
    parecem faltar nos últimos 7 dias."""
    hs = c.hoje().isoformat()
    n = cn.execute("SELECT count(*) FROM g_tarefas WHERE status = 'needsAction' AND vencimento < ?",
                   (hs,)).fetchone()[0]
    n += cn.execute("SELECT count(*) FROM conflitos WHERE resolvido IS NULL").fetchone()[0]
    n += cn.execute("SELECT count(*) FROM fatura_itens WHERE situacao IN ('pendente', 'provavel')").fetchone()[0]
    semana = (c.hoje() - dt.timedelta(days=6)).isoformat()
    return n + len(c.metricas_nao_registradas(cn, semana, hs)["possiveis_faltas"])


# ---------------------------------------------------------------- Ações sobre mídia

class AcaoInvalida(ValueError):
    pass


def _rodar_diario(cn, args: list[str]) -> dict:
    try:
        r = d.executar(d.parser().parse_args(args), con=cn, origem="web")
    except d.Erro as e:
        raise AcaoInvalida(str(e)) from None
    return r


def acao_midia(cn, obra_id: str, acao: str, valor: str = "") -> dict:
    """Avança episódio, registra progresso ou marca como terminado — sempre pelo cortex.diario,
    que grava o consumo e a obra no banco e os reflete no diário de hoje e na nota da obra."""
    r = cn.execute("SELECT m.*, v.origem FROM midias m LEFT JOIN vinculos v ON v.fonte = 'vault' "
                   "AND v.entidade = 'midias' AND v.entidade_id = m.id WHERE m.id = ? AND m.apagado IS NULL",
                   (obra_id,)).fetchone()
    if not r:
        raise AcaoInvalida("obra não encontrada")
    tipo, fm = r["tipo"], json.loads(r["extra"] or "{}")  # temporada, episodio, paginas…
    nome = d.nome_da_obra_registro(r)

    if acao == "episodio" and tipo == "serie":
        t, e = int(fm.get("temporada") or 1), int(fm.get("episodio") or 0) + 1
        if fm.get("total_episodios") and e > int(fm["total_episodios"]):
            raise AcaoInvalida("já está no último episódio da temporada")
        ja = next((r["episodios"] or 0 for r in cn.execute(
            "SELECT titulo, episodios FROM consumos WHERE data = ? AND tipo = 'serie' AND apagado IS NULL",
            (c.hoje().isoformat(),)) if c.normalizar(r["titulo"]) == c.normalizar(nome)), 0)
        res = _rodar_diario(cn, ["serie", nome, "--ate", f"T{t}E{e}", "--episodios", str(ja + 1)])
    elif acao == "terminei":
        cmd = {"serie": ["serie", nome, "--terminei"], "filme": ["filme", nome],
               "livro": ["leitura", nome, "--terminei"]}[tipo]
        res = _rodar_diario(cn, cmd)
    elif acao == "progresso" and tipo == "livro":
        valor = valor.strip()
        if not valor or len(valor) > 40:
            raise AcaoInvalida("progresso vazio ou longo demais (ex.: 120/250 ou 45%)")
        if re.fullmatch(r"\d+", valor) and fm.get("paginas"):
            valor = f"{valor}/{fm['paginas']}"
        res = _rodar_diario(cn, ["leitura", nome, "--progresso", valor])
    else:
        raise AcaoInvalida("ação desconhecida")
    return res


# ---------------------------------------------------------------- Conflitos de sincronização

ROTULO_ENTIDADE = {"dias": "sono/humor", "exercicios": "treino", "gastos": "gasto", "consumos": "leitura/filme/série",
                   "midias": "obra", "projetos": "projeto"}
ROTULO_CAMPO = {"sono_qualidade": "sono", "distancia_km": "km", "duracao_min": "min"}


def _resumo(entidade: str, v: dict | None) -> str:
    if v is None:
        return "apagado"
    partes = []
    primeiro = ("titulo", "descricao", "valor", "tipo", "categoria")
    for k in sorted(v, key=lambda k: primeiro.index(k) if k in primeiro else len(primeiro)):
        x = v[k]
        if x is None or k == "data" or (entidade == "consumos" and k == "tipo"):
            continue
        if k == "valor":
            partes.append("R$ " + f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
        elif isinstance(x, list):
            partes.append(f"{k} {', '.join(map(str, x))}")
        elif isinstance(x, float):
            partes.append(f"{ROTULO_CAMPO.get(k, k)} {x:g}".replace(".", ","))
        elif k in ("titulo", "descricao", "tipo", "categoria"):
            partes.append(str(x))
        else:
            partes.append(f"{ROTULO_CAMPO.get(k, k)} {x}")
    return " · ".join(partes) or "vazio"


def _diferencas(a: dict, b: dict) -> tuple[dict, dict]:
    """Só os campos (inclusive os de `extra`) em que os dois lados divergem."""
    a = {**json.loads(a.pop("extra", None) or "{}"), **a}
    b = {**json.loads(b.pop("extra", None) or "{}"), **b}
    chaves = [k for k in dict.fromkeys([*a, *b]) if a.get(k) != b.get(k)]
    vazio = lambda v: "—" if v is None else v  # noqa: E731  (campo sem valor de um dos lados)
    return {k: vazio(a.get(k)) for k in chaves}, {k: vazio(b.get(k)) for k in chaves}


def conflitos(cn, so_id: int | None = None) -> list[dict]:
    """Conflitos ainda não vistos: os dois lados mudaram o mesmo registro entre dois syncs."""
    onde, args = ("id = ?", (so_id,)) if so_id else ("resolvido IS NULL", ())
    out = []
    for r in cn.execute(f"SELECT * FROM conflitos WHERE {onde} ORDER BY detectado DESC", args):
        banco = json.loads(r["valor_banco"]) if r["valor_banco"] else None
        externo = json.loads(r["valor_externo"]) if r["valor_externo"] else None
        if r["entidade"] in ("midias", "projetos") and banco and externo:
            banco, externo = _diferencas(banco, externo)
        out.append({"id": r["id"], "data": r["data"], "o_que": ROTULO_ENTIDADE.get(r["entidade"], r["entidade"]),
                    "arquivo": (r["id_externo"] or "").split("#")[0], "vencedor": r["vencedor"],
                    "banco": _resumo(r["entidade"], banco), "externo": _resumo(r["entidade"], externo),
                    "resolucao": r["resolucao"],
                    "vale": ({"banco": "externo", "externo": "banco"}[r["vencedor"]]
                             if r["resolucao"] == "trocado" else r["vencedor"])})
    return out


def resolver_conflito(cn, conflito_id: int, escolha: str) -> dict:
    """`manter`: fica o valor que venceu. `trocar`: aplica o valor que perdeu (e grava no vault)."""
    from .. import entidades as E
    from ..conectores import estado

    if escolha not in ("manter", "trocar"):
        raise AcaoInvalida("escolha desconhecida")
    if not cn.in_transaction:
        cn.execute("BEGIN IMMEDIATE")
    try:
        r = cn.execute("SELECT * FROM conflitos WHERE id = ?", (conflito_id,)).fetchone()
        if not r:
            raise AcaoInvalida("conflito não encontrado")
        if not r["resolvido"]:
            if escolha == "trocar":
                perdedor = r["valor_externo"] if r["vencedor"] == "banco" else r["valor_banco"]
                if perdedor is None:
                    E.apagar(cn, r["entidade"], r["entidade_id"], "conflito")
                else:
                    E.alterar(cn, r["entidade"], r["entidade_id"], json.loads(perdedor), "conflito")
                if estado("vault")[0]:
                    from ..conectores import vault as cv
                    if r["entidade"] in ("midias", "projetos"):
                        cv.sincronizar_nota(cn, cv.VAULT / r["id_externo"])
                    elif r["data"]:
                        cv.sincronizar_data(cn, r["data"])
            cn.execute("UPDATE conflitos SET resolvido = ?, resolucao = ? WHERE id = ?",
                       (E.agora(), "trocado" if escolha == "trocar" else "mantido", conflito_id))
        cn.commit()
    except BaseException:
        cn.rollback()
        raise
    return conflitos(cn, conflito_id)[0]
