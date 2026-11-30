"""Conectores: cada origem de dados externa entra no banco por aqui.

Contrato de um módulo conector (ver vault.py e google.py):
  NOME: str
  disponivel() -> str | None            None = pode rodar; senão, o motivo (ex.: sem token)
  importar(con, forcar=False[, simular=False]) -> dict
                                        sincroniza com o banco; faz commit; devolve um relatório
                                        ({"erro": ...} em falha esperada). Quem aceita `simular`
                                        desfaz tudo e não grava fora do banco (ex.: o vault).

Conectores não escrevem na camada de busca (trechos, FTS, vetores): usam
indexar.gravar_nota / indexar.remover_nota.

Cada conector é ligado por `<nome>.ativo` no cortex.toml:
  true   roda sempre; se estiver indisponível, é erro (código de saída 1)
  false  nunca roda
  "auto" (padrão) roda se estiver disponível; senão é pulado sem erro
"""

from __future__ import annotations

import importlib
import inspect
import time

from ..config import conector_ativo

# Ordem de execução. Import preguiçoso: a biblioteca do Google só carrega se o conector rodar.
NOMES = ("vault", "google")


def modulo(nome: str):
    if nome not in NOMES:
        raise KeyError(f"conector desconhecido: {nome} (conhecidos: {', '.join(NOMES)})")
    return importlib.import_module(f"{__name__}.{nome}")


def estado(nome: str) -> tuple[bool, dict | None]:
    """(rodar?, relatório quando não roda)."""
    ativo = conector_ativo(nome)
    if ativo is False:
        return False, {"desligado": f"{nome}.ativo = false no cortex.toml"}
    motivo = modulo(nome).disponivel()
    if motivo:
        return False, ({"erro": motivo} if ativo is True else {"desligado": motivo})
    return True, None


def atualizar(con, so=None, pular=(), forcar: bool = False, vetores: bool = True, simular: bool = False) -> dict:
    """Roda a importação dos conectores ligados e, depois, os vetores pendentes.

    `so`: limita a esses conectores; `pular`: exclui estes. Um conector que falha não impede os outros.
    `simular`: só os conectores que sabem simular (desfazem tudo e mostram o que gravariam).
    """
    for nome in (*(so or ()), *pular):
        modulo(nome)  # nome desconhecido → KeyError, em vez de rodar nada em silêncio
    t0 = time.time()
    r = {}
    for nome in NOMES:
        if (so is not None and nome not in so) or nome in pular:
            continue
        rodar, relatorio = estado(nome)
        if not rodar:
            r[nome] = relatorio
            continue
        t = time.time()
        if simular and "simular" not in inspect.signature(modulo(nome).importar).parameters:
            r[nome] = {"pulado": "não sabe simular"}
            continue
        try:
            kw = {"simular": True} if simular else {}
            r[nome] = modulo(nome).importar(con, forcar=forcar, **kw)
        except Exception as e:
            con.rollback()
            r[nome] = {"erro": f"{type(e).__name__}: {e}"}
        r[nome]["segundos"] = round(time.time() - t, 1)
    if vetores and not simular:
        from ..indexar import gerar_vetores
        r["vetores"] = gerar_vetores(con)
    r["segundos"] = round(time.time() - t0, 1)
    return r


def houve_erro(relatorio: dict) -> bool:
    """Erro de algum conector (falha de vetores não conta: a busca por texto continua)."""
    return any(isinstance(v, dict) and "erro" in v for k, v in relatorio.items() if k in NOMES)
