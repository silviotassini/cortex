# 08 · Operação

## Serviços (systemd `--user`)

Instalados com `deploy/instalar.sh` (copia `deploy/systemd/*` para `~/.config/systemd/user/`).

| Unidade | Faz |
|---|---|
| `cortex-atualizar.timer` | dispara `cortex-atualizar.service` 2 min após o boot e a cada 10 min |
| `cortex-atualizar.service` | `cortex atualizar` (conectores vault e Google + vetores pendentes) |
| `cortex-web.service` | web app na porta 8765, reinicia se cair |
| `cortex-backup.timer` | `cortex backup` todo dia às 03:30 (com até 10 min de atraso aleatório; roda depois se o PC estava desligado) |

Desinstalar:
```bash
systemctl --user disable --now cortex-atualizar.timer cortex-backup.timer cortex-web.service
rm ~/.config/systemd/user/cortex-*
```

Além do timer, a web app e o MCP reindexam o vault (sem vetores) se o índice tiver mais de 60 s,
então mudanças no Obsidian aparecem quase na hora; os vetores ficam para o timer.

## Depois de mudar o código

```bash
systemctl --user restart cortex-web.service        # web app
# MCP: o Hermes inicia o servidor; reinicie o gateway do Hermes
uv run cortex atualizar --forcar                   # se mudou o indexador/trechos
```

## Banco

- `~/.local/share/cortex/cerebro.db` — hoje ainda é **descartável**: tudo vem do vault e do Google.
  Isso deixa de valer a partir da F3 do [plano do banco central](11-banco-central.md); por isso já existe backup.
- Recriar do zero: apague o arquivo e rode `uv run cortex atualizar` (com o servidor de embeddings acessível; ~25 s).
- Tabelas de busca (derivadas): `notas`, `trechos`, `trechos_fts` (FTS5), `trechos_vec` (sqlite-vec),
  `eventos` (linhas do diário). Espelho do Google: `g_eventos`, `g_tarefas`. Controle: `meta`.
- **Modelo canônico** (F2): `dias` (sono, humor), `exercicios`, `gastos`, `consumos` (leitura,
  filmes e séries do dia, ligados à obra por `midia_id`), `midias`, `projetos`. Ids UUIDv7;
  `apagado` é a lápide (as consultas filtram `apagado IS NULL`). Hoje são preenchidas pelo
  conector do vault; métricas, estante, pendências e as ferramentas MCP já leem daqui.
- `vinculos`: de qual registro externo veio cada entidade (`fonte`, `id_externo` como
  `01-Diario/2026-11-30.md#gastos[2]`, `origem` = arquivo) e o hash no último sync. Itens de
  lista são casados pela posição até a F3 dar um id a cada um.
- Mudou o mapeamento frontmatter → entidades (`conectores/vault.py`)? Suba `VERSAO_ENTIDADES`:
  o próximo `atualizar` repassa todas as notas.
- **Migrações:** a versão do esquema fica em `PRAGMA user_version`; `db.MIGRACOES` é a lista de
  funções, uma por versão, aplicadas em ordem ao abrir o banco (cada uma numa transação). Para mudar
  o esquema, acrescente uma função no fim da lista; nunca edite uma já publicada. Se o código for
  mais antigo que o banco (ex.: depois de um `git reset`), `conectar()` recusa com `BancoMaisNovo`:
  restaure um backup.

## Dependências externas

| Serviço | Checar |
|---|---|
| Nemotron Embed (DGX02) | `curl --cacert ~/dgx-spif/dgx-cluster-rootCA.pem -o /dev/null -w '%{http_code}\n' https://10.39.107.246/v1/models` (401 sem chave = acessível) |
| Token Google (`google.token` no toml; hoje o do auto-gct) | se expirar sem renovar: rode o auto-gct para reautorizar |
| Tailscale | `tailscale status` · `tailscale serve status` |

Sem o servidor de embeddings a busca por texto continua funcionando (`aviso` na resposta); vetores são gerados depois.

