"""Mídias e projetos ↔ banco: sincronização em 3 vias do frontmatter (F4).

Cada nota de filme/série/livro ou de projeto é UM registro (`midias` ou `projetos`), com
`vinculos.id_externo` = caminho da nota. O banco é o dono dos campos do frontmatter; o corpo da
nota (resenha, em aberto, histórico) continua sendo do vault. Mesma regra do diário
(`vault_diario.tres_vias`): só o arquivo mudou → importa; só o banco → exporta; os dois →
conflito, vence o mais recente.

Diferenças em relação ao diário:
  - o cortex não cria nem apaga notas: registro sem nota fica só no banco, e registro apagado no
    banco com a nota ainda lá volta a valer (a nota é restaurada no banco);
  - campos fora das colunas ficam em `extra` (JSON); na exportação cada chave é comparada e só as
    que mudaram são escritas.
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
from pathlib import Path

from .. import entidades as E
from ..vault import VAULT, ler_texto, texto as montar_texto
from .vault_diario import NOME, _fm, tres_vias

ENTIDADES_NOTA = ("midias", "projetos")
DATAS = {"inicio", "fim", "prazo"}
# coluna → chave do frontmatter (tipo não é exportado: decide a pasta)
CAMPOS_FM = {
    "midias": ("titulo", "titulo_original", "ano", "status", "inicio", "fim", "nota", "nota_critica", "plataforma"),
    "projetos": ("titulo", "status", "prioridade", "inicio", "prazo", "repo"),
}


def _valor_fm(col: str, v):
    if col in DATAS:
        try:
            return dt.date.fromisoformat(v)
        except ValueError:
            return v
    if col == "titulo":
        return v
    return _fm(col, v)


def _extra(v: str | None) -> dict:
    try:
        return json.loads(v) if v else {}
    except ValueError:
        return {}


def aplicar(fm, entidade: str, atual: dict, final: dict) -> bool:
    """Escreve no frontmatter só os campos em que `final` (banco) difere de `atual` (o que a nota
    produz hoje). Devolve se mudou."""
    mudou = False
    for col in CAMPOS_FM[entidade]:
        if E.normal(entidade, {col: atual.get(col)})[col] == E.normal(entidade, {col: final.get(col)})[col]:
            continue
        if final.get(col) is None:
            fm.pop(col, None)
        else:
            fm[col] = _valor_fm(col, final[col])
        mudou = True
    antes, depois = _extra(atual.get("extra")), _extra(final.get("extra"))
    for k in [*antes, *(k for k in depois if k not in antes)]:
        if antes.get(k) == depois.get(k):
            continue
        if k not in depois:
            fm.pop(k, None)
        else:
            fm[k] = depois[k]
        mudou = True
    return mudou


def sincronizar(con, p: Path, simular: bool = False) -> dict:
    """Sincroniza uma nota de mídia/projeto (as duas direções). Não faz commit.
    `p` pode não existir (a nota sumiu: o registro é apagado). Erro de YAML propaga."""
    from .vault import _json, itens_da_nota, titulo_da_nota

    rel = str(p.relative_to(VAULT))
    r = {"arquivo": rel, "novos": 0, "alterados": 0, "apagados": 0, "conflitos": 0, "exportado": None}
    texto = fm = corpo = None
    atual = None  # (entidade, valores) que a nota descreve hoje
    mtime = 0.0
    if p.exists():
        texto = p.read_text(encoding="utf-8")
        fm, corpo = ler_texto(texto)
        mtime = p.stat().st_mtime
        dados = _json(dict(fm))
        tipo = dados.get("tipo") if isinstance(dados.get("tipo"), str) else None
        itens = itens_da_nota(rel, tipo, titulo_da_nota(p, dados, corpo), dados)
        atual = itens.get(rel)

    vinc = None
    for id_ext, entidade, ent_id, base in con.execute(
            "SELECT id_externo, entidade, entidade_id, hash_base FROM vinculos WHERE fonte = ? AND origem = ?",
            (NOME, rel)).fetchall():
        if id_ext == rel and (atual is None or atual[0] == entidade):
            vinc = (entidade, ent_id, base)
        else:  # registro de outro tipo de nota (era diário, ou mudou de mídia para projeto)
            r["apagados"] += E.apagar(con, entidade, ent_id, NOME)
            E.desvincular(con, NOME, id_ext)

    if vinc is None:
        if atual is None:
            return r
        entidade, fv = atual
        ent_id = E.inserir(con, entidade, fv, NOME)
        r["novos"] += 1
        E.vincular(con, NOME, rel, rel, entidade, ent_id, E.hash_de(entidade, fv))
        return r

    entidade, ent_id, base = vinc
    fv = atual[1] if atual else None
    if fv is not None and E.valores_de(entidade, E.ler(con, entidade, ent_id)) is None \
            and E.hash_de(entidade, fv) == base:
        fv_final = fv  # apagado no banco, nota igual: a nota volta a valer (o cortex não apaga notas)
        r["alterados"] += E.alterar(con, entidade, ent_id, fv, NOME)
    else:
        fv_final = tres_vias(con, entidade, ent_id, base, fv, mtime, rel, None, r)
    if fv_final is None:
        E.desvincular(con, NOME, rel)
        return r
    final = E.normal(entidade, fv_final)
    if fm is not None and fv is not None and aplicar(fm, entidade, fv, final):
        novo = montar_texto(fm, corpo)
        if novo != texto:
            r["exportado"] = "".join(difflib.unified_diff(
                texto.splitlines(True), novo.splitlines(True), f"a/{rel}", f"b/{rel}", n=1))
            if not simular:
                p.write_text(novo, encoding="utf-8")
    h = E.hash_de(entidade, final)
    if h != base:
        E.vincular(con, NOME, rel, rel, entidade, ent_id, h)
    return r


def pendentes(con) -> list[Path]:
    """Notas cujo registro no banco mudou desde o último sync (gravado pelo cortex)."""
    out = []
    for entidade in ENTIDADES_NOTA:
        for linha in con.execute(
                f"SELECT t.*, v.origem AS _origem, v.hash_base AS _base FROM {entidade} t "
                f"JOIN vinculos v ON v.fonte = ? AND v.entidade = ? AND v.entidade_id = t.id AND v.id_externo = v.origem",
                (NOME, entidade)):
            if E.hash_de(entidade, E.valores_de(entidade, linha)) != linha["_base"]:
                out.append(VAULT / linha["_origem"])
    return out
