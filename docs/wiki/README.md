# Wiki do cortex

Registro de tudo que foi feito no projeto **cortex**, o segundo cérebro do Silvio, desde o início
(24/11/2026). Serve para consultar configuração, comandos, estrutura e decisões sem precisar
reler o código.

| Página | O que tem |
|---|---|
| [01 · Visão geral](01-visao-geral.md) | Objetivo, decisões e arquitetura |
| [02 · Plano e histórico](02-plano-e-historico.md) | As fases, o que cada uma entregou, commits |
| [03 · Estrutura de pastas](03-estrutura.md) | Repositório, vault e arquivos fora do repositório |
| [04 · Schema das notas](04-schema.md) | Frontmatter de diário, filmes/séries/livros e projetos |
| [05 · Comandos](05-comandos.md) | Cola de todos os comandos do dia a dia |
| [06 · Hermes](06-hermes.md) | MCP, skills, SOUL.md e como o Hermes grava métricas |
| [07 · Web app](07-web-app.md) | Telas, ações, celular (Tailscale) e segurança |
| [08 · Operação](08-operacao.md) | systemd, banco, backup, atualização e restauração |
| [09 · Problemas e soluções](09-problemas.md) | O que deu errado no caminho e como resolver de novo |
| [10 · Próximos passos](10-proximos-passos.md) | O que ficou pendente e ideias |
| [11 · Plano: banco como centro](11-banco-central.md) | Inversão vault → banco, conectores, sync e escolha do banco |
| [12 · Plano: normalizar o banco](12-normalizacao.md) | Domínios, cartões, mídias e links: fases N0–N4 e decisões em aberto |

**Resumo em uma linha:** o vault Obsidian é a fonte da verdade; o cortex padroniza as notas,
indexa tudo (mais Google Agenda e Tarefas) num SQLite com busca por texto e por significado, e
expõe isso para o Hermes (via MCP) e para uma web app leve em http://127.0.0.1:8765.
