"""Servidor MCP (stdio) do cortex: o segundo cérebro do Silvio para o Hermes e o Claude.

Somente leitura. Para gravar no diário, o agente continua usando o script do diário e o
`cortex.diario`; para tarefas/eventos, o auto-gct.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from . import consultas as c
from . import db
from .config import FUSO_NOME

INSTRUCOES = f"""Segundo cérebro do Silvio: vault Obsidian (diário, filmes, séries, livros, projetos, estudos)
+ Google Calendar e Google Tasks, indexados num SQLite local.
- Use `buscar` para perguntas abertas ("o que eu achei de…", "quando foi que…"); ele combina busca
  por texto e semântica. Depois use `ler_nota` para ler a nota inteira antes de afirmar detalhes.
- Use as ferramentas estruturadas para dados exatos: `diario`, `metricas`, `midia`, `projetos`,
  `agenda`, `tarefas`, `linha_do_tempo`.
- Datas: YYYY-MM-DD, 'hoje', 'ontem', 'amanha' ou YYYY-MM (mês inteiro). Fuso {FUSO_NOME}.
- Tudo aqui é leitura. Cite a nota (campo `nota`) de onde veio cada informação."""

mcp = MCPServer("cortex", instructions=INSTRUCOES)
_con = None


def con():
    global _con
    if _con is None:
        _con = db.conectar()
    c.atualizar_se_preciso(_con)
    return _con


@mcp.tool()
def buscar(consulta: str, tipo: str | None = None, pasta: str | None = None,
           de: str | None = None, ate: str | None = None, limite: int = 8) -> dict:
    """Busca híbrida (texto + semântica) em todo o vault. Devolve o melhor trecho de cada nota.

    tipo: diario | filme | serie | livro | projeto (opcional). pasta: ex. '01-Diario', 'datascience'.
    de/ate filtram pela data de referência da nota (dia do diário, fim/início da obra, início do projeto)."""
    return c.buscar(con(), consulta, tipo=tipo, pasta=pasta, de=de, ate=ate, limite=min(limite, 25))


@mcp.tool()
def ler_nota(nota: str) -> dict:
    """Lê uma nota inteira (frontmatter + conteúdo). Aceita o caminho devolvido por `buscar`,
    o nome do arquivo, o título em português ou o título original (ex.: 'East of Eden')."""
    return c.ler_nota(con(), nota)


@mcp.tool()
def diario(de: str | None = None, ate: str | None = None) -> dict:
    """Dias do diário com resumo, acontecimentos (HH:MM — texto), evolução, pendências e métricas.
    Sem argumentos: hoje. Com só `de`: daquele dia até hoje (ou o mês inteiro se de='YYYY-MM')."""
    return c.diario(con(), de, ate)


@mcp.tool()
def metricas(metrica: str, de: str | None = None, ate: str | None = None, agrupar: str = "semana") -> dict:
    """Agrega métricas do diário. metrica: exercicio | gastos | sono | humor | leitura | filmes | series.
    agrupar: dia | semana | mes | total. Padrão: últimos 30 dias. Inclui os registros individuais."""
    return c.metricas(con(), metrica, de, ate, agrupar)


@mcp.tool()
def metricas_nao_registradas(de: str | None = None, ate: str | None = None) -> dict:
    """Acontecimentos do diário que parecem métrica (acordei, nadei, R$…) mas não estão no
    frontmatter. Útil para completar registros com o `cortex.diario`. Padrão: últimos 14 dias."""
    return c.metricas_nao_registradas(con(), de, ate)


@mcp.tool()
def midia(tipo: str | None = None, status: str | None = None) -> dict:
    """Filmes, séries e livros. tipo: filme | serie | livro. status: quero | em_andamento | concluido | abandonado."""
    return c.midia(con(), tipo, status)


@mcp.tool()
def projetos(status: str | None = None) -> dict:
    """Projetos de 04-Projetos com status, prioridade, repositório, itens em aberto e último registro.
    status: ideia | ativo | pausado | concluido | descartado."""
    return c.projetos(con(), status)


@mcp.tool()
def agenda(de: str | None = None, ate: str | None = None) -> dict:
    """Eventos do Google Calendar (cópia local, ~30 dias para trás e 60 para frente).
    Padrão: de hoje até 7 dias à frente."""
    return c.agenda(con(), de, ate)


@mcp.tool()
def tarefas(pendentes: bool = True, ate: str | None = None) -> dict:
    """Tarefas do Google Tasks. pendentes=True lista as abertas por vencimento (ate limita o vencimento);
    pendentes=False lista as 50 concluídas mais recentes."""
    return c.tarefas(con(), pendentes, ate)


@mcp.tool()
def linha_do_tempo(de: str | None = None, ate: str | None = None) -> dict:
    """Tudo o que aconteceu num período, em ordem: acontecimentos do diário, obras começadas/terminadas,
    eventos da agenda e tarefas concluídas. Padrão: últimos 7 dias."""
    return c.linha_do_tempo(con(), de, ate)


@mcp.tool()
def perguntar(pergunta: str, tipo: str | None = None, de: str | None = None, ate: str | None = None) -> dict:
    """Responde uma pergunta aberta sobre o vault em texto pronto, com fontes numeradas: a busca híbrida
    escolhe os trechos e o GLM (DGX01) escreve a resposta. Útil para clientes sem modelo próprio forte;
    se você já é capaz de ler notas, prefira `buscar` + `ler_nota`, que é mais transparente.
    tipo/de/ate como em `buscar`. Resposta cita [n] = item n de `fontes`."""
    from .perguntar import perguntar as rag
    return rag(con(), pergunta, tipo=tipo, de=de, ate=ate)


@mcp.tool()
def reindexar(google: bool = True) -> dict:
    """Força a atualização do índice (vault + vetores) e, se google=True, da cópia do Google."""
    from .google_sync import sincronizar
    from .indexar import indexar
    r = {"vault": indexar(con())}
    if google:
        r["google"] = sincronizar(con())
    return r


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
