"""Leitura e escrita de notas do vault Obsidian preservando o frontmatter."""

from __future__ import annotations

import io
import unicodedata
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from .config import PASTA_DIARIO, PASTA_ENTRETENIMENTO, PASTA_PROJETOS, VAULT

DIARIO = VAULT / PASTA_DIARIO
ENTRETENIMENTO = VAULT / PASTA_ENTRETENIMENTO
PROJETOS = VAULT / PASTA_PROJETOS
PASTAS_MIDIA = {"filme": "filmes", "serie": "series", "livro": "livros"}


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096
    y.indent(mapping=2, sequence=4, offset=2)
    y.representer.ignore_aliases = lambda *a: True  # sem &id001 para datas repetidas
    y.representer.add_representer(  # campo vazio fica "campo:" e não "campo: null"
        type(None), lambda r, d: r.represent_scalar("tag:yaml.org,2002:null", ""))
    return y


def ler(path: Path) -> tuple[CommentedMap, str]:
    """Retorna (frontmatter, corpo). Nota sem frontmatter devolve mapa vazio."""
    return ler_texto(path.read_text(encoding="utf-8"))


def ler_texto(texto: str) -> tuple[CommentedMap, str]:
    if texto.startswith("---\n"):
        fim = texto.find("\n---", 4)
        if fim != -1:
            bruto = texto[4:fim + 1]
            resto = texto[fim + 4:]
            if resto.startswith("\n"):
                resto = resto[1:]
            fm = _yaml().load(bruto) or CommentedMap()
            return fm, resto
    return CommentedMap(), texto


def dump_fm(fm: CommentedMap) -> str:
    buf = io.StringIO()
    _yaml().dump(fm, buf)
    return buf.getvalue()


def texto(fm: CommentedMap, corpo: str) -> str:
    if corpo and not corpo.startswith("\n"):
        corpo = "\n" + corpo  # uma linha em branco entre o frontmatter e o corpo
    return f"---\n{dump_fm(fm)}---\n{corpo}"


def gravar(path: Path, fm: CommentedMap, corpo: str) -> None:
    # Grava no mesmo arquivo (não via tmp + rename) para preservar a data de
    # criação (birth time) do arquivo, que o indexador usa como data da nota.
    path.write_text(texto(fm, corpo), encoding="utf-8")


def normalizar(s: str) -> str:
    """Minúsculas, sem acento e sem pontuação, para comparar títulos."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return "".join(c for c in s.lower() if c.isalnum())


def resolver_midia(nome: str, tipo: str | None = None) -> Path | None:
    """Acha a nota de filme/série/livro por nome do arquivo, titulo ou titulo_original."""
    alvo = normalizar(nome.strip().strip("[]"))
    pastas = [PASTAS_MIDIA[tipo]] if tipo else PASTAS_MIDIA.values()
    for pasta in pastas:
        for p in sorted((ENTRETENIMENTO / pasta).glob("*.md")):
            if normalizar(p.stem) == alvo:
                return p
            try:
                fm, _ = ler(p)
            except Exception:
                continue  # frontmatter inválido: o validador aponta
            for campo in ("titulo", "titulo_original"):
                if fm.get(campo) and normalizar(fm[campo]) == alvo:
                    return p
    return None
