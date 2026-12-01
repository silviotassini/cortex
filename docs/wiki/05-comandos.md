# 05 · Comandos

Rode dentro de `~/Documentos/workspace/git/cortex` (ou use `uv run --project ~/Documentos/workspace/git/cortex …`
de qualquer lugar).

## cortex (CLI)

```bash
uv run cortex atualizar                 # reindexa o que mudou + vetores + copia o Google
uv run cortex atualizar --sem-google    # só o vault
uv run cortex atualizar --so google     # só um conector (pode repetir --so)
uv run cortex conectores                # quais conectores rodam e por quê
uv run cortex atualizar --sem-vetores   # rápido, sem embeddings (busca por texto continua)
uv run cortex atualizar --forcar        # reprocessa todas as notas (após mudar o indexador)
uv run cortex atualizar --simular --diff   # o que gravaria no vault, sem gravar (usa cópia do banco)
uv run cortex buscar "levei minha mãe ao médico"
uv run cortex buscar "parser UFDR" --tipo projeto --limite 10
uv run cortex perguntar "o que achei dos filmes de ficção científica?"   # GLM responde com fontes [n]
uv run cortex validar                   # = python -m cortex.schema
uv run cortex backup                    # cópia do banco em ~/.local/share/cortex/backups (rotação)
uv run cortex config                    # configuração em uso (toml, env, padrões)
uv run cortex init [--sem-vault | --vault CAMINHO] [--google] [--sim]   # configura do zero
uv run cortex google login [--credenciais ARQ] [--substituir]          # gera o token OAuth (navegador)
uv run cortex exportar [--pasta DIR] [--sem-markdown] [--git]          # JSONL + markdown, contra o aprisionamento
uv run cortex fatura importar FATURA.pdf [--simular]   # fatura Itaú: concilia com os gastos lançados
uv run cortex fatura revisar                           # prováveis e novos (id curto)
uv run cortex fatura mesmo|diferente|incluir [--categoria C]|descartar|desfazer ID
uv run cortex fatura incluir-novos                     # todos os novos com a categoria sugerida
uv run cortex web                       # web app em 127.0.0.1:8765 (o systemd já faz isso)
uv run cortex mcp                       # servidor MCP stdio (o Hermes inicia sozinho)
```

## Métricas do diário (`cortex.diario`)

Grava no banco (o dono das métricas) e, com o vault ligado, no frontmatter da nota do dia; tudo
numa transação. Idempotente: repetir o mesmo comando devolve `"status": "duplicado"`. Saída
sempre em JSON. Se a nota do dia estiver com o frontmatter quebrado, devolve `erro` e não grava.
`--data` aceita `YYYY-MM-DD`, `hoje` (padrão) ou `ontem`.

```bash
D="uv run python -m cortex.diario"
$D sono --acordou 05:00
$D --data ontem sono --dormiu 23:10 --qualidade 4
$D humor 4
$D exercicio natacao --km 0.75 --hora 17:00
$D exercicio corrida --km 8 --min 45 --hora 06:00 --obs "Pampulha"
$D gasto 11.80 "Lanche" --categoria alimentacao --hora 08:40
$D leitura "Gente pobre" --progresso "cap. 3"
$D leitura "O avesso da pele" --terminei
$D filme "Herege"                  # assistiu inteiro
$D filme "Herege" --comecei        # começou e não terminou
$D serie "Profundezas" --episodios 2 --ate T1E5
$D serie "Black Doves" --terminei
$D mostrar                         # mostra as métricas do dia, com índices
$D remover gastos 1                # remove o 2º gasto do dia (índice começa em 0)
$D remover sono                    # remove o campo inteiro
```

Aceita título em português ou original; acha a nota em `06-Entretenimento` e atualiza status,
`inicio`/`fim`, episódio e progresso da obra.

## Validação e índice

```bash
uv run python -m cortex.schema          # 0 erros esperado
sqlite3 ~/.local/share/cortex/cerebro.db "select tipo, count(*) from notas group by tipo"
```

## Script do diário (usado pelo Hermes)

```bash
python3 ~/scripts/obsidian_diary_creator.py --json '08:40 — Lanche; gastei R$ 11,80.'
python3 ~/scripts/obsidian_diary_creator.py --json --data ontem '21h — Vi o episódio 3 de Profundezas.'
python3 ~/scripts/obsidian_diary_creator.py --json --tipo evolucao 'Revisei os diários.'
```

`--tipo`: acontecimentos (padrão), resumo, evolucao, ideias, referencias.

## systemd

```bash
systemctl --user status cortex-web.service
systemctl --user restart cortex-web.service          # depois de mudar o código da web
systemctl --user list-timers cortex-atualizar.timer
systemctl --user start cortex-atualizar.service      # força uma atualização agora
journalctl --user -u cortex-web -u cortex-atualizar -n 50
```

## Hermes

```bash
hermes mcp test cortex           # confere o servidor MCP (11 ferramentas)
```

No Telegram: `/new` abre uma sessão nova (recarrega SOUL.md e skills).

## Celular (Tailscale)

```bash
sudo tailscale set --operator=$USER                  # uma vez
deploy/celular.sh                                    # publica https://pop-os.tail81cce4.ts.net
tailscale serve status
tailscale serve --https=443 off                      # desfaz
```

## Git

```bash
git -C ~/Documentos/obsidian status                  # o que o Hermes/você mudou no vault
git -C ~/Documentos/obsidian add -A && git -C ~/Documentos/obsidian commit -m "diário"
```
