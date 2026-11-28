"""Indexa o vault no SQLite: notas, trechos (FTS5 + vetores) e eventos do diário."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sys
import time
from pathlib import Path

from . import db
from .config import EMBED_MODEL, EMBED_URL, IGNORAR_PASTAS, IGNORAR_SUFIXOS, VAULT
from .embed import EmbedIndisponivel, embed
from .vault import ler

MAX_TRECHO = 1200
LOTE_EMBED = 32
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
EVENTO = re.compile(r"^- (\d{2}:\d{2}) — (.+)$")
CAMPOS_TEXTO = {  # campos do frontmatter que viram um trecho pesquisável "Ficha"
    "titulo_original", "ano", "genero", "status", "inicio", "fim", "nota", "nota_critica",
    "plataforma", "diretor", "criador", "autor", "temporada", "episodio", "progresso",
    "prioridade", "prazo", "repo",
}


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


def ficha(tipo: str | None, titulo: str, fm: dict) -> str | None:
    """Resumo textual do frontmatter, para a busca achar 'filmes de terror que quero ver'."""
    itens = []
    for k, v in fm.items():
        if k not in CAMPOS_TEXTO or v in (None, "", []):
            continue
        if isinstance(v, list):
            v = ", ".join(str(x) for x in v)
        itens.append(f"{k}: {str(v).replace('[[', '').replace(']]', '')}")
    if tipo == "diario":
        for k in ("sono", "humor", "exercicio", "gastos", "leitura", "filmes", "series"):
            if fm.get(k):
                itens.append(f"{k}: {json.dumps(fm[k], ensure_ascii=False)}".replace("[[", "").replace("]]", ""))
    if not itens:
        return None
    return f"{tipo or 'nota'}: {titulo}\n" + "\n".join(itens)


def dividir(corpo: str, diario: bool = False) -> list[tuple[str, str]]:
    """Divide o corpo por cabeçalhos (#, ##, ###) e quebra seções longas por parágrafo."""
    secoes, atual, linhas = [], "", []
    for ln in corpo.splitlines():
        m = re.match(r"^(#{1,3})\s+(.+)$", ln)
        if m:
            secoes.append((atual, "\n".join(linhas)))
            atual, linhas = re.sub(r"^[^\w\d]+\s*", "", m.group(2)).strip(), []
        else:
            linhas.append(ln)
    secoes.append((atual, "\n".join(linhas)))

    out = []
    for secao, texto in secoes:
        texto = re.sub(r"^\s*-{3,}\s*$", "", texto, flags=re.M).strip()
        if secao == "Acontecimentos" and diario:
            # um trecho por acontecimento: a busca devolve a linha exata, não o dia inteiro
            for ln in texto.splitlines():
                if (e := EVENTO.match(ln.strip())):
                    out.append((f"Acontecimentos · {e.group(1)}", e.group(2).strip()))
            continue
        if len(re.sub(r"[\s\-*>]", "", texto)) < 3:
            continue
        if len(texto) <= MAX_TRECHO:
            out.append((secao, texto))
            continue
        bloco = ""
        for par in re.split(r"\n\s*\n", texto):
            if bloco and len(bloco) + len(par) > MAX_TRECHO:
                out.append((secao, bloco.strip()))
                bloco = ""
            bloco += par + "\n\n"
            while len(bloco) > MAX_TRECHO * 1.5:  # parágrafo gigante sem quebras
                out.append((secao, bloco[:MAX_TRECHO]))
                bloco = bloco[MAX_TRECHO:]
        if bloco.strip():
            out.append((secao, bloco.strip()))
    return out


def eventos_do_diario(corpo: str) -> list[tuple[str, str]]:
    m = re.search(r"^## Acontecimentos\s*\n(.*?)(?=^## |\Z)", corpo, re.M | re.S)
    if not m:
        return []
    return [(e.group(1), e.group(2).strip()) for ln in m.group(1).splitlines() if (e := EVENTO.match(ln.strip()))]


def _apagar_nota(con, nota_id: int) -> None:
    ids = [r[0] for r in con.execute("SELECT id FROM trechos WHERE nota_id = ?", (nota_id,))]
    if ids:
        marcas = ",".join("?" * len(ids))
        con.execute(f"DELETE FROM trechos_fts WHERE rowid IN ({marcas})", ids)
        if db.tem_vetores(con):
            con.execute(f"DELETE FROM trechos_vec WHERE rowid IN ({marcas})", ids)
    con.execute("DELETE FROM trechos WHERE nota_id = ?", (nota_id,))
    con.execute("DELETE FROM eventos WHERE nota_id = ?", (nota_id,))


def indexar_vault(con, forcar: bool = False) -> dict:
    vistos, novas, alteradas = set(), 0, 0
    existentes = {r["caminho"]: (r["id"], r["hash"]) for r in con.execute("SELECT id, caminho, hash FROM notas")}
    for p in arquivos_do_vault():
        rel = str(p.relative_to(VAULT))
        vistos.add(rel)
        bruto = p.read_bytes()
        h = hashlib.sha256(bruto).hexdigest()
        if not forcar and rel in existentes and existentes[rel][1] == h:
            continue
        fm, corpo = ler_tolerante(p)
        tipo = fm.get("tipo") if isinstance(fm.get("tipo"), str) else None
        titulo = titulo_da_nota(p, fm, corpo)
        st = p.stat()
        valores = dict(
            caminho=rel, pasta=rel.split("/")[0] if "/" in rel else "", tipo=tipo, titulo=titulo,
            data=data_da_nota(p, fm, tipo), status=fm.get("status"),
            fm=json.dumps(fm, ensure_ascii=False), corpo=corpo,
            links=json.dumps(sorted({m.strip() for m in WIKILINK.findall(corpo + json.dumps(fm, ensure_ascii=False))}),
                             ensure_ascii=False),
            hash=h, mtime=st.st_mtime, criado=st.st_ctime,
        )
        if rel in existentes:
            nota_id = existentes[rel][0]
            _apagar_nota(con, nota_id)
            con.execute(f"UPDATE notas SET {', '.join(f'{k} = :{k}' for k in valores)} WHERE id = :id",
                        {**valores, "id": nota_id})
            alteradas += 1
        else:
            cur = con.execute(f"INSERT INTO notas ({', '.join(valores)}) VALUES ({', '.join(':' + k for k in valores)})",
                              valores)
            nota_id = cur.lastrowid
            novas += 1

        trechos = dividir(corpo, diario=tipo == "diario")
        if (f := ficha(tipo, titulo, fm)):
            trechos.insert(0, ("Ficha", f))
        for i, (secao, texto) in enumerate(trechos):
            cur = con.execute("INSERT INTO trechos (nota_id, ordem, secao, texto) VALUES (?, ?, ?, ?)",
                              (nota_id, i, secao, texto))
            con.execute("INSERT INTO trechos_fts (rowid, titulo, secao, texto) VALUES (?, ?, ?, ?)",
                        (cur.lastrowid, titulo, secao, texto))
        if tipo == "diario":
            con.executemany("INSERT INTO eventos (nota_id, data, hora, texto) VALUES (?, ?, ?, ?)",
                            [(nota_id, valores["data"], hr, tx) for hr, tx in eventos_do_diario(corpo)])

    removidas = 0
    for rel, (nota_id, _) in existentes.items():
        if rel not in vistos:
            _apagar_nota(con, nota_id)
            con.execute("DELETE FROM notas WHERE id = ?", (nota_id,))
            removidas += 1
    con.commit()
    return {"notas": len(vistos), "novas": novas, "alteradas": alteradas, "removidas": removidas}


def gerar_vetores(con) -> dict:
    # Trocou o modelo de embedding: vetores antigos não são comparáveis, refaz todos.
    # Só apaga os antigos depois de confirmar que o servidor novo responde; senão a busca
    # semântica ficaria desligada até ele voltar (chave ausente, rede fora…).
    modelo = f"{EMBED_URL} {EMBED_MODEL}"
    anterior = db.meta_get(con, "embed_modelo")
    if anterior != modelo:
        if anterior is not None or db.tem_vetores(con):
            try:
                embed(["teste de conexão"])
            except EmbedIndisponivel as e:
                pend = con.execute("SELECT COUNT(*) FROM trechos WHERE vetor_ok = 0").fetchone()[0]
                return {"vetores": 0, "pendentes": pend,
                        "erro": f"modelo novo indisponível, vetores antigos mantidos: {e}"}
            con.execute("DROP TABLE IF EXISTS trechos_vec")
            con.execute("DELETE FROM meta WHERE chave = 'embed_dim'")
            con.execute("UPDATE trechos SET vetor_ok = 0")
        db.meta_set(con, "embed_modelo", modelo)
        con.commit()
    pendentes = con.execute(
        "SELECT t.id, n.titulo, t.secao, t.texto FROM trechos t JOIN notas n ON n.id = t.nota_id "
        "WHERE t.vetor_ok = 0 ORDER BY t.id").fetchall()
    feitos = 0
    try:
        for i in range(0, len(pendentes), LOTE_EMBED):
            lote = pendentes[i:i + LOTE_EMBED]
            vetores = embed([f"{r['titulo']} — {r['secao']}\n{r['texto']}"[:4000] for r in lote])
            db.garantir_tabela_vetores(con, len(vetores[0]))
            for r, v in zip(lote, vetores):
                con.execute("INSERT OR REPLACE INTO trechos_vec (rowid, embedding) VALUES (?, ?)",
                            (r["id"], json.dumps(v)))
                con.execute("UPDATE trechos SET vetor_ok = 1 WHERE id = ?", (r["id"],))
            con.commit()
            feitos += len(lote)
    except EmbedIndisponivel as e:
        return {"vetores": feitos, "pendentes": len(pendentes) - feitos, "erro": str(e)}
    return {"vetores": feitos, "pendentes": 0}


def indexar(con=None, vetores: bool = True, forcar: bool = False) -> dict:
    con = con or db.conectar()
    t0 = time.time()
    r = indexar_vault(con, forcar=forcar)
    if vetores:
        r.update(gerar_vetores(con))
    db.meta_set(con, "indexado_em", time.time())
    con.commit()
    r["segundos"] = round(time.time() - t0, 1)
    return r


if __name__ == "__main__":
    print(json.dumps(indexar(forcar="--forcar" in sys.argv, vetores="--sem-vetores" not in sys.argv),
                     ensure_ascii=False))
