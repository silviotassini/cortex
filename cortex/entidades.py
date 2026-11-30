"""Modelo canônico: gravação das entidades (dias, exercícios, gastos, mídias, consumos, projetos).

Toda escrita passa por `inserir`, `alterar` ou `apagar`, que registram a mudança em `mudancas`
(quem gravou, antes e depois). Os valores são normalizados pelos tipos das colunas, para que o
hash de um registro seja o mesmo venha ele do banco ou de um arquivo (base da sincronização em
3 vias: `vinculos.hash_base` guarda o hash do último ponto em que os dois lados concordavam).

`sincronizar` aplica no banco o estado de uma unidade de origem em que a fonte ainda é a dona
(hoje: mídias e projetos do vault). O diário, em que o banco é o dono, tem sincronização própria
em `conectores/vault_diario.py`. Nada aqui faz commit.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import threading
import time

ENTIDADES = ("dias", "exercicios", "gastos", "midias", "consumos", "projetos")
COLUNAS = {
    "dias": ("data", "dormiu", "acordou", "sono_qualidade", "humor"),
    "exercicios": ("data", "hora", "tipo", "distancia_km", "duracao_min", "obs"),
    "gastos": ("data", "hora", "valor", "descricao", "categoria"),
    "midias": ("tipo", "titulo", "titulo_original", "ano", "status", "inicio", "fim", "nota", "nota_critica",
               "plataforma", "extra"),
    "consumos": ("data", "tipo", "titulo", "midia_id", "progresso", "episodios", "ate"),
    "projetos": ("titulo", "status", "prioridade", "inicio", "prazo", "repo", "extra"),
}
# Campos que vêm das fontes (midia_id é derivado: resolver_consumos)
CAMPOS = {e: tuple(c for c in cols if c != "midia_id") for e, cols in COLUNAS.items()}
REAIS = {"distancia_km", "duracao_min", "valor", "nota"}
INTEIROS = {"sono_qualidade", "humor", "ano", "episodios"}

_trava = threading.Lock()
_ultimo = [0, 0]  # (ms, contador) para ids monotônicos dentro do mesmo milissegundo


def uuid7() -> str:
    """UUIDv7 (RFC 9562): ordenável pelo tempo de criação. O Python 3.12 ainda não traz."""
    with _trava:
        ms = time.time_ns() // 1_000_000
        if ms <= _ultimo[0]:
            ms, cont = _ultimo[0], _ultimo[1] + 1
        else:
            cont = int.from_bytes(os.urandom(2), "big") & 0x3FF
        _ultimo[:] = [ms, cont]
    rand = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    valor = (ms << 80) | (0x7 << 76) | ((cont & 0xFFF) << 64) | (0b10 << 62) | rand
    h = f"{valor:032x}"
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def agora() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")


def instante(iso: str | None) -> float:
    """Timestamp de um `agora()` (0 se vazio)."""
    return dt.datetime.fromisoformat(iso).timestamp() if iso else 0.0


def normal(entidade: str, valores: dict) -> dict:
    """Só os campos da entidade, com o tipo da coluna (REAL → float, INTEGER → int, resto → str)."""
    out = {}
    for k in CAMPOS[entidade]:
        v = valores.get(k)
        if v is None or v == "":
            v = None
        elif k in REAIS:
            v = float(v)
        elif k in INTEIROS:
            v = int(v)
        else:
            v = str(v)
        out[k] = v
    return out


def hash_de(entidade: str, valores: dict | None) -> str | None:
    if valores is None:
        return None
    v = normal(entidade, valores)
    return hashlib.sha256(json.dumps(v, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def ler(con, entidade: str, ent_id: str):
    """Linha completa (com `apagado`) ou None."""
    return con.execute(f"SELECT * FROM {entidade} WHERE id = ?", (ent_id,)).fetchone()


def valores_de(entidade: str, linha) -> dict | None:
    """Valores normalizados de uma linha viva; None se não existe ou está apagada."""
    if linha is None or linha["apagado"]:
        return None
    return normal(entidade, dict(linha))


def _registrar(con, quando, origem, entidade, ent_id, operacao, antes, depois) -> None:
    con.execute("INSERT INTO mudancas (quando, origem, entidade, entidade_id, operacao, antes, depois) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (quando, origem, entidade, ent_id, operacao,
                 None if antes is None else json.dumps(antes, ensure_ascii=False),
                 None if depois is None else json.dumps(depois, ensure_ascii=False)))


def inserir(con, entidade: str, valores: dict, origem: str) -> str:
    v = normal(entidade, valores)
    novo, quando = uuid7(), agora()
    con.execute(f"INSERT INTO {entidade} (id, {', '.join(v)}, criado, atualizado) "
                f"VALUES (?, {', '.join('?' * len(v))}, ?, ?)", (novo, *v.values(), quando, quando))
    _registrar(con, quando, origem, entidade, novo, "inserir", None, v)
    return novo


def alterar(con, entidade: str, ent_id: str, mudancas: dict, origem: str) -> bool:
    """Aplica `mudancas` (parciais) sobre o registro; recupera um registro apagado.
    Devolve False se nada mudou."""
    linha = ler(con, entidade, ent_id)
    if linha is None:
        raise KeyError(f"{entidade} {ent_id} não existe")
    antes = valores_de(entidade, linha)
    novo = normal(entidade, {**normal(entidade, dict(linha)), **mudancas})
    if novo == antes:
        return False
    quando = agora()
    con.execute(f"UPDATE {entidade} SET {', '.join(f'{k} = ?' for k in novo)}, atualizado = ?, apagado = NULL "
                f"WHERE id = ?", (*novo.values(), quando, ent_id))
    _registrar(con, quando, origem, entidade, ent_id, "alterar", antes, novo)
    return True


def apagar(con, entidade: str, ent_id: str, origem: str) -> bool:
    """Lápide. Devolve False se já estava apagado."""
    linha = ler(con, entidade, ent_id)
    if linha is None or linha["apagado"]:
        return False
    quando = agora()
    con.execute(f"UPDATE {entidade} SET apagado = ?, atualizado = ? WHERE id = ?", (quando, quando, ent_id))
    _registrar(con, quando, origem, entidade, ent_id, "apagar", valores_de(entidade, linha), None)
    return True


def vincular(con, fonte, id_externo, origem, entidade, ent_id, h) -> None:
    con.execute("INSERT INTO vinculos (fonte, id_externo, origem, entidade, entidade_id, hash_base, sincronizado) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (fonte, id_externo) DO UPDATE SET "
                "origem = excluded.origem, entidade = excluded.entidade, entidade_id = excluded.entidade_id, "
                "hash_base = excluded.hash_base, sincronizado = excluded.sincronizado",
                (fonte, id_externo, origem, entidade, ent_id, h, agora()))


def desvincular(con, fonte, id_externo) -> None:
    con.execute("DELETE FROM vinculos WHERE fonte = ? AND id_externo = ?", (fonte, id_externo))


def registrar_conflito(con, entidade, ent_id, fonte, id_externo, data, valor_banco, valor_externo,
                       vencedor) -> None:
    con.execute("INSERT INTO conflitos (entidade, entidade_id, fonte, id_externo, data, valor_banco, "
                "valor_externo, vencedor, detectado) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (entidade, ent_id, fonte, id_externo, data,
                 None if valor_banco is None else json.dumps(valor_banco, ensure_ascii=False),
                 None if valor_externo is None else json.dumps(valor_externo, ensure_ascii=False),
                 vencedor, agora()))


def sincronizar(con, fonte: str, origem: str, itens: dict[str, tuple[str, dict]]) -> dict:
    """Aplica no banco o estado atual de uma unidade de origem cuja fonte é a dona dos dados.

    itens: {id_externo: (entidade, valores)} com TUDO o que a origem contém agora; o que tinha
    vínculo com esta origem e não veio é apagado. `itens = {}` apaga tudo da origem.
    Devolve contagens {"novos", "alterados", "apagados"}.
    """
    existentes = {r[0]: (r[1], r[2], r[3]) for r in con.execute(
        "SELECT id_externo, entidade, entidade_id, hash_base FROM vinculos WHERE fonte = ? AND origem = ?",
        (fonte, origem))}
    n = {"novos": 0, "alterados": 0, "apagados": 0}
    for id_ext, (entidade, valores) in itens.items():
        h = hash_de(entidade, valores)
        antigo = existentes.get(id_ext)
        if antigo and antigo[0] == entidade:
            if antigo[2] != h:
                n["alterados"] += alterar(con, entidade, antigo[1], valores, fonte)
                vincular(con, fonte, id_ext, origem, entidade, antigo[1], h)
            continue
        if antigo:  # mesmo id externo, outra entidade (ex.: nota mudou de tipo): recria
            apagar(con, antigo[0], antigo[1], fonte)
        vincular(con, fonte, id_ext, origem, entidade, inserir(con, entidade, valores, fonte), h)
        n["novos"] += 1
    for id_ext, (entidade, ent_id, _) in existentes.items():
        if id_ext not in itens:
            n["apagados"] += apagar(con, entidade, ent_id, fonte)
            desvincular(con, fonte, id_ext)
    return n


def resolver_consumos(con) -> int:
    """Liga cada consumo à obra (midias) pelo nome: arquivo da nota, título ou título original.
    Roda depois de gravar, porque o diário pode citar uma obra importada depois dele."""
    from .vault import normalizar

    chaves: dict[tuple[str, str], str] = {}
    obras = con.execute(
        "SELECT m.id, m.tipo, m.titulo, m.titulo_original, v.origem FROM midias m "
        "LEFT JOIN vinculos v ON v.entidade = 'midias' AND v.entidade_id = m.id "
        "WHERE m.apagado IS NULL ORDER BY m.rowid").fetchall()
    arquivo = [(o[0], o[1], o[4].rsplit("/", 1)[-1][:-3] if o[4] else None) for o in obras]
    titulos = [(o[0], o[1], t) for o in obras for t in (o[2], o[3])]
    for ent_id, tipo, nome in arquivo + titulos:  # o nome do arquivo tem precedência
        if nome:
            chaves.setdefault((tipo, normalizar(nome)), ent_id)
    mudou = 0
    for c_id, tipo, titulo, atual in con.execute(
            "SELECT id, tipo, titulo, midia_id FROM consumos WHERE apagado IS NULL").fetchall():
        alvo = chaves.get((tipo, normalizar(titulo)))
        if alvo != atual:
            con.execute("UPDATE consumos SET midia_id = ? WHERE id = ?", (alvo, c_id))
            mudou += 1
    return mudou
