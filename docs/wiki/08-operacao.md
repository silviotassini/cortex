# 08 · Operação

## Serviços (systemd `--user`)

Instalados com `deploy/instalar.sh` (copia `deploy/systemd/*` para `~/.config/systemd/user/`).

| Unidade | Faz |
|---|---|
| `cortex-atualizar.timer` | dispara `cortex-atualizar.service` 2 min após o boot e a cada 10 min |
| `cortex-atualizar.service` | `cortex atualizar` (vault incremental + vetores + Google) |
| `cortex-web.service` | web app na porta 8765, reinicia se cair |

Desinstalar:
```bash
systemctl --user disable --now cortex-atualizar.timer cortex-web.service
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

- `~/.local/share/cortex/cerebro.db` — é **descartável**: tudo vem do vault e do Google.
- Recriar do zero: apague o arquivo e rode `uv run cortex atualizar` (com Ollama ligado; ~1–2 min).
- Tabelas: `notas`, `trechos`, `trechos_fts` (FTS5), `trechos_vec` (sqlite-vec), `eventos`
  (linhas do diário), `g_eventos`, `g_tarefas`, `meta`.

## Dependências externas

| Serviço | Checar |
|---|---|
| Ollama + `embeddinggemma` | `curl -s localhost:11434/api/tags` · `ollama pull embeddinggemma` |
| Token Google (auto-gct) | se expirar sem renovar: rode o auto-gct para reautorizar |
| Tailscale | `tailscale status` · `tailscale serve status` |

Sem Ollama a busca por texto continua funcionando (`aviso` na resposta); vetores são gerados depois.

Trocar o servidor de embeddings (outro endpoint compatível com OpenAI):
```bash
export CORTEX_EMBED_URL=http://servidor:8000/v1 CORTEX_EMBED_MODEL=modelo CORTEX_EMBED_KEY_ENV=NOME_DA_VAR_COM_CHAVE
uv run cortex atualizar --forcar     # dimensão diferente recria a tabela de vetores
```

Outras variáveis: `CORTEX_VAULT`, `CORTEX_DB`, `CORTEX_DADOS`, `CORTEX_GOOGLE_TOKEN`.

## Backup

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