Servidor de embeddings: `~/.config/cortex/env` (permissão 600, fora do git; lido por CLI, web e MCP;
variáveis do ambiente têm precedência; `CORTEX_ENV_FILE` troca o caminho):
```bash
CORTEX_EMBED_URL=https://10.39.107.246/v1
CORTEX_EMBED_MODEL=nvidia/Nemotron-3.5-Embed-1B-BF16
CORTEX_EMBED_CA=~/dgx-spif/dgx-cluster-rootCA.pem   # CA própria do cluster
CORTEX_EMBED_KEY_ENV=CORTEX_EMBED_KEY
CORTEX_EMBED_KEY=<chave de embedding>
```
Ao trocar URL ou modelo, o próximo `cortex atualizar` apaga os vetores antigos e refaz todos
(`meta.embed_modelo`). Para o Nemotron o cliente envia `input_type` query/passage. Voltar ao Ollama:
comente as linhas do arquivo.

Perguntas ao vault (GLM na DGX01), no mesmo arquivo:
```bash
CORTEX_LLM_URL=https://10.39.107.245/v1
CORTEX_LLM_MODEL=nvidia/GLM-5.3-Flash-FP4-Local
CORTEX_LLM_CA=~/dgx-spif/dgx-cluster-rootCA.pem
CORTEX_LLM_KEY_ENV=CORTEX_LLM_KEY
CORTEX_LLM_KEY=<chave do GLM>          # a mesma do provedor dgx01 do Hermes
# CORTEX_LLM_MAX_TOKENS=4096           # inclui o raciocínio; aumente se vier "resposta cortada"
```
O GLM atende uma sequência por vez: se o Hermes estiver respondendo, a pergunta espera na fila.

## Configuração (`cortex.toml`)

Segredos ficam no `env` acima; o resto em `~/.config/cortex/cortex.toml` (`CORTEX_CONFIG` troca o
caminho). Modelo comentado: `deploy/cortex.toml.exemplo`. Precedência: variável de ambiente >
toml > padrão. `uv run cortex config` mostra os valores em uso.

| Chave no toml | Variável | Padrão |
|---|---|---|
| `fuso` | `CORTEX_FUSO` | `America/Sao_Paulo` |
| `dados` | `CORTEX_DADOS` | `~/.local/share/cortex` |
| `banco` | `CORTEX_DB` | `<dados>/cerebro.db` |
| `vault.caminho` | `CORTEX_VAULT` | `~/Documentos/obsidian` |
| `vault.pastas.{diario,entretenimento,projetos,templates}` | — | `01-Diario`, `06-Entretenimento`, `04-Projetos`, `99-Templates` |
| `google.token` | `CORTEX_GOOGLE_TOKEN` | `~/.config/cortex/google-token.json` (nesta máquina o toml aponta para o do auto-gct) |
| `google.dias_antes` / `dias_depois` | — | 30 / 60 |
| `vault.ativo`, `google.ativo` | — | `"auto"`: roda se disponível (pasta/token existe). `true`: indisponível vira erro (saída 1). `false`: nunca roda. Nesta máquina os dois estão `true`. |
| `backup.pasta` | `CORTEX_BACKUP` | `<dados>/backups` |
| `backup.manter` | — | 14 |

## Backup

- **Banco:** `uv run cortex backup` grava `<dados>/backups/cerebro-AAAAMMDD-HHMMSS.db` com
  `VACUUM INTO` (cópia consistente mesmo com a web e o timer abertos) e apaga as mais antigas além
  de `backup.manter`. Roda sozinho pelo `cortex-backup.timer`. Restaurar: pare os serviços, copie o
  arquivo por cima de `cerebro.db` e apague `cerebro.db-wal`/`-shm`.
- **Vault:** git em `~/Documentos/obsidian`. Faça commit de vez em quando (o Hermes não comita).
  O `.gitignore` protege o token do plugin google-calendar — nunca o versione.
- **cortex:** git em `~/Documentos/workspace/git/cortex`.
- **Hermes:** antes de mexer, as versões anteriores de config/skills/SOUL ficaram copiadas na
  pasta temporária da sessão; para histórico durável, considere versionar `~/.hermes/skills`.

## Testar sem mexer nos dados reais

```bash
cp -r ~/Documentos/obsidian /tmp/vault-teste && cp ~/.local/share/cortex/cerebro.db /tmp/teste.db
CORTEX_VAULT=/tmp/vault-teste CORTEX_DB=/tmp/teste.db uv run cortex web --porta 8766
```
