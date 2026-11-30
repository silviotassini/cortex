# 01 · Visão geral

## Objetivo

Um "segundo cérebro" que junta num lugar só:

- o **diário** do Obsidian (o que aconteceu em cada dia, com métricas: sono, exercício, gastos…);
- **filmes, séries e livros** (06-Entretenimento);
- **projetos** (04-Projetos);
- **Google Agenda** e **Google Tarefas**.

E que possa ser **pesquisado por um agente** (o Hermes, por Telegram) e **visualizado numa
interface limpa e leve** (web app).

## Decisões tomadas (e por quê)

| Decisão | Motivo |
|---|---|
| O vault Obsidian continua sendo a fonte da verdade | Tudo já estava lá; o cortex só lê e indexa. Se o índice sumir, é só reindexar. |
| **Dados não saem para APIs externas** | Pedido explícito: no máximo vão ao computador do serviço (dgx01). Os embeddings rodam no **Nemotron da DGX02** (desde 2026-11-28; antes, Ollama local). |
| Métricas no **frontmatter** do diário (opção B) + **regex** como rede de segurança (opção C) | Dado estruturado permite somar e comparar com precisão; o regex aponta o que o diário menciona mas não foi gravado. |
| Métricas acompanhadas: sono, exercício, gastos, leitura, humor, filmes, séries | Escolha do Silvio. |
| **Kanban eliminado** | Projetos viraram notas em `04-Projetos`; tarefas ficam no Google Tarefas. |
| Status: Sistema bingo = ideia, Black Doves = concluído, 007 = em andamento | Confirmado pelo Silvio. |
| Gastos: bar/restaurante/festa = `lazer`; Pix para pessoa = `transferencia` | Confirmado pelo Silvio. Transferências ficam fora do total de gastos. |
| Google com o token do **auto-gct** | Já existia, com escopos de agenda e tarefas. A cópia é só leitura; a única escrita é concluir/reabrir tarefa pela web. |
| Web app só em `127.0.0.1`; celular via **Tailscale** | Nada fica exposto na internet. |

## Arquitetura

```
             ┌──────────────── fonte da verdade ────────────────┐
             │  Vault Obsidian  ~/Documentos/obsidian  (git)     │
             │  01-Diario · 04-Projetos · 06-Entretenimento ...  │
             └───────▲───────────────────────────┬──────────────┘
   grava texto       │                            │ lê (incremental, por hash)
   e métricas        │                            ▼
┌────────────────┐   │              ┌───────────────────────────┐     ┌──────────────┐
│ Hermes         │───┘              │ cortex atualizar          │◄────│ Google       │
│ (Telegram)     │                  │  conectores + indexar.py  │     │ Agenda/Tarefas│
│  obsidian_     │                  └─────────────┬─────────────┘     └──────────────┘
│  diary_creator │                                ▼
│  cortex.diario │          ┌───────────────────────────────────────────┐
│                │◄── MCP ──│ SQLite  ~/.local/share/cortex/cerebro.db  │
└────────────────┘  (stdio) │  notas · trechos · FTS5 · sqlite-vec      │
                            │  eventos do diário · g_eventos · g_tarefas │
                            └─────────────────────┬─────────────────────┘
                                                  ▼
                            ┌───────────────────────────────────────────┐
                            │ Web app (FastAPI + HTMX)  127.0.0.1:8765   │
                            │ Hoje · Linha · Estante · Métricas ·        │
                            │ Pendências · Busca · Nota                  │
                            └───────────────────────────────────────────┘
                                   ▲ celular: https://pop-os.tail81cce4.ts.net (Tailscale)
```

- **Embeddings:** Nemotron-3.5-Embed-1B na DGX02 (`https://10.39.107.246/v1`, 2048 dimensões), via `~/.config/cortex/env`. Antes (até 2026-11-28): Ollama local `embeddinggemma` (768), ainda o padrão sem o arquivo.
  Prefixos usados: consulta `task: search result | query: …`, documento `title: none | text: …`.
- **Busca híbrida:** FTS5 (palavras, sem acento) + vetores (significado), fundidas por
  *Reciprocal Rank Fusion* (k = 60); devolve o melhor trecho por nota.
- **Trechos:** cada nota é dividida por títulos (máx. ~1200 caracteres); no diário, **cada linha
  de Acontecimentos vira um trecho** (seção `Acontecimentos · HH:MM`), para a busca achar o
  momento exato. Cada nota de mídia/projeto ganha um trecho "Ficha" feito do frontmatter.

## Tecnologias

Python 3.12 com `uv` · ruamel.yaml (preserva o frontmatter ao regravar) · SQLite + FTS5 + sqlite-vec ·
Ollama · Google API (OAuth do auto-gct) · MCP Python SDK 2.x (`MCPServer`) · FastAPI + Jinja2 +
HTMX 2.0.4 + markdown · systemd `--user` · Tailscale.
