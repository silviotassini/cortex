"""Diário ↔ banco: sincronização em 3 vias do frontmatter das notas diárias (F3).

O banco é o dono das métricas do diário (`dias`, `exercicios`, `gastos`, `consumos`); o
frontmatter é uma cópia que também pode ser editada à mão no Obsidian. Para cada registro,
`vinculos.hash_base` guarda o hash do último ponto em que banco e arquivo concordavam:

  arquivo mudou | banco mudou | ação
  não           | não         | nada
  sim           | não         | importa (edição manual)
  não           | sim         | exporta (grava no frontmatter)
  sim           | sim         | conflito: vence o mais recente (mtime × `atualizado`), o outro
                                lado vai para `conflitos` e aparece em Pendências

Chave de cada registro dentro do arquivo (`vinculos.id_externo` = '<arquivo>#<chave>'):
  dia                     sono e humor (um por arquivo)
  exercicio:<id>          o item ganha um `id` curto no frontmatter, para não depender da posição
  gastos:<id>             idem
  leitura:<título>        um por obra e dia (como o `cortex.diario` já garantia)
  filmes:<título>, series:<título>

A escrita no arquivo só troca os campos cujo valor (normalizado) difere do banco: formatação,
aspas e campos desconhecidos ficam como estavam.
"""

from __future__ import annotations

import difflib
import secrets
from pathlib import Path

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import DoubleQuotedScalarString as Q

from .. import entidades as E
from ..config import PASTA_TEMPLATES
from ..vault import DIARIO, VAULT, ler_texto, normalizar, texto as montar_texto

NOME = "vault"
ORDEM = ["tipo", "data", "sono", "humor", "peso", "exercicio", "gastos", "leitura", "filmes", "series"]
TEMPLATE = VAULT / PASTA_TEMPLATES / "log_diario.md"
ENTIDADES_DIA = ("dias", "exercicios", "gastos", "consumos")
# Gastos incluídos a partir da fatura do cartão ficam só no banco (não poluem o diário).
FORA_DO_DIARIO = {"gastos": " AND NOT EXISTS (SELECT 1 FROM fatura_itens f WHERE f.gasto_id = t.id "
                            "AND f.situacao = 'incluido')"}
# lista do frontmatter → (entidade, tipo de consumo)
LISTAS = {"exercicio": ("exercicios", None), "gastos": ("gastos", None),
          "leitura": ("consumos", "livro"), "filmes": ("consumos", "filme"), "series": ("consumos", "serie")}
LISTA_DO_CONSUMO = {"livro": "leitura", "filme": "filmes", "serie": "series"}
COM_ID = ("exercicio", "gastos")
# campo no item do frontmatter → coluna, na ordem em que um item novo é escrito
CAMPOS_ITEM = {
    "exercicio": (("tipo", "tipo"), ("hora", "hora"), ("distancia_km", "distancia_km"),
                  ("duracao_min", "duracao_min"), ("obs", "obs")),
    "gastos": (("valor", "valor"), ("descricao", "descricao"), ("categoria", "categoria"), ("hora", "hora")),
    "leitura": (("livro", "titulo"), ("progresso", "progresso")),
    "filmes": (("titulo", "titulo"),),  # o item costuma ser só a string "[[Título]]"
    "series": (("serie", "titulo"), ("episodios", "episodios"), ("ate", "ate")),
}
SONO = (("dormiu", "dormiu"), ("acordou", "acordou"), ("qualidade", "sono_qualidade"))
HORAS = {"hora", "dormiu", "acordou"}
_ALFABETO = "abcdefghijkmnpqrstuvwxyz23456789"


# ---------------------------------------------------------------- valores do frontmatter

def _num(v):
    if isinstance(v, bool) or v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return v
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def _int(v):
    n = _num(v)
    return int(n) if n is not None and float(n).is_integer() else None


def _txt(v):
    return None if v in (None, "", []) else str(v)


def _titulo(v) -> str:
    return str(v or "").strip().strip("[]").strip()


def _lista(v) -> list:
    return v if isinstance(v, list) else []


def coluna(col: str, v):
    """Valor do frontmatter → valor da coluna (None se vazio ou inválido)."""
    if col == "titulo":
        return _titulo(v) or None
    if col in E.REAIS:
        return _num(v)
    if col in E.INTEIROS:
        return _int(v)
    return _txt(v)


def _fm(col: str, v):
    """Valor da coluna → como escrever no frontmatter."""
    if col == "titulo":
        return f"[[{v}]]"
    if col in HORAS:
        return Q(v)  # entre aspas: 04:30 sem aspas vira número em parsers YAML 1.1
    if col in E.REAIS:
        return int(v) if float(v).is_integer() else v
    return v


