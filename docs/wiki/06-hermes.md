# 06 · Hermes

O Hermes (agente no Telegram, modelo local no dgx01) usa o cortex de duas formas: **consulta**
pelo MCP e **gravação** pelo script do diário + `cortex.diario`.

## MCP

Bloco adicionado em `~/.hermes/config.yaml`:

```yaml
mcp_servers:
  cortex:
    command: /home/silvio/.local/bin/uv
    args: [run, --project, /home/silvio/Documentos/workspace/git/cortex, cortex, mcp]
```

Teste: `hermes mcp test cortex`. Depois de mudar o config, reinicie o gateway do Hermes.

### Ferramentas

| Ferramenta | Para quê | Exemplo de pergunta |
|---|---|---|
| `buscar(consulta, tipo?, pasta?, limite?)` | busca híbrida (texto + significado) | "quando levei minha mãe ao médico?" |
| `ler_nota(nota)` | nota inteira por caminho, nome, título ou título original | "mostra a nota do Herege" |
| `diario(de?, ate?)` | resumo, acontecimentos e métricas de um período | "o que fiz semana passada?" |
| `metricas(metrica, de?, ate?, agrupar?)` | exercicio, gastos, sono, humor, leitura, filmes, series; por dia/semana/mês | "quanto nadei em novembro?" |
| `metricas_nao_registradas(de?, ate?)` | o que o texto menciona mas o frontmatter não tem | "faltou registrar algo?" |
| `midia(tipo?, status?)` | filmes/séries/livros | "o que estou lendo?" |
| `projetos(status?)` | projetos com histórico e em aberto | "como está o UFDR Viewer?" |
| `agenda(de?, ate?)` | eventos do Google (cópia local) | "o que tenho amanhã?" |
| `tarefas(pendentes?, ate?)` | Google Tarefas | "tarefas atrasadas?" |
| `linha_do_tempo(de?, ate?)` | diário + obras + agenda + tarefas concluídas | "o que aconteceu dia 12?" |
| `perguntar(pergunta, tipo?, de?, ate?)` | resposta pronta do GLM (RAG) com fontes numeradas | redundante para o Hermes, que já roda no GLM: ele prefere `buscar` + `ler_nota` |
| `reindexar(google?)` | força atualização do índice | — |

Datas aceitam `YYYY-MM-DD`, `hoje`, `ontem`, `amanha` e `YYYY-MM` (mês inteiro).

## Gravação no diário: texto + métricas

Cada acontecimento com métrica tem **duas gravações**:

1. **Texto** — `~/scripts/obsidian_diary_creator.py` acrescenta `- HH:MM — texto` em Acontecimentos.
2. **Métrica** — `cortex.diario` grava no banco e no frontmatter da nota do dia (ver [05-comandos](05-comandos.md)).
   A interface não mudou na F3: mesmos comandos, mesmos status, `remover` pelo índice do `mostrar`.

Desde 25/11 o script **detecta** métricas (acordei, R$, nadei/corri, li, episódio, filme) e devolve
no JSON:

```json
"metricas_pendentes": {
  "instrucao": "OBRIGATÓRIO: ... grave também no frontmatter ...",
  "comandos": ["/home/silvio/.local/bin/uv run --project .../cortex python -m cortex.diario --data 2026-11-25 gasto 11.80 \"<descrição curta>\" --categoria <...> --hora 08:40"]
}
```

O Hermes completa os `<...>` e roda. Detecção ignora "ela pagou" e frases sem valor.

### Onde estão as instruções

| Arquivo | Conteúdo |
|---|---|
| `~/.hermes/SOUL.md` | Regra fixa: todo acontecimento com métrica tem duas gravações. |
| `~/.hermes/skills/note-taking/obsidian-daily-log/SKILL.md` (0.5.0) | Procedimento do diário; passo 7 obrigatório de métricas; tabela de comandos; categorias. |
| `~/.hermes/skills/note-taking/obsidian/SKILL.md` (1.2.0) | Usar o MCP cortex para pesquisar; schema de entretenimento; projetos. |

### Por que o Hermes esqueceu as métricas em 25/11

A conversa do Telegram era uma sessão única aberta em 19/11 (400+ mensagens), anterior à skill
nova; o Hermes não relê a skill a cada mensagem e repetiu o padrão antigo (só texto). Correções:
aviso no próprio script, passo obrigatório na skill, regra no SOUL.md. **Mande `/new` no Telegram
de vez em quando** (e sempre depois de mudar skill/SOUL) para carregar as instruções atuais.

Para conferir o que faltou: tela **Pendências** da web app ou a ferramenta
`metricas_nao_registradas`.
