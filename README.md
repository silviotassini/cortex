# cortex

Segundo cérebro: métricas do dia (sono, humor, treinos, gastos, leituras, filmes, séries), obras,
projetos e notas num banco SQLite, com busca híbrida, uma web app leve e um servidor MCP para agentes.
O vault do Obsidian e o Google (Agenda e Tarefas) são conectores opcionais: com vault, as métricas
são sincronizadas com o frontmatter nas duas direções; sem vault, o texto livre fica no próprio banco.

Documentação completa: **[docs/wiki](docs/wiki/README.md)**.

## Estado

- [x] Fase 0 — vault versionado com git
- [x] Fase 1 — schema único (entretenimento, diário, projetos), validador e métricas do diário
- [x] Fase 2 — indexador SQLite (FTS5 + sqlite-vec) + Google Calendar/Tasks + servidor MCP
- [x] Fase 3 — web app (Hoje, Linha do tempo, Estante, Busca, leitura de notas)
- [x] v2 da web — Métricas (gráficos), Pendências, ações (concluir tarefa no Google, +1 episódio, progresso/terminei), uso no celular (barra de abas, instalável como app)
- [ ] Fase 4 — rotinas do agente (resumo semanal, enriquecimento TMDB/OpenLibrary)

## Começar do zero

```bash
uv sync
uv run cortex init                 # pergunta fuso, vault (ou nenhum) e Google; cria config e banco
uv run cortex google login         # opcional: autoriza Agenda e Tarefas (instruções se faltar a credencial)
uv run cortex atualizar
uv run cortex web                  # http://127.0.0.1:8765 — "+ nota" e "+ diário de hoje" na tela Hoje
uv run python -m cortex.diario gasto 25 "Almoço" --categoria alimentacao
uv run cortex exportar --git       # tudo em JSONL + markdown (um vault Obsidian pronto), com histórico
```

## Uso

```bash
uv run cortex atualizar                        # reindexa o vault (incremental) e copia o Google
uv run cortex buscar "parser UFDR em Go"       # busca híbrida no terminal
uv run cortex perguntar "quantos km corri em novembro?"  # resposta do GLM (DGX01) citando as notas
uv run cortex mcp                              # servidor MCP (stdio) — registrado no Hermes
uv run cortex web                              # web app em http://127.0.0.1:8765
uv run cortex backup                           # cópia do banco com rotação (timer diário)
uv run cortex config                           # configuração em uso (~/.config/cortex/cortex.toml)
uv run cortex fatura importar fatura.pdf       # fatura do cartão Itaú: concilia e deixa os novos para revisar (/fatura)
deploy/instalar.sh                             # systemd --user: timer de 10 min, backup diário, web sempre de pé
```

Banco: `~/.local/share/cortex/cerebro.db` (CORTEX_DB). Embeddings: Nemotron-3.5-Embed na DGX02
(`https://10.39.107.246/v1`, via rota Tailscale do STPCIFS241), configurado em `~/.config/cortex/env`
(fora do git: URL, modelo, CA e chave). Sem esse arquivo o padrão é o Ollama local `embeddinggemma`.
Perguntas ao vault: GLM na DGX01 (`CORTEX_LLM_*` no mesmo arquivo); a busca escolhe os trechos e o GLM responde
citando [n] — na Busca da web (botão "Perguntar ao GLM"), no MCP e no terminal. Google: token OAuth em `google.token` do `~/.config/cortex/cortex.toml` (aqui, o do auto-gct); a cópia é leitura, a única escrita é concluir/reabrir tarefa pela web.
Configuração: `cortex.toml` (modelo em `deploy/cortex.toml.exemplo`); `uv run cortex config` mostra o que está em uso.

### No celular

A web app escuta só em `127.0.0.1`. Para abrir no celular sem expor nada na internet, use o Tailscale
(já instalado neste PC): instale o app Tailscale no celular com a mesma conta e rode `deploy/celular.sh`.
O endereço fica `https://pop-os.<tailnet>.ts.net`. No navegador do celular, "Adicionar à tela inicial"
instala como app. As ações que escrevem (POST) só aceitam pedidos da própria página (cabeçalho HX-Request
e Origin igual ao Host).

### Ferramentas MCP

`buscar`, `ler_nota`, `diario`, `metricas`, `metricas_nao_registradas`, `midia`, `projetos`,
`agenda`, `tarefas`, `linha_do_tempo`, `perguntar` (RAG com o GLM), `reindexar`.

### Métricas e validação

```bash
uv run python -m cortex.schema                 # valida o vault (código 1 se houver erro)
uv run python -m cortex.diario --help          # grava métricas do diário (banco + frontmatter)
uv run python -m cortex.diario exercicio natacao --km 0.75 --hora 17:00
uv run python -m cortex.diario mostrar --data ontem
```

`CORTEX_VAULT` (ou `vault.caminho` no toml) troca o caminho do vault (útil para testar numa cópia).

## Schema

- **Entretenimento** (`06-Entretenimento/{filmes,series,livros}`): `tipo, titulo, titulo_original, ano,
  genero[], status (quero|em_andamento|concluido|abandonado), inicio, fim, nota (0–10), nota_critica,
  plataforma` + `diretor` | `criador, temporada, episodio, total_*` | `autor, paginas, progresso`.
- **Diário** (`01-Diario/YYYY-MM-DD.md`): `sono{dormiu, acordou, qualidade}, humor (1–5),
  exercicio[{tipo, hora, distancia_km, duracao_min, obs}], gastos[{valor, descricao, categoria, hora}],
  leitura[{livro, progresso}], filmes[], series[{serie, episodios, ate}]`.
- **Projetos** (`04-Projetos`): `tipo: projeto, titulo, status (ideia|ativo|pausado|concluido|descartado),
  prioridade, inicio, prazo, repo`.

`scripts/` guarda as migrações únicas da Fase 1 (já aplicadas; mantidas como registro).
