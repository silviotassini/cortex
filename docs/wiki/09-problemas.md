# 09 · Problemas e soluções

## Resolução rápida

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Hermes grava só o texto, sem métrica | sessão antiga do Telegram | `/new` no Telegram; conferir em Pendências; lançar com `cortex.diario` |
| Ícones/estilo deformados na web | CSS antigo em cache | Ctrl+Shift+R (já há versão nos estáticos desde 284e600) |
| `pop-os.….ts.net` não abre | `tailscale serve` não configurado | `sudo tailscale set --operator=$USER` e `deploy/celular.sh`; celular com Tailscale ligado |
| Busca sem resultados "por significado" | DGX02 inacessível (Tailscale/STPCIFS241 fora, chave, CA) | `tailscale status`; `ip route show table 52 \| grep 10.39`; ler o `aviso` da busca; depois `cortex atualizar` |
| Agenda/tarefas desatualizadas | token Google inválido | ver saída de `cortex atualizar`; reautorizar pelo auto-gct |
| Nota nova não aparece | índice com até 60 s / 10 min | recarregar; ou `cortex atualizar` |
| Validador acusa erro | frontmatter editado à mão | `uv run python -m cortex.schema` mostra arquivo e campo |
| Aba Pendências com número alto | métricas sem registro nos últimos 7 dias | abrir Pendências e lançar |

## O que deu errado no caminho (e a lição)

- **YAML inválido em notas antigas** (dois-pontos sem aspas, chave duplicada, linha em branco antes
  do `---`): a migração usou um leitor tolerante. Lição: títulos sempre entre aspas nos templates.
- **ruamel.yaml** escrevia âncoras `&id001`, `null` em campos vazios e horas sem aspas: configurado
  para não usar âncoras, deixar vazio e citar `HH:MM`.
- **Datas de criação dos arquivos perdidas:** a primeira versão gravava em arquivo temporário e
  renomeava, o que zera a data de criação. Corrigido (grava no próprio arquivo, commit 3e38ef4),
  mas as datas originais de algumas notas não puderam ser recuperadas.
- **Série com `inicio` errado:** agora `inicio` só é preenchido na passagem `quero → em_andamento`.
- **MCP 2.x renomeou `FastMCP` para `MCPServer`.**
- **Evento de dia inteiro aparecia no dia seguinte:** o Google grava o fim como exclusivo.
- **Busca devolvia o bloco inteiro de Acontecimentos:** passou a indexar uma linha por trecho.
- **Barra de abas no topo no celular:** `backdrop-filter` no cabeçalho prende elementos `fixed`;
  removido no celular.
- **Hermes sem métricas em 25/11:** ver [06-hermes](06-hermes.md).
