"""Notas de texto livre criadas no próprio cortex (F5): sem vault, o texto também mora no banco.

Ficam em `notas` com `fonte = 'cortex'` e caminho `@cortex/<nome>.md` (o prefixo não colide com
pastas do vault). Passam pela mesma camada de busca (trechos, FTS, vetores, eventos do diário).
Uma nota com tipo `diario` e data funciona como o diário daquele dia: as linhas
`- HH:MM — texto` em "## Acontecimentos" viram eventos, como no vault.
Toda gravação vai para `mudancas` (entidade `notas`, id = caminho). Nada aqui faz commit.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time

from . import entidades as E
from . import indexar

PREFIXO = "@cortex/"
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
MODELO_DIARIO = "## Resumo do dia\n- \n\n## Acontecimentos\n- \n\n## Ideias e pendências\n- \n"


class NotaInvalida(ValueError):
    pass


def _nome(titulo: str) -> str:
    """Nome de arquivo seguro, legível (é ele que os [[wikilinks]] citam)."""
    nome = re.sub(r'[\\/:*?"<>|#^\[\]]+', " ", titulo).strip(" .")
    return re.sub(r"\s+", " ", nome)[:120] or "sem título"


def ler(con, caminho: str):
    return con.execute("SELECT * FROM notas WHERE caminho = ? AND fonte = 'cortex'", (caminho,)).fetchone()


def _gravar(con, caminho: str, titulo: str, corpo: str, tipo: str | None, data: str | None, criado: float):
    fm = {k: v for k, v in {"tipo": tipo, "data": data, "titulo": titulo}.items() if v}
    links = sorted({m.strip() for m in WIKILINK.findall(corpo)})
    indexar.gravar_nota(con, dict(
        caminho=caminho, pasta=PREFIXO.rstrip("/"), tipo=tipo, titulo=titulo,
        data=data or dt.date.fromtimestamp(criado).isoformat(), status=None, fm=fm, corpo=corpo,
        links=json.dumps(links, ensure_ascii=False), hash=hashlib.sha256(corpo.encode()).hexdigest(),
        mtime=time.time(), criado=criado, fonte="cortex"))
    return {"caminho": caminho, "titulo": titulo, "tipo": tipo, "data": data, "corpo": corpo}


def _validar(titulo: str, tipo: str | None, data: str | None) -> tuple[str, str | None, str | None]:
    titulo = (titulo or "").strip()
    tipo = (tipo or "").strip() or None
    data = (data or "").strip() or None
    if data:
        try:
            data = dt.date.fromisoformat(data).isoformat()
        except ValueError:
            raise NotaInvalida(f"data inválida: {data!r} (use AAAA-MM-DD)") from None
    if tipo == "diario":
        if not data:
            raise NotaInvalida("nota de diário precisa de data")
        titulo = titulo or data
    if not titulo:
        raise NotaInvalida("a nota precisa de um título")
    return titulo, tipo, data


def criar(con, titulo: str, corpo: str = "", tipo: str | None = None, data: str | None = None,
          origem: str = "web") -> dict:
    titulo, tipo, data = _validar(titulo, tipo, data)
    if tipo == "diario":
        base = f"{PREFIXO}diario/{data}"
        if con.execute("SELECT 1 FROM notas WHERE caminho = ?", (base + ".md",)).fetchone():
            raise NotaInvalida(f"já existe diário de {data}: edite-o")
        corpo = corpo or MODELO_DIARIO
    else:
        base = PREFIXO + _nome(titulo)
    caminho, n = base + ".md", 2
    while con.execute("SELECT 1 FROM notas WHERE caminho = ?", (caminho,)).fetchone():
        caminho, n = f"{base} ({n}).md", n + 1
    nota = _gravar(con, caminho, titulo, corpo, tipo, data, time.time())
    E._registrar(con, E.agora(), origem, "notas", caminho, "inserir", None, nota)
    return nota


def editar(con, caminho: str, titulo: str, corpo: str, tipo: str | None = None, data: str | None = None,
           origem: str = "web") -> dict:
    """Troca título/corpo/tipo/data. O caminho não muda (os links continuam valendo)."""
    r = ler(con, caminho)
    if not r:
        raise NotaInvalida("nota não encontrada (só notas criadas no cortex podem ser editadas aqui)")
    titulo, tipo, data = _validar(titulo, tipo, data)
    antes = {"caminho": caminho, "titulo": r["titulo"], "tipo": r["tipo"],
             "data": json.loads(r["fm"] or "{}").get("data"), "corpo": r["corpo"]}
    nota = _gravar(con, caminho, titulo, corpo, tipo, data, r["criado"])
    if nota != antes:
        E._registrar(con, E.agora(), origem, "notas", caminho, "alterar", antes, nota)
    return nota


def apagar(con, caminho: str, origem: str = "web") -> None:
    r = ler(con, caminho)
    if not r:
        raise NotaInvalida("nota não encontrada")
    antes = {"caminho": caminho, "titulo": r["titulo"], "tipo": r["tipo"], "corpo": r["corpo"]}
    indexar.remover_nota(con, r["id"])
    E._registrar(con, E.agora(), origem, "notas", caminho, "apagar", antes, None)
