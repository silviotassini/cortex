"""Modelo canônico: gravação das entidades (dias, exercícios, gastos, mídias, consumos, projetos).

Os conectores descrevem o que existe numa unidade de origem (ex.: um arquivo do vault) e
`sincronizar` aplica a diferença no banco, usando a tabela `vinculos` para lembrar qual
registro externo corresponde a qual entidade:
  - item novo        → INSERT com id UUIDv7 + vínculo
  - item que mudou   → UPDATE (mesmo id, `atualizado` novo)
  - item que sumiu   → lápide (`apagado`) e o vínculo é removido
Nada aqui faz commit.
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
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _hash(valores: dict) -> str:
    return hashlib.sha256(json.dumps(valores, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def sincronizar(con, fonte: str, origem: str, itens: dict[str, tuple[str, dict]]) -> dict:
    """Aplica no banco o estado atual de uma unidade de origem.

    itens: {id_externo: (entidade, valores)} com TUDO o que a origem contém agora; o que tinha
    vínculo com esta origem e não veio é apagado. `itens = {}` apaga tudo da origem.
    Devolve contagens {"novos", "alterados", "apagados"}.
    """
    existentes = {r[0]: (r[1], r[2], r[3]) for r in con.execute(
        "SELECT id_externo, entidade, entidade_id, hash_base FROM vinculos WHERE fonte = ? AND origem = ?",
        (fonte, origem))}
    quando = agora()
    n = {"novos": 0, "alterados": 0, "apagados": 0}
    for id_ext, (entidade, valores) in itens.items():
        cols = COLUNAS[entidade]
        valores = {k: valores.get(k) for k in cols}
        h = _hash(valores)
        antigo = existentes.get(id_ext)
        if antigo and antigo[0] == entidade:
            if antigo[2] != h:
                con.execute(f"UPDATE {entidade} SET {', '.join(f'{k} = ?' for k in cols)}, atualizado = ?, "
                            f"apagado = NULL WHERE id = ?", (*valores.values(), quando, antigo[1]))
                con.execute("UPDATE vinculos SET hash_base = ?, sincronizado = ? WHERE fonte = ? AND id_externo = ?",
                            (h, quando, fonte, id_ext))
                n["alterados"] += 1
            continue
        if antigo:  # mesmo id externo, outra entidade (ex.: nota mudou de tipo): recria
            _apagar(con, fonte, id_ext, antigo[0], antigo[1], quando)
        novo = uuid7()
        con.execute(f"INSERT INTO {entidade} (id, {', '.join(cols)}, criado, atualizado) "
                    f"VALUES (?, {', '.join('?' * len(cols))}, ?, ?)", (novo, *valores.values(), quando, quando))
        con.execute("INSERT INTO vinculos (fonte, id_externo, origem, entidade, entidade_id, hash_base, sincronizado) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", (fonte, id_ext, origem, entidade, novo, h, quando))
        n["novos"] += 1
    for id_ext, (entidade, ent_id, _) in existentes.items():
        if id_ext not in itens:
            _apagar(con, fonte, id_ext, entidade, ent_id, quando)
            n["apagados"] += 1
    return n


def _apagar(con, fonte, id_ext, entidade, ent_id, quando) -> None:
    con.execute(f"UPDATE {entidade} SET apagado = ?, atualizado = ? WHERE id = ?", (quando, quando, ent_id))
    con.execute("DELETE FROM vinculos WHERE fonte = ? AND id_externo = ?", (fonte, id_ext))


def resolver_consumos(con) -> int:
    """Liga cada consumo à obra (midias) pelo nome: arquivo da nota, título ou título original.
    Roda depois de importar, porque o diário pode citar uma obra importada depois dele."""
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
