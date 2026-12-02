"""Consultas sobre o índice — usadas pelo servidor MCP e (Fase 3) pela web app."""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from collections import defaultdict

from . import db
from .embed import EmbedIndisponivel, embed
from .config import TZ
from .vault import VAULT, normalizar

STOPWORDS = set("""a o os as um uma uns umas de do da dos das em no na nos nas por pelo pela para pra com sem
e ou que se eu me meu minha meus minhas ele ela eles elas isso esse essa este esta foi era ser ter tem
ao aos à às qual quais quando onde como mais menos muito já não sim sobre entre até lá aqui""".split())


def hoje() -> dt.date:
    return dt.datetime.now(TZ).date()


def _data(s: str | None, padrao: dt.date) -> dt.date:
    if not s:
        return padrao
    s = s.strip().lower()
    if s == "hoje":
        return hoje()
    if s == "ontem":
        return hoje() - dt.timedelta(days=1)
    if s == "amanha" or s == "amanhã":
        return hoje() + dt.timedelta(days=1)
    if re.fullmatch(r"\d{4}-\d{2}", s):
        return dt.date.fromisoformat(s + "-01")
    return dt.date.fromisoformat(s)


def periodo(de: str | None, ate: str | None, dias_padrao: int = 7, futuro: bool = False) -> tuple[str, str]:
    if futuro:
        d0 = _data(de, hoje())
        d1 = _data(ate, d0 + dt.timedelta(days=dias_padrao))
    else:
        d1 = _data(ate, hoje())
        d0 = _data(de, d1 - dt.timedelta(days=dias_padrao - 1))
        if de and re.fullmatch(r"\d{4}-\d{2}", de.strip()) and not ate:  # "2026-11" = mês inteiro
            prox = (d0.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
            d1 = prox - dt.timedelta(days=1)
    return d0.isoformat(), d1.isoformat()


def atualizar_se_preciso(con, max_idade: int = 60) -> None:
    """Reimporta o vault (sem vetores — isso fica com o timer) se o índice estiver velho."""
    from .conectores import atualizar
    ultimo = float(db.meta_get(con, "indexado_em", 0) or 0)
    if time.time() - ultimo > max_idade:
        atualizar(con, so=("vault",), vetores=False)  # o conector grava indexado_em


# ---------------------------------------------------------------- busca

def _consulta_fts(texto: str) -> str | None:
    termos = [t for t in re.findall(r"\w+", texto.lower()) if t not in STOPWORDS and len(t) > 1]
    if not termos:
        return None
    return " OR ".join(f'"{t}"*' for t in termos)


def buscar(con, consulta: str, tipo: str | None = None, pasta: str | None = None,
           de: str | None = None, ate: str | None = None, limite: int = 8) -> dict:
    filtros, params = [], []
    if tipo:
        filtros.append("n.tipo = ?"); params.append(tipo)
    if pasta:
        filtros.append("n.caminho LIKE ?"); params.append(pasta.rstrip("/") + "/%")
    if de:
        filtros.append("n.data >= ?"); params.append(_data(de, hoje()).isoformat())
    if ate:
        filtros.append("n.data <= ?"); params.append(_data(ate, hoje()).isoformat())
    onde = (" AND " + " AND ".join(filtros)) if filtros else ""

    rankings: dict[str, list[int]] = {}
    q = _consulta_fts(consulta)
    if q:
        rows = con.execute(
            f"SELECT f.rowid FROM trechos_fts f JOIN trechos t ON t.id = f.rowid JOIN notas n ON n.id = t.nota_id "
            f"WHERE trechos_fts MATCH ? {onde} ORDER BY bm25(trechos_fts, 3.0, 1.5, 1.0) LIMIT 40",
            [q, *params]).fetchall()
        rankings["texto"] = [r[0] for r in rows]

    aviso = None
    if db.tem_vetores(con):
        try:
            v = embed([consulta], consulta=True, timeout=30)[0]
            rows = con.execute(
                f"SELECT t.id FROM (SELECT rowid, distance FROM trechos_vec WHERE embedding MATCH ? AND k = 120) x "
                f"JOIN trechos t ON t.id = x.rowid JOIN notas n ON n.id = t.nota_id WHERE 1=1 {onde} "
                f"ORDER BY x.distance LIMIT 40", [json.dumps(v), *params]).fetchall()
            rankings["semantica"] = [r[0] for r in rows]
        except EmbedIndisponivel as e:
            aviso = f"busca semântica indisponível ({e}); resultados só por texto"
    else:
        aviso = "índice de vetores ainda não gerado; resultados só por texto"

    # Reciprocal Rank Fusion, guardando o melhor trecho de cada nota.
    score: dict[int, float] = defaultdict(float)
    origem: dict[int, set] = defaultdict(set)
    for nome, ids in rankings.items():
        for pos, tid in enumerate(ids):
            score[tid] += 1 / (60 + pos)
            origem[tid].add(nome)
    melhores: dict[int, tuple[float, int]] = {}
    if score:
        marcas = ",".join("?" * len(score))
        nota_de = dict(con.execute(f"SELECT id, nota_id FROM trechos WHERE id IN ({marcas})", list(score)).fetchall())
        for tid, s in score.items():
            nid = nota_de[tid]
            if nid not in melhores or s > melhores[nid][0]:
                melhores[nid] = (s, tid)
    top = sorted(melhores.values(), reverse=True)[:limite]
    resultados = []
    for s, tid in top:
        r = con.execute("SELECT n.caminho, n.titulo, n.tipo, n.data, n.status, t.secao, t.texto "
                        "FROM trechos t JOIN notas n ON n.id = t.nota_id WHERE t.id = ?", (tid,)).fetchone()
        resultados.append({
            "nota": r["caminho"], "titulo": r["titulo"], "tipo": r["tipo"], "data": r["data"],
            "status": r["status"], "secao": r["secao"], "trecho": r["texto"][:500],
            "relevancia": round(s * 100, 2), "via": sorted(origem[tid]), "trecho_id": tid,
        })
    out = {"consulta": consulta, "resultados": resultados}
    if aviso:
        out["aviso"] = aviso
    return out


# ---------------------------------------------------------------- entidades (modelo canônico)

def _inteiro(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


def _sem_vazios(d: dict) -> dict:
    return {k: v for k, v in d.items() if v is not None}


def _origem(tabela: str) -> str:
    """JOIN que traz o arquivo do vault de onde o registro veio (NULL se não veio do vault)."""
    return f"LEFT JOIN vinculos v ON v.entidade = '{tabela}' AND v.entidade_id = t.id AND v.fonte = 'vault'"


CHAVE_CONSUMO = {"livro": "leitura", "filme": "filmes", "serie": "series"}


def _consumo(r) -> dict | str:
    if r["tipo"] == "filme":
        return r["titulo"]
    if r["tipo"] == "livro":
        return _sem_vazios({"livro": r["titulo"], "progresso": r["progresso"]})
    return _sem_vazios({"serie": r["titulo"], "episodios": r["episodios"], "ate": r["ate"]})


def dias_registrados(con, d0: str = "0000-00-00", d1: str = "9999-12-31",
                     desc: bool = False) -> list[tuple[str, str | None, dict]]:
    """[(data, arquivo de origem, métricas)] dos dias com algum registro no período (diário ou,
    por exemplo, só gastos importados da fatura do cartão).

    As métricas têm o formato do frontmatter do diário (sono, humor, exercicio, gastos,
    leitura, filmes, series), mas vêm das tabelas do modelo canônico.
    """
    dias: dict[str, tuple[str | None, dict]] = {}
    for r in con.execute(f"SELECT t.*, v.origem FROM dias t {_origem('dias')} WHERE t.apagado IS NULL "
                         f"AND t.data BETWEEN ? AND ? ORDER BY t.data {'DESC' if desc else 'ASC'}, t.rowid", (d0, d1)):
        m = {}
        sono = _sem_vazios({"dormiu": r["dormiu"], "acordou": r["acordou"], "qualidade": r["sono_qualidade"]})
        if sono:
            m["sono"] = sono
        if r["humor"] is not None:
            m["humor"] = r["humor"]
        if r["peso"] is not None:
            m["peso"] = r["peso"]
        dias.setdefault(r["data"], (r["origem"], m))
    for tabela, chave, item in (
            ("exercicios", lambda r: "exercicio", lambda r: _sem_vazios({
                "tipo": r["tipo"], "hora": r["hora"], "distancia_km": _inteiro(r["distancia_km"]),
                "duracao_min": _inteiro(r["duracao_min"]), "obs": r["obs"]})),
            ("gastos", lambda r: "gastos", lambda r: _sem_vazios({
                "valor": r["valor"], "descricao": r["descricao"], "categoria": r["categoria"], "hora": r["hora"]})),
            ("consumos", lambda r: CHAVE_CONSUMO[r["tipo"]], _consumo)):
        for r in con.execute(f"SELECT * FROM {tabela} WHERE apagado IS NULL AND data BETWEEN ? AND ? "
                             f"ORDER BY data, rowid", (d0, d1)):
            # dia sem registro em `dias` (ex.: gasto que veio só da fatura do cartão) também conta
            dias.setdefault(r["data"], (None, {}))[1].setdefault(chave(r), []).append(item(r))
    sem_arquivo = [d for d, (origem, _) in dias.items() if origem is None]
    if sem_arquivo:  # sem vault: o diário do dia pode ser uma nota criada no cortex
        notas = dict(con.execute(
            f"SELECT data, caminho FROM notas WHERE tipo = 'diario' AND data IN ({','.join('?' * len(sem_arquivo))}) "
            f"ORDER BY fonte DESC", sem_arquivo).fetchall()[::-1])
        dias.update({d: (notas.get(d), dias[d][1]) for d in sem_arquivo})
    return [(d, origem, m) for d, (origem, m) in sorted(dias.items(), reverse=desc)]


# ---------------------------------------------------------------- notas

def ler_nota(con, ref: str) -> dict:
    ref = ref.strip().strip("[]")
    r = con.execute("SELECT * FROM notas WHERE caminho = ? OR caminho = ?", (ref, ref + ".md")).fetchone()
    if not r:
        alvo = normalizar(ref)
        for cand in con.execute("SELECT * FROM notas"):
            nome = cand["caminho"].rsplit("/", 1)[-1][:-3]
            fm = json.loads(cand["fm"] or "{}")
            if alvo in (normalizar(nome), normalizar(cand["titulo"] or ""),
                        normalizar(fm.get("titulo_original") or "")):
                r = cand
                break
    if not r:
        return {"erro": f"nota não encontrada: {ref}"}
    texto = r["corpo"] if r["fonte"] == "cortex" else (VAULT / r["caminho"]).read_text(encoding="utf-8")
    return {"nota": r["caminho"], "titulo": r["titulo"], "tipo": r["tipo"], "data": r["data"],
            "frontmatter": json.loads(r["fm"]), "links": json.loads(r["links"]), "conteudo": texto}


def _secao(corpo: str, nome: str) -> list[str]:
    m = re.search(rf"^## {re.escape(nome)}\s*\n(.*?)(?=^## |\Z)", corpo, re.M | re.S)
    if not m:
        return []
    return [ln[2:].strip() for ln in m.group(1).splitlines() if ln.startswith("- ") and ln[2:].strip()]


def diario(con, de: str | None = None, ate: str | None = None) -> dict:
    d0, d1 = periodo(de, ate, dias_padrao=1)
    metricas_de = {d: m for d, _, m in dias_registrados(con, d0, d1)}
    dias = []
    for r in con.execute("SELECT * FROM notas WHERE tipo = 'diario' AND data BETWEEN ? AND ? ORDER BY data", (d0, d1)):
        dias.append({
            "data": r["data"], "nota": r["caminho"],
            "resumo": _secao(r["corpo"], "Resumo do dia"),
            "acontecimentos": [f"{e['hora']} — {e['texto']}" for e in
                               con.execute("SELECT hora, texto FROM eventos WHERE nota_id = ? ORDER BY hora", (r["id"],))],
            "evolucao": _secao(r["corpo"], "Evolução"),
            "ideias_e_pendencias": _secao(r["corpo"], "Ideias e pendências"),
            "metricas": metricas_de.get(r["data"], {}),
        })
    com_nota = {d["data"] for d in dias}
    for data, m in metricas_de.items():  # métricas sem texto do dia (ex.: sem vault, só pelo cortex.diario)
        if data not in com_nota:
            dias.append({"data": data, "nota": None, "resumo": [], "acontecimentos": [], "evolucao": [],
                         "ideias_e_pendencias": [], "metricas": m})
    dias.sort(key=lambda d: d["data"])
    return {"de": d0, "ate": d1, "dias": dias}


def midia(con, tipo: str | None = None, status: str | None = None) -> dict:
    sql, p = f"SELECT t.*, v.origem FROM midias t {_origem('midias')} WHERE t.apagado IS NULL", []
    if tipo:
        sql += " AND t.tipo = ?"; p.append(tipo)
    if status:
        sql += " AND t.status = ?"; p.append(status)
    itens = []
    for r in con.execute(sql + " ORDER BY t.status, COALESCE(t.fim, t.inicio) DESC, t.titulo", p):
        campos = {**json.loads(r["extra"] or "{}"), **{k: r[k] for k in r.keys()}}
        campos["nota"] = _inteiro(campos["nota"])
        itens.append({k: v for k, v in {
            "id": r["id"], "titulo": r["titulo"], "tipo": r["tipo"], "status": r["status"], "nota_arquivo": r["origem"],
            **{c: campos.get(c) for c in ("titulo_original", "ano", "genero", "inicio", "fim", "nota", "nota_critica",
                                          "plataforma", "autor", "diretor", "temporada", "episodio",
                                          "total_episodios", "progresso")},
        }.items() if v not in (None, "", [])})
    return {"total": len(itens), "itens": itens}


def projetos(con, status: str | None = None) -> dict:
    # O texto (em aberto, histórico) continua no corpo da nota; os campos vêm de `projetos`.
    sql, p = (f"SELECT t.*, v.origem, n.corpo FROM projetos t {_origem('projetos')} "
              f"LEFT JOIN notas n ON n.caminho = v.origem WHERE t.apagado IS NULL"), []
    if status:
        sql += " AND t.status = ?"; p.append(status)
    itens = []
    for r in con.execute(sql + " ORDER BY CASE t.status WHEN 'ativo' THEN 0 WHEN 'ideia' THEN 1 ELSE 2 END, t.titulo", p):
        corpo = r["corpo"] or ""
        itens.append({"titulo": r["titulo"], "status": r["status"], "prioridade": r["prioridade"],
                      "inicio": r["inicio"], "prazo": r["prazo"], "repo": r["repo"],
                      "nota": r["origem"], "em_aberto": _secao(corpo, "❓ Em aberto"),
                      "ultimo_registro": (_secao(corpo, "📅 Histórico") or [None])[-1]})
    return {"total": len(itens), "itens": itens}


# ---------------------------------------------------------------- Google

def agenda(con, de: str | None = None, ate: str | None = None) -> dict:
    d0, d1 = periodo(de, ate, dias_padrao=7, futuro=True)
    rows = con.execute("SELECT titulo, inicio, fim, dia_todo, local, agenda FROM g_eventos "
                       "WHERE substr(inicio, 1, 10) <= ? AND (CASE WHEN dia_todo = 1 "
                       "THEN substr(fim, 1, 10) > ? ELSE substr(fim, 1, 10) >= ? END) ORDER BY inicio",
                       (d1, d0, d0)).fetchall()  # dia inteiro: o Google grava o fim como exclusivo
    return {"de": d0, "ate": d1, "sincronizado_em": _quando(con, "google_em"),
            "eventos": [{k: r[k] for k in r.keys() if r[k] not in (None, "")} for r in rows]}


def tarefas(con, pendentes: bool = True, ate: str | None = None) -> dict:
    sql, p = "SELECT id, titulo, notas, vencimento, status, concluida, lista FROM g_tarefas WHERE 1=1", []
    if pendentes:
        sql += " AND status = 'needsAction'"
    if ate:
        sql += " AND vencimento <= ?"; p.append(_data(ate, hoje()).isoformat())
    sql += " ORDER BY vencimento IS NULL, vencimento" if pendentes else " ORDER BY concluida DESC LIMIT 50"
    rows = con.execute(sql, p).fetchall()
    return {"sincronizado_em": _quando(con, "google_em"),
            "tarefas": [{k: r[k] for k in r.keys() if r[k] not in (None, "")} for r in rows]}


def _quando(con, chave) -> str | None:
    t = db.meta_get(con, chave)
    return dt.datetime.fromtimestamp(float(t), TZ).strftime("%Y-%m-%d %H:%M") if t else None


# ---------------------------------------------------------------- métricas

def _semana(d: str) -> str:
    y, w, _ = dt.date.fromisoformat(d).isocalendar()
    return f"{y}-W{w:02d}"


def _grupo(d: str, agrupar: str) -> str:
    return {"dia": d, "semana": _semana(d), "mes": d[:7]}.get(agrupar, "total")


def _min(h: str) -> int:
    hh, mm = h.split(":")
    return int(hh) * 60 + int(mm)


def metricas(con, nome: str, de: str | None = None, ate: str | None = None, agrupar: str = "semana") -> dict:
    d0, d1 = periodo(de, ate, dias_padrao=30)
    dias = [(d, m) for d, _, m in dias_registrados(con, d0, d1)]
    grupos: dict[str, dict] = defaultdict(lambda: defaultdict(float))
    detalhes = []
    if nome == "exercicio":
        for d, fm in dias:
            for e in fm.get("exercicio") or []:
                g = grupos[_grupo(d, agrupar)]
                g[f"{e['tipo']}_sessoes"] += 1
                g[f"{e['tipo']}_km"] += e.get("distancia_km") or 0
                g[f"{e['tipo']}_min"] += e.get("duracao_min") or 0
                detalhes.append({"data": d, **e})
    elif nome == "gastos":
        for d, fm in dias:
            for x in fm.get("gastos") or []:
                g = grupos[_grupo(d, agrupar)]
                g["total"] += x.get("valor") or 0
                g[x.get("categoria", "outros")] += x.get("valor") or 0
                detalhes.append({"data": d, **x})
    elif nome == "sono":
        for d, fm in dias:
            s = fm.get("sono") or {}
            if s.get("acordou"):
                g = grupos[_grupo(d, agrupar)]
                g["_acordou_soma"] += _min(s["acordou"]); g["_acordou_n"] += 1
            if s:
                detalhes.append({"data": d, **s})
        for g in grupos.values():
            if g.get("_acordou_n"):
                m = round(g["_acordou_soma"] / g["_acordou_n"])
                g["acordou_media"] = f"{m // 60:02d}:{m % 60:02d}"
                g["dias"] = g["_acordou_n"]
            for k in ("_acordou_soma", "_acordou_n"):
                g.pop(k, None)
    elif nome == "humor":
        for d, fm in dias:
            if fm.get("humor"):
                g = grupos[_grupo(d, agrupar)]
                g["_s"] += fm["humor"]; g["_n"] += 1
                detalhes.append({"data": d, "humor": fm["humor"]})
        for g in grupos.values():
            g["media"] = round(g.pop("_s") / g.pop("_n"), 2)
    elif nome == "peso":
        for d, fm in dias:
            if fm.get("peso"):
                g = grupos[_grupo(d, agrupar)]
                g["_s"] += fm["peso"]; g["_n"] += 1
                detalhes.append({"data": d, "peso": fm["peso"]})
        for g in grupos.values():
            g["media"] = round(g.pop("_s") / g.pop("_n"), 2)
    elif nome in ("leitura", "filmes", "series"):
        for d, fm in dias:
            for x in fm.get(nome) or []:
                g = grupos[_grupo(d, agrupar)]
                chave = (x.get("livro") or x.get("serie")) if isinstance(x, dict) else x
                g[str(chave).strip("[]")] += (x.get("episodios") or 1) if isinstance(x, dict) and nome == "series" else 1
                detalhes.append({"data": d, **(x if isinstance(x, dict) else {"titulo": x})})
    else:
        return {"erro": "métrica deve ser exercicio, gastos, sono, humor, peso, leitura, filmes ou series"}
    def limpo(v):
        return int(v) if isinstance(v, float) and v.is_integer() else (round(v, 2) if isinstance(v, float) else v)
    resumo = {k: {kk: limpo(vv) for kk, vv in v.items() if vv not in (0, 0.0)}
              for k, v in sorted(grupos.items())}
    return {"metrica": nome, "de": d0, "ate": d1, "agrupado_por": agrupar, "resumo": resumo, "registros": detalhes}


PADROES_METRICA = [
    ("sono", re.compile(r"\bacordei\b", re.I)),
    ("exercicio", re.compile(r"\b(nadei|fui nadar|corri|fui correr|musculação|pilates|pedalei|caminhei)\b", re.I)),
    ("gastos", re.compile(r"R\$\s?\d", re.I)),
    ("leitura", re.compile(r"\b(li|lendo|ler)\b", re.I)),
    ("filmes/series", re.compile(r"\b(assisti|vi .*(epis|filme|série)|ep\.)", re.I)),
]


def metricas_nao_registradas(con, de: str | None = None, ate: str | None = None) -> dict:
    """Rede de segurança: acontecimentos que parecem métrica mas não foram registrados."""
    d0, d1 = periodo(de, ate, dias_padrao=14)
    faltando = []
    metricas_de = {d: m for d, _, m in dias_registrados(con, d0, d1)}
    for r in con.execute("SELECT id, data FROM notas WHERE tipo = 'diario' AND data BETWEEN ? AND ?", (d0, d1)):
        fm = metricas_de.get(r["data"], {})
        horas = {nome: {str(x.get("hora")) for x in fm.get(nome) or [] if isinstance(x, dict)}
                 for nome in ("exercicio", "gastos")}
        for e in con.execute("SELECT hora, texto FROM eventos WHERE nota_id = ?", (r["id"],)):
            for nome, rx in PADROES_METRICA:
                if not rx.search(e["texto"]):
                    continue
                ok = {
                    "sono": bool((fm.get("sono") or {}).get("acordou")),
                    "exercicio": e["hora"] in horas["exercicio"],
                    "gastos": e["hora"] in horas["gastos"],
                    "leitura": bool(fm.get("leitura")),
                    "filmes/series": bool(fm.get("filmes") or fm.get("series")),
                }[nome]
                if not ok:
                    faltando.append({"data": r["data"], "hora": e["hora"], "texto": e["texto"], "metrica": nome})
    return {"de": d0, "ate": d1, "possiveis_faltas": sorted(faltando, key=lambda x: (x["data"], x["hora"]))}


def linha_do_tempo(con, de: str | None = None, ate: str | None = None) -> dict:
    d0, d1 = periodo(de, ate, dias_padrao=7)
    itens = []
    for e in con.execute("SELECT data, hora, texto FROM eventos WHERE data BETWEEN ? AND ?", (d0, d1)):
        itens.append({"data": e["data"], "hora": e["hora"], "origem": "diario", "texto": e["texto"]})
    for r in con.execute("SELECT titulo, tipo, inicio, fim FROM midias WHERE apagado IS NULL ORDER BY rowid"):
        for campo, verbo in (("inicio", "Comecei"), ("fim", "Terminei")):
            d = str(r[campo] or "")
            if d0 <= d <= d1:
                itens.append({"data": d, "hora": None, "origem": r["tipo"], "texto": f"{verbo} {r['tipo']}: {r['titulo']}"})
    for g in con.execute("SELECT titulo, inicio FROM g_eventos WHERE substr(inicio,1,10) BETWEEN ? AND ?", (d0, d1)):
        itens.append({"data": g["inicio"][:10], "hora": g["inicio"][11:16] or None, "origem": "agenda",
                      "texto": g["titulo"]})
    for t in con.execute("SELECT titulo, concluida FROM g_tarefas WHERE status='completed' "
                         "AND substr(concluida,1,10) BETWEEN ? AND ?", (d0, d1)):
        itens.append({"data": t["concluida"][:10], "hora": None, "origem": "tarefa", "texto": f"Concluí: {t['titulo']}"})
    itens.sort(key=lambda x: (x["data"], x["hora"] or "99:99"))
    return {"de": d0, "ate": d1, "itens": itens}
