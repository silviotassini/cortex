# 03 · Estrutura de pastas

## Repositório `~/Documentos/workspace/git/cortex`

```
cortex/
├── cortex/                    pacote Python
│   ├── __main__.py            CLI `cortex` (atualizar, buscar, mcp, web, validar)
│   ├── config.py              caminhos e variáveis de ambiente (banco, embeddings, Google)
│   ├── vault.py               ler/gravar notas (ruamel.yaml), normalizar títulos
│   ├── schema.py              schema canônico + validador (`python -m cortex.schema`)
│   ├── diario.py              grava métricas do diário no banco e na nota do dia (`python -m cortex.diario`)
│   ├── notas.py               notas de texto livre criadas no cortex (fonte = 'cortex', sem vault)
│   ├── inicio.py              `cortex init` e `cortex google login`
│   ├── exportar.py            `cortex exportar`: JSONL + markdown (vault pronto) + git
│   ├── faturas/               fatura do cartão: importar, conciliar, revisar (`cortex fatura`, página /fatura)
│   │   └── itau.py            leitor do PDF do Itaú (pdftotext -bbox-layout, confere as somas)
│   ├── db.py                  esquema SQLite, conexão, migrações versionadas, backup
│   ├── embed.py               cliente de embeddings (OpenAI-compatível; Nemotron na DGX02 via ~/.config/cortex/env)
│   ├── indexar.py             camada de busca: trechos, FTS, vetores e eventos derivados de `notas`
│   ├── entidades.py           modelo canônico: inserir/alterar/apagar com histórico (`mudancas`) e vínculos
│   ├── conectores/            origens de dados (contrato em __init__.py)
│   │   ├── vault.py           sincroniza o vault (incremental, por hash; `--simular`)
│   │   ├── vault_diario.py    diário ↔ banco em 3 vias (exporta, importa edições, conflitos)
│   │   ├── vault_notas.py     mídias e projetos ↔ banco em 3 vias (uma nota = um registro)
│   │   └── google.py          espelho da Agenda/Tarefas; concluir/reabrir tarefa
│   ├── consultas.py           buscar, ler_nota, diario, metricas, agenda, tarefas, linha do tempo…
│   ├── mcp_server.py          servidor MCP (11 ferramentas) para o Hermes
│   └── web/
│       ├── app.py             rotas FastAPI, filtros de data, proteção de escrita
│       ├── v2.py              dados de Métricas, Pendências, ações sobre mídia e conflitos
│       ├── templates/         base, hoje, linha, estante, busca, nota, metricas, pendencias,
│       │                      e parciais (_tarefa, _obra, _conflito, _resultados, _linha_dias), nota_form, fatura, _fatura_item
│       └── static/            style.css, htmx.min.js, icone.svg, icone-192/512.png
├── deploy/
│   ├── instalar.sh            instala timer + web app no systemd --user
│   ├── celular.sh             publica a web app na rede Tailscale
│   └── systemd/               cortex-atualizar.{service,timer}, cortex-web.service
├── scripts/                   migrações únicas da Fase 1 (já aplicadas; ficam como registro)
│   ├── migrar_entretenimento.py
│   └── backfill_diario.py
├── docs/wiki/                 esta wiki
├── pyproject.toml / uv.lock   dependências (uv)
└── README.md
```

## Vault `~/Documentos/obsidian`

```
00-Inbox/            dashboards (Dataview) com os status novos
01-Diario/           YYYY-MM-DD.md — uma nota por dia, com métricas no frontmatter
03-Pericias/
04-Projetos/         uma nota por projeto (substituiu o kanban 02-Tarefas)
05-Estudos/
06-Entretenimento/
  ├── filmes/
  ├── series/
  └── livros/
99-Templates/        filme.md, serie.md, livro.md, projeto.md (Templater) + diário
Excalidraw/          ignorado pelo índice
.obsidian/           configuração do Obsidian (parcialmente fora do git)
```

## Arquivos fora do repositório

| Caminho | O que é |
|---|---|
| `~/.local/share/cortex/cerebro.db` | Índice SQLite (pasta 700, arquivo 600). Pode ser apagado e recriado com `cortex atualizar --forcar`. |
| `~/.local/share/cortex/backups/` | Cópias do banco feitas pelo `cortex backup` (as 14 mais recentes). |
| `~/.config/cortex/cortex.toml` | Configuração (fuso, vault e pastas, token do Google, backup). Modelo em `deploy/cortex.toml.exemplo`. |
| `~/.config/cortex/env` | Segredos e endpoints de embeddings/LLM (permissão 600). |
| `~/Documentos/workspace/git/auto-gct/token.json` | Token OAuth do Google (do projeto auto-gct), apontado por `google.token`. O cortex renova e regrava quando expira. |
| `~/.config/systemd/user/cortex-*` | Unidades systemd instaladas por `deploy/instalar.sh`. |
| `~/.hermes/config.yaml` | Bloco `mcp_servers.cortex` (ver [06-hermes](06-hermes.md)). |
| `~/.hermes/SOUL.md` | Regra das métricas do diário. |
| `~/.hermes/skills/note-taking/obsidian/SKILL.md` | Skill do vault (schema, MCP cortex, projetos). |
| `~/.hermes/skills/note-taking/obsidian-daily-log/SKILL.md` | Skill do diário (script + métricas). |
| `/home/silvio/scripts/obsidian_diary_creator.py` | Script que o Hermes usa para escrever no diário; avisa `metricas_pendentes`. |
