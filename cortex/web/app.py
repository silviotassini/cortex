"""Web app do cortex: Hoje, Linha do tempo, Estante, Busca, Métricas, Pendências e leitura de notas.

uv run cortex web   →  http://127.0.0.1:8765
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import threading
import urllib.parse
from collections import OrderedDict
from pathlib import Path

import markdown
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import consultas as c
from .. import db
from . import v2
from ..schema import CATEGORIAS_GASTO
from ..vault import VAULT, normalizar

AQUI = Path(__file__).parent
app = FastAPI(title="cortex", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=AQUI / "static"), name="static")
tpl = Jinja2Templates(directory=AQUI / "templates")

DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
ROTULO_STATUS = {"quero": "Quero", "em_andamento": "Em andamento", "concluido": "Concluído",
                 "abandonado": "Abandonado", "ideia": "Ideia", "ativo": "Ativo", "pausado": "Pausado",
                 "descartado": "Descartado"}
ICONES = {"diario": "✎", "filme": "🎬", "serie": "📺", "livro": "📚", "agenda": "📅", "tarefa": "✓",
          "projeto": "◆"}

_local = threading.local()


def con():
    """Uma conexão por thread (o FastAPI roda rotas síncronas num pool de threads)."""
    if getattr(_local, "con", None) is None:
        _local.con = db.conectar()
    c.atualizar_se_preciso(_local.con)
    return _local.con


# ---------------------------------------------------------------- filtros de template

def data_longa(s: str) -> str:
    d = dt.date.fromisoformat(str(s)[:10])
    return f"{DIAS[d.weekday()].capitalize()}, {d.day} de {MESES[d.month - 1]}"


def data_curta(s) -> str:
    if not s:
        return ""
    d = dt.date.fromisoformat(str(s)[:10])
    return f"{d.day} {MESES[d.month - 1]}" + ("" if d.year == c.hoje().year else f" {d.year}")


def relativo(s: str) -> str:
    d = dt.date.fromisoformat(str(s)[:10])
    n = (d - c.hoje()).days
    return {0: "hoje", 1: "amanhã", -1: "ontem"}.get(n, f"em {n} dias" if n > 0 else f"há {-n} dias")


def hora_evento(e: dict) -> str:
    if e.get("dia_todo"):
        return "dia todo"
    return str(e.get("inicio", ""))[11:16]


def link_nota(caminho: str | None) -> str:
    # Sem nota (registro feito sem vault e sem diário escrito no cortex): a linha do tempo.
    return "/nota/" + urllib.parse.quote(caminho) if caminho else "/linha"


tpl.env.filters.update(data_longa=data_longa, data_curta=data_curta, relativo=relativo,
                       hora_evento=hora_evento, link_nota=link_nota)
tpl.env.globals.update(ROTULO_STATUS=ROTULO_STATUS, ICONES=ICONES)
# muda a cada alteração do CSS/JS: o navegador nunca fica com a versão antiga em cache
VERSAO_ESTATICOS = hex(int(max((AQUI / "static" / f).stat().st_mtime for f in ("style.css", "htmx.min.js"))))[2:]
tpl.env.globals["VERSAO_ESTATICOS"] = VERSAO_ESTATICOS


def render(request: Request, nome: str, **ctx) -> HTMLResponse:
    if not nome.startswith("_"):
        try:
            ctx.setdefault("n_pendencias", v2.contar_pendencias(con()))
        except Exception:
            ctx.setdefault("n_pendencias", 0)
    return tpl.TemplateResponse(request, nome, {"pagina": nome.split(".")[0], **ctx})


tpl.env.filters.update(moeda=v2.moeda, num=v2.num)
tpl.env.globals["CATEGORIAS_GASTO"] = CATEGORIAS_GASTO


@app.middleware("http")
async def protege_escrita(request: Request, call_next):
    """Ações que escrevem (POST) só aceitam pedidos da própria página via HTMX.
    Outro site não consegue mandar o cabeçalho HX-Request sem passar pelo CORS (que não liberamos),
    e um Origin diferente do Host é recusado."""
    if request.method not in ("GET", "HEAD"):
        origem = request.headers.get("origin")
        host = request.headers.get("host", "")
        if request.headers.get("hx-request") != "true" or (origem and urllib.parse.urlsplit(origem).netloc != host):
            return JSONResponse({"erro": "pedido recusado"}, status_code=403)
    return await call_next(request)


# ---------------------------------------------------------------- Hoje

def metricas_do_dia(fm: dict) -> list[str]:
    chips = []
    sono = fm.get("sono") or {}
    if sono.get("acordou"):
        chips.append(f"acordou {sono['acordou']}")
    for e in fm.get("exercicio") or []:
        km = e.get("distancia_km")
        extra = f" {km:g} km".replace(".", ",") if km else (f" {e['duracao_min']} min" if e.get("duracao_min") else "")
        chips.append(f"{e['tipo'].replace('natacao', 'natação').replace('musculacao', 'musculação')}{extra}")
    gastos = [g for g in fm.get("gastos") or [] if g.get("categoria") != "transferencia"]
    if gastos:
        total = sum(g.get("valor") or 0 for g in gastos)
        chips.append("gastos R$ " + f"{total:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."))
    for l in fm.get("leitura") or []:
        chips.append("leu " + str(l.get("livro", "")).strip("[]"))
    for f in fm.get("filmes") or []:
        chips.append("viu " + str(f).strip("[]"))
    for s in fm.get("series") or []:
        chips.append(str(s.get("serie", "")).strip("[]") + (f" ({s['ate']})" if s.get("ate") else ""))
    if fm.get("humor"):
        chips.append(f"humor {fm['humor']}/5")
    return chips


def neste_dia(cn) -> list[dict]:
    h = c.hoje()
    alvos = [("há 1 semana", h - dt.timedelta(days=7)), ("há 1 mês", _menos_meses(h, 1)),
             ("há 1 ano", _menos_meses(h, 12))]
    out = []
    for rotulo, d in alvos:
        r = cn.execute("SELECT caminho, corpo FROM notas WHERE tipo = 'diario' AND data = ?", (d.isoformat(),)).fetchone()
        if r:
            resumo = c._secao(r["corpo"], "Resumo do dia")
            eventos = c._secao(r["corpo"], "Acontecimentos")
            out.append({"rotulo": rotulo, "data": d.isoformat(), "nota": r["caminho"],
                        "texto": (resumo or eventos or [""])[0]})
    return out


def _menos_meses(d: dt.date, n: int) -> dt.date:
    m = d.month - n
    ano, mes = d.year + (m - 1) // 12, (m - 1) % 12 + 1
    for dia in (d.day, 30, 29, 28):
        try:
            return dt.date(ano, mes, dia)
        except ValueError:
            continue
    return d


@app.get("/", response_class=HTMLResponse)
def hoje(request: Request):
    cn = con()
    h = c.hoje()
    eventos = c.agenda(cn, h.isoformat(), (h + dt.timedelta(days=1)).isoformat())["eventos"]
    abertas = c.tarefas(cn, pendentes=True)["tarefas"]
    limite = (h + dt.timedelta(days=7)).isoformat()
    tarefas = {
        "atrasadas": [t for t in abertas if t.get("vencimento") and t["vencimento"] < h.isoformat()],
        "hoje": [t for t in abertas if t.get("vencimento") == h.isoformat()],
        "proximas": [t for t in abertas if t.get("vencimento") and h.isoformat() < t["vencimento"] <= limite],
        "sem_data": [t for t in abertas if not t.get("vencimento")],
    }
    dia = c.diario(cn, h.isoformat(), h.isoformat())["dias"]
    dia = dia[0] if dia else None
    andamento = c.midia(cn, status="em_andamento")["itens"]
    ativos = c.projetos(cn, "ativo")["itens"]
    return render(request, "hoje.html", h=h.isoformat(), eventos=eventos, tarefas=tarefas, dia=dia,
                  chips=metricas_do_dia(dia["metricas"]) if dia else [], andamento=andamento,
                  projetos=ativos, neste_dia=neste_dia(cn), sinc=c._quando(cn, "google_em"),
                  dia_texto=cn.execute("SELECT 1 FROM notas WHERE tipo = 'diario' AND data = ?",
                                       (h.isoformat(),)).fetchone() is not None)


# ---------------------------------------------------------------- Linha do tempo

ORIGENS = ["diario", "filme", "serie", "livro", "agenda", "tarefa"]


def dias_da_linha(cn, ate: str, origens: list[str], dias: int = 14):
    d1 = dt.date.fromisoformat(ate)
    d0 = d1 - dt.timedelta(days=dias - 1)
    itens = [i for i in c.linha_do_tempo(cn, d0.isoformat(), d1.isoformat())["itens"] if i["origem"] in origens]
    resumos = {r["data"]: (c._secao(r["corpo"], "Resumo do dia") or [None])[0]
               for r in cn.execute("SELECT data, corpo FROM notas WHERE tipo='diario' AND data BETWEEN ? AND ?",
                                   (d0.isoformat(), d1.isoformat()))}
    grupos: OrderedDict[str, list] = OrderedDict()
    for i in sorted(itens, key=lambda x: (x["data"], x["hora"] or "99:99"), reverse=True):
        grupos.setdefault(i["data"], []).append(i)
    blocos = [{"data": d, "resumo": resumos.get(d) if "diario" in origens else None,
               "itens": sorted(v, key=lambda x: x["hora"] or "99:99")} for d, v in grupos.items()]
    return blocos, (d0 - dt.timedelta(days=1)).isoformat()


def _origens(request: Request) -> list[str]:
    escolhidas = request.query_params.getlist("o")
    return [o for o in escolhidas if o in ORIGENS] or ORIGENS


@app.get("/linha", response_class=HTMLResponse)
def linha(request: Request, ate: str | None = None):
    origens = _origens(request)
    blocos, proximo = dias_da_linha(con(), ate or c.hoje().isoformat(), origens)
    ctx = dict(blocos=blocos, proximo=proximo, origens=origens, todas=ORIGENS,
               qs="&".join(f"o={o}" for o in origens))
    if request.headers.get("HX-Request") and ate:
        return render(request, "_linha_dias.html", **ctx)
    return render(request, "linha.html", **ctx)


# ---------------------------------------------------------------- Estante

@app.get("/estante", response_class=HTMLResponse)
def estante(request: Request, tipo: str | None = None, status: str | None = None):
    itens = c.midia(con(), tipo or None, status or None)["itens"]
    ordem = {"em_andamento": 0, "quero": 1, "concluido": 2, "abandonado": 3}
    itens.sort(key=lambda i: (ordem.get(i["status"], 9), -(int(str(i.get("fim") or "0")[:4].strip() or 0)),
                              str(i.get("fim") or ""), i["titulo"]), reverse=False)
    grupos = OrderedDict()
    for i in itens:
        grupos.setdefault(i["status"], []).append(i)
    for st, lista in grupos.items():
        if st == "concluido":
            lista.sort(key=lambda i: str(i.get("fim") or ""), reverse=True)
    return render(request, "estante.html", grupos=grupos, tipo=tipo or "", status=status or "", total=len(itens))


# ---------------------------------------------------------------- Busca

@app.get("/busca", response_class=HTMLResponse)
def busca(request: Request, q: str = "", tipo: str = ""):
    r = c.buscar(con(), q, tipo=tipo or None, limite=15) if q.strip() else None
    if request.headers.get("HX-Request"):
        return render(request, "_resultados.html", r=r, q=q)
    return render(request, "busca.html", r=r, q=q, tipo=tipo)


def resposta_html(resp: dict) -> str:
    """Markdown da resposta (HTML do modelo escapado) com [n] virando link para a nota da fonte."""
    fontes = {f["n"]: f for f in resp.get("fontes", [])}
    corpo = markdown.markdown(html.escape(resp.get("resposta") or "", quote=False),
                              extensions=["sane_lists"])

    def cita(m):
        f = fontes.get(int(m.group(1)))
        if not f:
            return m.group(0)
        return (f'<a class="cita" href="{link_nota(f["nota"])}" title="{html.escape(f["titulo"])}">'
                f'{m.group(1)}</a>')
    return re.sub(r"\[(\d+)\]", cita, corpo)


@app.get("/perguntar", response_class=HTMLResponse)
def perguntar(request: Request, q: str = "", tipo: str = ""):
    from ..perguntar import perguntar as rag
    resp = rag(con(), q, tipo=tipo or None) if q.strip() else None
    if resp:
        resp["html"] = resposta_html(resp)
    if request.headers.get("HX-Request"):
        return render(request, "_resposta.html", resp=resp)
    r = c.buscar(con(), q, tipo=tipo or None, limite=15) if q.strip() else None
    return render(request, "busca.html", r=r, q=q, tipo=tipo, resp=resp)


# ---------------------------------------------------------------- Nota

WIKI = re.compile(r"\[\[([^\]|#]+)(#[^\]|]*)?(?:\|([^\]]*))?\]\]")


def _alvo_wikilink(cn, nome: str) -> str | None:
    alvo = normalizar(nome)
    for r in cn.execute("SELECT caminho, titulo FROM notas"):
        if alvo in (normalizar(r["caminho"].rsplit("/", 1)[-1][:-3]), normalizar(r["titulo"] or "")):
            return r["caminho"]
    return None


def renderizar_markdown(cn, texto: str) -> str:
    texto = re.sub(r"^\s*---\n.*?\n---\n", "", texto, count=1, flags=re.S)

    def troca(m):
        nome, rotulo = m.group(1).strip(), (m.group(3) or m.group(1)).strip()
        caminho = _alvo_wikilink(cn, nome)
        if caminho:
            return f'<a class="wiki" href="{link_nota(caminho)}">{html.escape(rotulo)}</a>'
        return f'<span class="wiki vazio" title="nota ainda não existe">{html.escape(rotulo)}</span>'

    texto = WIKI.sub(troca, texto)
    texto = re.sub(r"^(\s*)- \[x\]", r"\1- ☑", texto, flags=re.M)
    texto = re.sub(r"^(\s*)- \[ \]", r"\1- ☐", texto, flags=re.M)
    return markdown.markdown(texto, extensions=["tables", "fenced_code", "sane_lists"])


@app.get("/nota/{caminho:path}", response_class=HTMLResponse)
def nota(request: Request, caminho: str):
    cn = con()
    r = cn.execute("SELECT * FROM notas WHERE caminho = ?", (caminho,)).fetchone()  # só o que está no índice
    if not r:
        return HTMLResponse("<p>Nota não encontrada.</p>", status_code=404)
    do_cortex = r["fonte"] == "cortex"
    texto = r["corpo"] or "" if do_cortex else (VAULT / r["caminho"]).read_text(encoding="utf-8")
    fm = json.loads(r["fm"])
    citado_por = [dict(x) for x in cn.execute(
        "SELECT caminho, titulo, tipo, data FROM notas WHERE links LIKE ? AND caminho != ? ORDER BY data DESC LIMIT 30",
        (f'%"{r["caminho"].rsplit("/", 1)[-1][:-3]}"%', r["caminho"]))]
    obsidian = None if do_cortex else "obsidian://open?" + urllib.parse.urlencode(
        {"vault": VAULT.name, "file": r["caminho"][:-3]}, quote_via=urllib.parse.quote)
    props = {k: (", ".join(map(str, v)) if isinstance(v, list) and all(not isinstance(x, dict) for x in v) else v)
             for k, v in fm.items() if v not in (None, "", []) and k not in ("titulo", "tags")}
    return render(request, "nota.html", n=dict(r), html_nota=renderizar_markdown(cn, texto), props=props,
                  citado_por=citado_por, obsidian=obsidian)


# ---------------------------------------------------------------- Notas criadas no cortex (F5)

@app.get("/notas/nova", response_class=HTMLResponse)
def nota_nova(request: Request, tipo: str = "", data: str = ""):
    if tipo == "diario" and not data:
        data = c.hoje().isoformat()
    return render(request, "nota_form.html", n={"titulo": "", "corpo": "", "tipo": tipo, "data": data}, nova=True)


@app.get("/editar/{caminho:path}", response_class=HTMLResponse)
def nota_editar(request: Request, caminho: str):
    from .. import notas
    r = notas.ler(con(), caminho)
    if not r:
        return HTMLResponse("<p>Só notas criadas no cortex podem ser editadas aqui.</p>", status_code=404)
    fm = json.loads(r["fm"] or "{}")
    return render(request, "nota_form.html", nova=False,
                  n={"caminho": caminho, "titulo": r["titulo"], "corpo": r["corpo"], "tipo": r["tipo"] or "",
                     "data": fm.get("data") or ""})


@app.post("/acao/nota", response_class=HTMLResponse)
def acao_nota(request: Request, titulo: str = Form(""), corpo: str = Form(""), tipo: str = Form(""),
              data: str = Form(""), caminho: str = Form(""), apagar: str = Form("")):
    from .. import notas
    cn = con()
    try:
        if apagar and caminho:
            notas.apagar(cn, caminho)
            destino = "/"
        elif caminho:
            destino = link_nota(notas.editar(cn, caminho, titulo, corpo, tipo, data)["caminho"])
        else:
            destino = link_nota(notas.criar(cn, titulo, corpo, tipo, data)["caminho"])
        cn.commit()
    except notas.NotaInvalida as e:
        cn.rollback()
        return HTMLResponse(f'<p class="erro-texto">{html.escape(str(e))}</p>')
    return HTMLResponse("", headers={"HX-Redirect": destino})


# ---------------------------------------------------------------- Fatura do cartão

@app.get("/fatura", response_class=HTMLResponse)
def fatura(request: Request, f: str = ""):
    from .. import faturas as F
    cn = con()
    todas = F.faturas(cn)
    atual = next((x for x in todas if x["fatura"] == f), todas[0] if todas else None)
    return render(request, "fatura.html", faturas=todas, f=atual,
                  itens=F.a_revisar(cn, atual["fatura"]) if atual else [])


@app.post("/acao/fatura/importar", response_class=HTMLResponse)
async def acao_fatura_importar(request: Request):
    import tempfile
    from .. import faturas as F
    form = await request.form()
    arquivo = form.get("arquivo")
    if not arquivo or not getattr(arquivo, "filename", ""):
        return HTMLResponse('<span class="erro-texto">Escolha o PDF da fatura.</span>')
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(await arquivo.read())
        tmp.flush()
        try:
            r = F.importar(con(), Path(tmp.name), senha=(form.get("senha") or "").strip() or None)
        except (F.FaturaInvalida, ValueError) as e:
            return HTMLResponse(f'<span class="erro-texto">{html.escape(str(e))[:300]}</span>')
    return HTMLResponse("", headers={"HX-Redirect": f"/fatura?f={r['fatura']}"})


@app.post("/acao/fatura/{fatura_id}/incluir-pendentes", response_class=HTMLResponse)
def acao_fatura_incluir_todos(request: Request, fatura_id: str):
    from .. import faturas as F
    cn = con()
    if not cn.in_transaction:
        cn.execute("BEGIN IMMEDIATE")
    try:
        F.incluir_pendentes(cn, fatura_id)
        cn.commit()
    except BaseException:
        cn.rollback()
        raise
    return HTMLResponse("", headers={"HX-Redirect": f"/fatura?f={fatura_id}"})


@app.post("/acao/fatura/item/{item_id}", response_class=HTMLResponse)
def acao_fatura_item(request: Request, item_id: str, acao: str = Form(...), categoria: str = Form("")):
    from .. import faturas as F
    cn = con()
    erro = None
    if not cn.in_transaction:
        cn.execute("BEGIN IMMEDIATE")
    try:
        {"incluir": lambda: F.incluir(cn, item_id, categoria or None),
         "descartar": lambda: F.descartar(cn, item_id),
         "mesmo": lambda: F.e_o_mesmo(cn, item_id),
         "diferente": lambda: F.nao_e_o_mesmo(cn, item_id),
         "desfazer": lambda: F.desfazer(cn, item_id)}[acao]()
        cn.commit()
    except (F.FaturaInvalida, KeyError) as e:
        cn.rollback()
        erro = str(e)
    except BaseException:
        cn.rollback()
        raise
    it = cn.execute("SELECT i.*, g.data AS g_data, g.valor AS g_valor, g.descricao AS g_descricao, "
                    "g.categoria AS g_categoria FROM fatura_itens i LEFT JOIN gastos g ON g.id = i.gasto_id "
                    "WHERE i.id = ?", (item_id,)).fetchone()
    if not it:
        return HTMLResponse('<li class="erro">Item não encontrado.</li>')
    return render(request, "_fatura_item.html", it=dict(it), erro=erro)


# ---------------------------------------------------------------- Métricas e Pendências (v2)

@app.get("/metricas", response_class=HTMLResponse)
def metricas(request: Request, p: str = "30"):
    p = p if p in v2.PERIODOS else "30"
    return render(request, "metricas.html", m=v2.dados_metricas(con(), p), p=p, periodos=v2.PERIODOS)


@app.get("/metricas/treinos", response_class=HTMLResponse)
def metricas_treinos(request: Request, p: str = "30", semana: str = ""):
    p = p if p in v2.PERIODOS else "30"
    return render(request, "metricas_treinos.html", m=v2.lista_treinos(con(), p, semana or None), p=p,
                  periodos=v2.PERIODOS)


@app.get("/metricas/gastos", response_class=HTMLResponse)
def metricas_gastos(request: Request, p: str = "30", cat: str = "", cartao: str = ""):
    if p == "cartao":  # link antigo da aba Cartão
        p, cartao = "tudo", "1"
    p = p if p in v2.PERIODOS else "30"
    cartao = cartao == "1"
    return render(request, "metricas_gastos.html", m=v2.lista_gastos(con(), p, cat.strip() or None, cartao),
                  p=p, cartao=cartao,
                  periodos=v2.PERIODOS)


@app.get("/pendencias", response_class=HTMLResponse)
def pendencias(request: Request):
    return render(request, "pendencias.html", pend=v2.pendencias(con()))


# ---------------------------------------------------------------- Ações (v2)

@app.post("/acao/tarefa/{tarefa_id}", response_class=HTMLResponse)
def acao_tarefa(request: Request, tarefa_id: str, feita: str = Form("1"), contexto: str = Form("")):
    from ..conectores.google import marcar_tarefa
    cn = con()
    try:
        marcar_tarefa(cn, tarefa_id, feita == "1")
    except Exception as e:
        return HTMLResponse(f'<li class="erro">Não consegui falar com o Google: {html.escape(str(e))[:200]}</li>')
    r = cn.execute("SELECT id, titulo, notas, vencimento, status FROM g_tarefas WHERE id = ?", (tarefa_id,)).fetchone()
    return render(request, "_tarefa.html", t=dict(r), contexto=contexto)


@app.post("/acao/conflito/{conflito_id}", response_class=HTMLResponse)
def acao_conflito(request: Request, conflito_id: int, escolha: str = Form(...)):
    cn = con()
    try:
        k = v2.resolver_conflito(cn, conflito_id, escolha)
    except (v2.AcaoInvalida, ValueError, KeyError) as e:
        return HTMLResponse(f'<li class="erro">{html.escape(str(e))[:200]}</li>')
    return render(request, "_conflito.html", k=k)


@app.post("/acao/midia", response_class=HTMLResponse)
def acao_midia(request: Request, obra: str = Form(...), acao: str = Form(...), valor: str = Form("")):
    cn = con()
    erro = None
    try:
        v2.acao_midia(cn, obra, acao, valor)
    except (v2.AcaoInvalida, ValueError, KeyError) as e:
        erro = str(e)
    item = next((o for o in c.midia(cn)["itens"] if o["id"] == obra), None)
    if not item:
        return HTMLResponse('<li class="erro">Obra não encontrada.</li>')
    return render(request, "_obra.html", o=item, erro=erro, feito=None if erro else acao)


@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({
        "name": "cortex", "short_name": "cortex", "start_url": "/", "scope": "/", "display": "standalone",
        "lang": "pt-BR", "background_color": "#f6f6f3", "theme_color": "#f6f6f3",
        "icons": [{"src": "/static/icone-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/static/icone-512.png", "sizes": "512x512", "type": "image/png"},
                  {"src": "/static/icone.svg", "sizes": "any", "type": "image/svg+xml"}],
    }, media_type="application/manifest+json")


@app.get("/ir")
def ir(q: str):
    """Atalho: /ir?q=Herege abre a nota se o nome bater, senão busca."""
    caminho = _alvo_wikilink(con(), q)
    return RedirectResponse(link_nota(caminho) if caminho else "/busca?q=" + urllib.parse.quote(q))


def main(host: str = "127.0.0.1", porta: int = 8765) -> None:
    import uvicorn
    uvicorn.run(app, host=host, port=porta, log_level="warning")