def _igual(col: str, a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if col in E.REAIS:
        return float(a) == float(b)
    return str(a) == str(b)


def valores_item(lista: str, x, data: str) -> dict | None:
    """Item de uma lista do frontmatter → valores da entidade (None: não vira registro)."""
    _, tipo = LISTAS[lista]
    if not isinstance(x, dict):
        if tipo is None:
            return None
        x = {CAMPOS_ITEM[lista][0][0]: x}
    v = {"data": data}
    if tipo:
        v["tipo"] = tipo
    for campo, col in CAMPOS_ITEM[lista]:
        v[col] = coluna(col, x.get(campo))
    if tipo and not v["titulo"]:
        return None
    return v


def valores_dia(fm, data: str) -> dict:
    sono = fm.get("sono") if isinstance(fm.get("sono"), dict) else {}
    v = {"data": data, "humor": coluna("humor", fm.get("humor")),
         "peso": coluna("peso", fm.get("peso"))}
    for campo, col in SONO:
        v[col] = coluna(col, sono.get(campo))
    return v


def _novo_id(usados: set, lista: str) -> str:
    while True:
        ident = secrets.choice(_ALFABETO[:24]) + "".join(secrets.choice(_ALFABETO) for _ in range(5))
        if f"{lista}:{ident}" not in usados:
            usados.add(f"{lista}:{ident}")
            return ident


def _chave_titulo(lista: str, titulo: str, usados: set) -> str:
    base = chave = f"{lista}:{normalizar(titulo)}"
    n = 2
    while chave in usados:
        chave, n = f"{base}~{n}", n + 1
    usados.add(chave)
    return chave


def ler_arquivo(fm, data: str):
    """(itens {chave: (entidade, valores)}, posições {(lista, i): chave}, sem_chave [(lista, i, valores)])."""
    itens = {"dia": ("dias", valores_dia(fm, data))}
    pos, sem_chave, usados = {}, [], {"dia"}
    for lista, (entidade, _) in LISTAS.items():
        for i, x in enumerate(_lista(fm.get(lista))):
            v = valores_item(lista, x, data)
            if v is None:
                continue
            if lista in COM_ID:
                ident = x.get("id")
                chave = f"{lista}:{ident}" if isinstance(ident, (str, int)) and str(ident).strip() else None
                if chave is None or chave in usados:
                    sem_chave.append((lista, i, v))
                    continue
                usados.add(chave)
            else:
                chave = _chave_titulo(lista, v["titulo"], usados)
            itens[chave] = (entidade, v)
            pos[(lista, i)] = chave
    return itens, pos, sem_chave


# ---------------------------------------------------------------- escrita no frontmatter

def ordenar(fm: CommentedMap) -> CommentedMap:
    novo = CommentedMap()
    for k in ORDEM + [k for k in fm if k not in ORDEM]:
        if k in fm and fm[k] not in (None, [], {}):
            novo[k] = fm[k]
        elif k in ("tipo", "data"):
            novo[k] = fm.get(k)
    return novo


def _campo(m, campo: str, col: str, novo) -> bool:
    if _igual(col, coluna(col, m.get(campo)), novo):
        return False
    if novo is None:
        del m[campo]
    else:
        m[campo] = _fm(col, novo)
    return True


def _novo_item(lista: str, chave: str, v: dict):
    if lista == "filmes":
        return _fm("titulo", v["titulo"])
    m = CommentedMap()
    for campo, col in CAMPOS_ITEM[lista]:
        if v.get(col) is not None:
            m[campo] = _fm(col, v[col])
    if lista in COM_ID:
        m["id"] = chave.split(":", 1)[1]
    return m


def aplicar(fm, final: dict, pos: dict) -> bool:
    """Leva o estado final (banco) para o frontmatter, mexendo só no que difere. Devolve se mudou."""
    mudou = False
    if "dia" in final:
        v = final["dia"][2]
        sono = fm.get("sono") if isinstance(fm.get("sono"), dict) else None
        if sono is None and any(v[col] is not None for _, col in SONO):
            sono = fm["sono"] = CommentedMap()
        if sono is not None:
            for campo, col in SONO:
                mudou |= _campo(sono, campo, col, v[col])
            if not sono:
                del fm["sono"]
        mudou |= _campo(fm, "humor", "humor", v["humor"])
        mudou |= _campo(fm, "peso", "peso", v["peso"])
    for lista in LISTAS:
        atual = fm.get(lista)
        seq = atual if isinstance(atual, list) else []
        nova, vistos, mexeu = CommentedSeq(), set(), False
        for i, x in enumerate(seq):
            chave = pos.get((lista, i))
            if chave is None:  # não vira registro (item inválido): fica como está
                nova.append(x)
                continue
            if chave not in final:
                mexeu = True
                continue
            vistos.add(chave)
            v = final[chave][2]
            if isinstance(x, dict):
                for campo, col in CAMPOS_ITEM[lista]:
                    mexeu |= _campo(x, campo, col, v.get(col))
                if lista in COM_ID and str(x.get("id")) != chave.split(":", 1)[1]:
                    x["id"] = chave.split(":", 1)[1]
                    mexeu = True
                nova.append(x)
            elif _igual("titulo", coluna("titulo", x), v["titulo"]):
                nova.append(x)
            else:
                nova.append(_fm("titulo", v["titulo"]))
                mexeu = True
        for chave, (_, _, v) in final.items():
            if chave.startswith(lista + ":") and chave not in vistos:
                nova.append(_novo_item(lista, chave, v))
                mexeu = True
        if mexeu:
            mudou = True
            if nova:
                fm[lista] = nova
            elif lista in fm:
                del fm[lista]
    return mudou


# ---------------------------------------------------------------- sincronização

def tres_vias(con, entidade: str, ent_id: str, base: str, fv: dict | None, mtime: float,
              id_externo: str, data: str | None, r: dict) -> dict | None:
    """Decide um registro que tem vínculo: compara arquivo (fv) e banco com a base do último sync,
    aplica no banco o que veio do arquivo e devolve o valor final (None = apagado)."""
    linha = E.ler(con, entidade, ent_id)
    b = E.valores_de(entidade, linha)
    hf, hd = E.hash_de(entidade, fv), E.hash_de(entidade, b)

    def importar() -> None:
        if fv is None:
            r["apagados"] += E.apagar(con, entidade, ent_id, NOME)
        else:
            r["alterados"] += E.alterar(con, entidade, ent_id, fv, NOME)

    if hf != base and hd == base:      # só o arquivo mudou: importa
        importar()
        return fv
    if hf == base or hf == hd:         # nada mudou, ou só o banco, ou os dois iguais
        return b
    externo = linha is None or mtime > E.instante(linha["atualizado"])  # os dois mudaram
    E.registrar_conflito(con, entidade, ent_id, NOME, id_externo, data, b, fv, "externo" if externo else "banco")
    r["conflitos"] += 1
    if externo:
        importar()
    return fv if externo else b


def arquivo_da_data(con, data: str) -> Path:
    r = con.execute("SELECT v.origem FROM dias d JOIN vinculos v ON v.fonte = ? AND v.entidade = 'dias' "
                    "AND v.entidade_id = d.id WHERE d.data = ? ORDER BY d.apagado IS NOT NULL, d.rowid LIMIT 1",
                    (NOME, data)).fetchone()
    return VAULT / r[0] if r else DIARIO / f"{data}.md"


def _sem_vinculo(con, data: str):
    """Registros vivos da data que ainda não estão em nenhum arquivo (gravados pelo cortex)."""
    for entidade in ENTIDADES_DIA:
        for linha in con.execute(
                f"SELECT * FROM {entidade} t WHERE data = ? AND apagado IS NULL AND NOT EXISTS ("
                f"SELECT 1 FROM vinculos v WHERE v.fonte = ? AND v.entidade = ? AND v.entidade_id = t.id)"
                f"{FORA_DO_DIARIO.get(entidade, '')} ORDER BY rowid", (data, NOME, entidade)):
            yield entidade, linha


def sincronizar(con, p: Path, data: str, simular: bool = False) -> dict:
    """Sincroniza um arquivo de diário com o banco (as duas direções). Não faz commit.

    `p` pode não existir: é criado (a partir do modelo) se o banco tiver registros da data.
    Erro de YAML propaga: o chamador pula o arquivo sem mexer nos registros.
    """
    rel = str(p.relative_to(VAULT))
    r = {"arquivo": rel, "novos": 0, "alterados": 0, "apagados": 0, "conflitos": 0, "exportado": None}
    if p.exists():
        texto = p.read_text(encoding="utf-8")
        fm, corpo = ler_texto(texto)
        mtime = p.stat().st_mtime
        arq, pos, sem_chave = ler_arquivo(fm, data)
    else:
        texto = fm = corpo = None
        mtime, arq, pos, sem_chave = 0.0, {}, {}, []

    vinc = {}
    for id_ext, entidade, ent_id, base in con.execute(
            "SELECT id_externo, entidade, entidade_id, hash_base FROM vinculos WHERE fonte = ? AND origem = ?",
            (NOME, rel)).fetchall():
        if "#" not in id_ext:  # a nota era mídia/projeto e virou diário
            E.apagar(con, entidade, ent_id, NOME)
            E.desvincular(con, NOME, id_ext)
            continue
        vinc[id_ext.split("#", 1)[1]] = (entidade, ent_id, base)

    # Registros gravados pelo cortex que ainda não estão no arquivo.
    usados = set(arq) | set(vinc)
    do_banco = {}  # chave → (entidade, id, valores)
    for entidade, linha in list(_sem_vinculo(con, data)):
        v = E.valores_de(entidade, linha)
        if entidade in ("exercicios", "gastos"):
            lista = "exercicio" if entidade == "exercicios" else "gastos"
            do_banco[f"{lista}:{_novo_id(usados, lista)}"] = (entidade, linha["id"], v)
            continue
        chave = "dia" if entidade == "dias" else f"{LISTA_DO_CONSUMO[v['tipo']]}:{normalizar(v['titulo'])}"
        dono = vinc.get(chave) or do_banco.get(chave)
        if dono:  # duplicata (mesmo dia ou mesma obra no dia): junta no registro que já existe
            E.alterar(con, dono[0], dono[1], {k: x for k, x in v.items() if x is not None}, NOME)
            E.apagar(con, entidade, linha["id"], NOME)
            if chave in do_banco:
                do_banco[chave] = (dono[0], dono[1], E.valores_de(dono[0], E.ler(con, dono[0], dono[1])))
            continue
        usados.add(chave)
        do_banco[chave] = (entidade, linha["id"], v)

    final = {}  # chave → (entidade, id, valores): o que vale depois da sincronização
    for chave in dict.fromkeys([*vinc, *arq]):
        fv = arq[chave][1] if chave in arq else None
        if chave in vinc:
            entidade, ent_id, base = vinc[chave]
            vf = tres_vias(con, entidade, ent_id, base, fv, mtime, f"{rel}#{chave}", data, r)
            if vf is not None:
                final[chave] = (entidade, ent_id, vf)
        elif chave in do_banco:                    # nos dois lados, sem vínculo: junta (banco por cima)
            entidade, ent_id, b = do_banco.pop(chave)
            junto = {**fv, **{k: x for k, x in b.items() if x is not None}}
            E.alterar(con, entidade, ent_id, junto, NOME)
            final[chave] = (entidade, ent_id, E.normal(entidade, junto))
        else:                                      # escrito à mão no arquivo: novo registro
            entidade = arq[chave][0]
            final[chave] = (entidade, E.inserir(con, entidade, fv, NOME), fv)
            r["novos"] += 1
    for lista, i, v in sem_chave:                  # item novo sem id: ganha um
        chave = f"{lista}:{_novo_id(usados, lista)}"
        entidade = LISTAS[lista][0]
        final[chave] = (entidade, E.inserir(con, entidade, v, NOME), v)
        pos[(lista, i)] = chave
        r["novos"] += 1
    final.update(do_banco)

    # Exporta: o arquivo passa a refletir o banco.
    if fm is None and final:
        modelo = (TEMPLATE.read_text(encoding="utf-8") if TEMPLATE.exists()
                  else "---\ntipo: diario\ndata: {{date:YYYY-MM-DD}}\n---\n")
        fm, corpo = ler_texto(modelo.replace("{{date:YYYY-MM-DD}}", data))
    if fm is not None and (aplicar(fm, final, pos) or texto is None):
        fm.setdefault("tipo", "diario")
        fm.setdefault("data", data)
        novo = montar_texto(ordenar(fm), corpo)
        if novo != texto:
            r["exportado"] = "".join(difflib.unified_diff(
                (texto or "").splitlines(True), novo.splitlines(True), f"a/{rel}", f"b/{rel}", n=1))
            if not simular:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(novo, encoding="utf-8")

    for chave, (entidade, ent_id, v) in final.items():
        h = E.hash_de(entidade, v)
        if chave not in vinc or vinc[chave][1:] != (ent_id, h):
            E.vincular(con, NOME, f"{rel}#{chave}", rel, entidade, ent_id, h)
    for chave in vinc:
        if chave not in final:
            E.desvincular(con, NOME, f"{rel}#{chave}")
    return r


def datas_pendentes(con) -> dict[str, Path]:
    """Datas em que o banco tem algo que o vault ainda não tem (gravado pelo cortex, alterado ou apagado)."""
    out = {}
    for entidade in ENTIDADES_DIA:
        for linha in con.execute(
                f"SELECT t.*, v.origem AS _origem, v.hash_base AS _base, v.id_externo AS _ext FROM {entidade} t "
                f"LEFT JOIN vinculos v ON v.fonte = ? AND v.entidade = ? AND v.entidade_id = t.id "
                f"WHERE (t.apagado IS NULL OR v.id_externo IS NOT NULL){FORA_DO_DIARIO.get(entidade, '')}",
                (NOME, entidade)):
            if linha["_ext"] is None or E.hash_de(entidade, E.valores_de(entidade, linha)) != linha["_base"]:
                if linha["data"] not in out:
                    out[linha["data"]] = VAULT / linha["_origem"] if linha["_origem"] else arquivo_da_data(con, linha["data"])
    return out
