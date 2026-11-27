# 02 · Plano e histórico

## As fases

| Fase | Entrega | Status |
|---|---|---|
| 0 | Backup do vault com git | ✅ 24/11 |
| 1 | Schema único (entretenimento, diário, projetos), validador, métricas no diário, fim do kanban | ✅ 24/11 |
| 2 | Indexador (FTS5 + vetores), cópia do Google, servidor MCP no Hermes | ✅ 24/11 |
| 3 | Web app: Hoje, Linha do tempo, Estante, Busca, leitura de notas | ✅ 24/11 |
| v2 | Métricas com gráficos, Pendências, ações, uso no celular | ✅ 25/11 |
| 4 | Rotinas do agente: resumo semanal, capas/sinopses (TMDB/OpenLibrary) | ⏳ pendente |

## O que cada fase fez

### Fase 0 — backup
- `git init` no vault, com `.gitignore` que **exclui** `.obsidian/workspace*.json`, cache,
  `.trash/`, pastas do Syncthing (`.stfolder`, `.stversions`, `*.sync-conflict-*`) e
  **`.obsidian/plugins/google-calendar/data.json`** (contém token/segredo do Google — nunca versionar).

### Fase 1 — padronização
- **Entretenimento:** todas as notas de filmes/séries/livros migradas para o mesmo frontmatter
  (ver [04-schema](04-schema.md)). Título em português vem do nome do arquivo (" - " vira ": ").
  Corrigidos: YAML inválido em *Extermínio*, `ano` duplicado em *A Leste do Éden*, linha em branco
  antes do frontmatter em *Crônica…*.
- Criadas notas que faltavam: A Garota Secreta, O Fim da Rua, Monstro Gentil, 007 - Sem Tempo para
  Morrer, Black Doves, Crystal Lake, Profundezas.
- **Diário:** backfill de 87 métricas a partir do texto dos dias antigos (humor e qualidade do sono
  não foram inferidos — não dava para saber).
- **Projetos:** o kanban (`02-Tarefas`) virou notas em `04-Projetos` (Cortex, Sistema para gerar
  laudos, Sistema de qualidade, Estudar qualidade, Sistema bingo, UFDR Viewer, Hub de práticas
  sustentáveis, Vídeos com IA, Modelos gratuitos nas DRX). Plugin kanban removido; dashboards do
  `00-Inbox` atualizados para os novos status.
- **Templates** (`99-Templates`): filme, série, livro e projeto reescritos no schema novo.
- *De quanta terra precisa um homem* terminado em 13/10/2026; notas *Obsessão* e *Pecadores* apagadas.

### Fase 2 — índice, Google e MCP
- `cortex atualizar`: indexa só o que mudou (hash sha256), gera vetores em lotes de 32, copia
  Google (30 dias para trás, 60 para frente).
- Servidor MCP `cortex` com 11 ferramentas, registrado no `~/.hermes/config.yaml`.
- Skills do Hermes atualizadas para usar o MCP e gravar métricas.

### Fase 3 — web app
- FastAPI + HTMX, tema claro/escuro automático, responsivo.
- Ajuste de busca: um trecho por acontecimento do diário ("levei minha mãe ao médico" passou a
  achar a linha exata de 27/10 em 1º lugar).
- Correção: evento de dia inteiro do Google aparecia também no dia seguinte (o Google grava o fim
  como exclusivo).

### v2 — 25/11
- Telas **Métricas** e **Pendências**; **ações** (concluir tarefa no Google, +1 episódio,
  progresso de livro, "terminei"); barra de abas embaixo no celular; instalável como app;
  versão nos arquivos estáticos (sem CSS velho em cache).
- **Hermes:** o script do diário passou a avisar `metricas_pendentes`; skill 0.5.0; regra no
  SOUL.md (ver [06-hermes](06-hermes.md)).

## Commits

**Repositório cortex** (`~/Documentos/workspace/git/cortex`):

| Commit | Data | Descrição |
|---|---|---|
| 216bf30 | 24/11 | Fase 1: schema, validador, métricas do diário e migrações do vault |
| 3e38ef4 | 24/11 | gravar: escreve no lugar para preservar a data de criação do arquivo |
| daf6ddd | 24/11 | Fase 2: indexador, sync Google, consultas e servidor MCP |
| 889887b | 24/11 | Fase 3: web app; um trecho por acontecimento do diário |
| 8d934b8 | 25/11 | v2 da web: Métricas, Pendências, ações e uso no celular |
| 284e600 | 25/11 | versão nos estáticos e ícones das abas com tamanho próprio |

**Vault** (`~/Documentos/obsidian`):

| Commit | Descrição |
|---|---|
| f2e6e9c | Backup inicial antes da padronização |
| 8f4b705 | Fase 1: schema único para filmes, séries e livros |
| 130425c | Fase 1: métricas no frontmatter dos diários, novas notas, templates |
| 370f745 | Fase 1: kanban substituído por notas em 04-Projetos |
| cf5de69 | Fim de 'De quanta terra…'; remove Obsessão e Pecadores |
| 5843a2f | Cortex: registro da Fase 2 |
| f13de48 | Cortex: registro da Fase 3 |

Para ver tudo: `git log --oneline` em cada pasta.
