# 11 · Plano: banco como centro

Proposta de 30/11/2026. Objetivo: qualquer pessoa usar o cortex **sem precisar de um vault igual
ao do Silvio**. O banco passa a ser o centro e cada origem de dados (Google, vault, futuras) vira
um **conector**. O vault continua funcionando para quem tem.

## Decisão central: cada tipo de dado tem um dono

Não haverá sincronização bidirecional genérica. Cada tipo de dado tem uma única fonte da verdade:

| Dado | Dono | Papel do banco | Papel do vault |
|---|---|---|---|
| Agenda e tarefas | **Google** | espelho (escrita via API e depois re-sync) | — |
| Métricas do diário (sono, humor, exercício, gastos, leitura, filmes/séries do dia) | **banco** | registro oficial | importa edição manual e exporta para o frontmatter (opcional) |
| Mídia (filmes, séries, livros) e projetos | **banco** | registro oficial | idem; o corpo da nota continua sendo do vault |
| Texto livre (corpo das notas, acontecimentos) | **vault** (se houver), senão **banco** | índice / registro | fonte |
| Trechos, FTS e vetores | — (derivado) | reconstruível a qualquer momento | — |

## Banco: continuar no SQLite

**Recomendação: manter o SQLite.** O volume atual é pequeno: 10 MB, 211 notas, 959 trechos,
166 tarefas e 58 eventos. Mesmo com 100× mais dados ele continua confortável. E ele já entrega
o que o cortex usa:

- FTS5 (busca textual) e sqlite-vec (vetores) no mesmo arquivo, sem servidor;
- WAL: leitores simultâneos (web, MCP, timer) e um escritor por vez, suficiente para um usuário;
- funções JSON, tabelas `STRICT`, `PRAGMA user_version` para migrações;
- backup trivial (`VACUUM INTO` ou a API de backup) e um arquivo por usuário, o que simplifica
  o modelo "cada pessoa roda o seu cortex".

Limites a respeitar:

- **Não colocar o `.db` em pasta sincronizada** (Syncthing, Dropbox, NFS): corrompe. Para levar
  os dados a outra máquina, use a exportação.
- Transações curtas e `busy_timeout`. Escritas longas, como embeddings em lote, devem ser
  commitadas em pedaços (já é assim).

Quando trocar:

| Cenário | Alternativa |
|---|---|
| Serviço hospedado com muitos usuários num servidor só, ou vários processos escrevendo muito ao mesmo tempo | **PostgreSQL + pgvector** (busca textual com `tsvector` em português, `pg_trgm`) |
| Mesmo banco em vários dispositivos (PC e celular offline) | **libSQL/Turso** (SQLite com réplicas embutidas): muda pouco o código |
| Análises pesadas | DuckDB lendo o SQLite, como ferramenta auxiliar (não como banco principal) |

Para não fechar essa porta: SQL simples, sem depender de recursos exóticos fora do FTS e dos
vetores, e todo acesso a FTS e vetores concentrado em `consultas.py`/`indexar.py`.

## Modelo de dados

Convenções em todas as tabelas de entidade: `id TEXT` (UUIDv7, portátil entre bancos e
exportações), `criado`, `atualizado` (ISO 8601 UTC) e `apagado` (lápide: sem ela, um conector
não distingue "apagado" de "nunca existiu").

```sql
-- Entidades (o banco é o dono)
CREATE TABLE dias (            -- uma linha por dia com métricas simples
    id TEXT PRIMARY KEY, data TEXT UNIQUE NOT NULL,
    dormiu TEXT, acordou TEXT, sono_qualidade INTEGER, humor INTEGER,
    criado TEXT, atualizado TEXT, apagado TEXT) STRICT;
CREATE TABLE exercicios (id TEXT PRIMARY KEY, data TEXT NOT NULL, hora TEXT, tipo TEXT NOT NULL,
    km REAL, minutos REAL, obs TEXT, criado TEXT, atualizado TEXT, apagado TEXT) STRICT;
CREATE TABLE gastos (id TEXT PRIMARY KEY, data TEXT NOT NULL, hora TEXT, valor REAL NOT NULL,
    descricao TEXT, categoria TEXT NOT NULL, criado TEXT, atualizado TEXT, apagado TEXT) STRICT;
CREATE TABLE midias (id TEXT PRIMARY KEY, tipo TEXT NOT NULL,        -- filme|serie|livro
    titulo TEXT NOT NULL, titulo_original TEXT, ano INTEGER, status TEXT NOT NULL,
    inicio TEXT, fim TEXT, nota REAL, extra TEXT,                     -- JSON: autor, temporada…
    criado TEXT, atualizado TEXT, apagado TEXT) STRICT;
CREATE TABLE consumos (id TEXT PRIMARY KEY, midia_id TEXT NOT NULL REFERENCES midias(id),
    data TEXT NOT NULL, progresso TEXT, episodios INTEGER,           -- leitura/filme/série do dia
    criado TEXT, atualizado TEXT, apagado TEXT) STRICT;
CREATE TABLE projetos (...);   -- mesmo padrão
CREATE TABLE notas (...);      -- a atual, + id TEXT e "fonte": texto livre (vault ou criado na web)

-- Espelhos (o dono é externo): continuam g_eventos e g_tarefas, + atualizado/apagado

-- Proveniência: como cada entidade se liga a cada fonte
CREATE TABLE vinculos (
    entidade TEXT NOT NULL, entidade_id TEXT NOT NULL,   -- ('gastos', '0193…')
    fonte TEXT NOT NULL,                                  -- 'vault' | 'google' | …
    id_externo TEXT NOT NULL,                             -- 'diario/2026-11-30.md#gastos[2]'
    hash_base TEXT,                                       -- hash do lado externo no último sync
    sincronizado TEXT,                                    -- quando
    PRIMARY KEY (fonte, id_externo)) STRICT;

CREATE TABLE conflitos (id INTEGER PRIMARY KEY, entidade TEXT, entidade_id TEXT, fonte TEXT,
    valor_banco TEXT, valor_externo TEXT, detectado TEXT, resolvido TEXT) STRICT;

-- Diário de mudanças: histórico, desfazer e exportação incremental
CREATE TABLE mudancas (id INTEGER PRIMARY KEY, quando TEXT, origem TEXT,  -- web|mcp|cli|vault|google
    entidade TEXT, entidade_id TEXT, operacao TEXT, antes TEXT, depois TEXT) STRICT;
```

A camada de busca (`trechos`, `trechos_fts`, `trechos_vec`, `eventos`) continua **derivada**.
Ela é gerada a partir de `notas` e de uma "ficha" textual de cada entidade, como já acontece em
`indexar.ficha`, e pode ser apagada e refeita.

## Conectores

```python
class Conector(Protocol):
    nome: str                                   # 'vault', 'google'
    def importar(self, con) -> Relatorio: ...   # externo → banco
    def exportar(self, con) -> Relatorio: ...   # banco → externo (opcional)
```

Ficam em `cortex/conectores/` e são ligados no `~/.config/cortex/cortex.toml`:

```toml
fuso = "America/Sao_Paulo"

[conectores.google]
token = "~/.config/cortex/google-token.json"
agenda_dias = [-30, 60]

[conectores.vault]
caminho = "~/Documentos/obsidian"
exportar = true                       # escreve métricas de volta no frontmatter
[conectores.vault.pastas]             # mapeamento: o vault do Silvio vira só uma configuração
diario = "01-Diario"
filme = "06-Entretenimento/filmes"
serie = "06-Entretenimento/series"
livro = "06-Entretenimento/livros"
projeto = "04-Projetos"
```

### Sincronização com o vault (3 vias, por registro)

Para cada vínculo, compara a versão do banco, a do arquivo e a `hash_base` (o último ponto em
que os dois concordavam):

| Arquivo mudou? (`hash ≠ hash_base`) | Banco mudou? (`atualizado > sincronizado`) | Ação |
|---|---|---|
| não | não | nada |
| sim | não | importar (edição manual no Obsidian) |
| não | sim | exportar (gravar no frontmatter) |
| sim | sim | **conflito**: o mais recente vence, o outro vai para `conflitos` e aparece na web |

Itens de lista, como gastos e exercícios, ganham um `id` curto no frontmatter para o pareamento
não depender da posição na lista. Arquivo apagado gera lápide no banco, e entidade apagada no
banco remove o item do frontmatter. O `mtime` serve só de atalho: arquivo com `mtime` igual
nem é lido.

### Google

Continua dono. As ações da web chamam a API e só depois atualizam o espelho (como `acao_tarefa`
já faz). Duas melhorias: sync incremental (`syncToken` na agenda, `updatedMin` nas tarefas) no
lugar do `DELETE` + reinserção, e fluxo OAuth próprio (`cortex google login`), sem depender do
token do auto-gct.

## Fases

Cada fase deixa o sistema funcionando e pode virar um commit independente.

**F0 · Preparação** (sem mudança de comportamento) — ✅ feita em 30/11/2026
- Migrações numeradas com `PRAGMA user_version` no lugar de `db._migrar`.
- `cortex.toml` + remover valores fixos: `VAULT` padrão em `/home/silvio/...` (`vault.py`), fuso
  fixo em `google_sync.py`/`diario.py`, caminho do token do auto-gct (`config.py`).
- `cortex backup` (`VACUUM INTO` com rotação) no timer do systemd.

**F1 · Camada de conectores** (refatoração) — ✅ feita em 30/11/2026
- `google_sync.py` → `conectores/google.py`; parte de leitura do `indexar.py` → `conectores/vault.py`.
- `cortex atualizar` passa a iterar os conectores habilitados.

**F2 · Modelo canônico, vault ainda dono** — ✅ feita em 30/11/2026
- Criar `dias`, `exercicios`, `gastos`, `midias`, `consumos`, `projetos`, `vinculos`.
- O conector do vault importa o frontmatter para essas tabelas.
- `consultas.py` (métricas, estante, pendências) passa a ler das tabelas novas, não do JSON `fm`.
- Validação: comparar as telas de Métricas antes e depois (mesmos números).
- Feito: migração 2; `entidades.sincronizar` (diff por origem com lápides); a leitura passa por
  `consultas.dias_registrados`. Diferenças aceitas: títulos sem `[[ ]]` nas saídas do MCP e
  `midia` sem data ordenada por título (antes: data de modificação do arquivo).
  Projetos: os campos vêm de `projetos`, mas "em aberto"/histórico continuam no corpo da nota.
  Ficou para a F3: `acao_midia` (web) ainda lê o frontmatter, porque é caminho de escrita.

**F3 · Inverter o dono das métricas do diário** — ✅ feita em 30/11/2026
- `diario.py`, as ações da web e as ferramentas MCP gravam no banco (+ `mudancas`).
- O conector do vault exporta para o frontmatter e importa as edições manuais (3 vias + `conflitos`).
- Tela de conflitos na web. Atualizar as skills do Hermes, se mudarem de comando.
- O `schema.py` vira validação das entidades no banco (o validador do vault continua para o export).
- Feito: migração 3 (`mudancas`, `conflitos`; o espelho do diário da F2 é refeito com ids);
  `entidades.inserir/alterar/apagar` normalizam pelos tipos das colunas (o hash do banco e o do
  arquivo batem) e registram em `mudancas`; `conectores/vault_diario.py` faz as 3 vias por
  registro e só reescreve os campos que mudaram. Itens de `exercicio`/`gastos` ganharam um `id`
  curto no frontmatter (primeira sincronização: 74 linhas `id:` em 31 notas, nada mais);
  leitura/filmes/séries são casados pelo título. `cortex.diario` manteve a interface (o Hermes não
  muda) e grava numa transação só: sincroniza a nota do dia antes (traz edições manuais), grava no
  banco, sincroniza de novo (exporta). `cortex atualizar --simular --diff` roda numa cópia do banco.
  Conflitos aparecem em Pendências. Validação: as 13 telas e as saídas do MCP idênticas às da F2.
  O `schema.py` continua validando o vault (agora também ids repetidos); a validação na gravação
  é a do `cortex.diario` (categorias, tipos de exercício, horários).
  Ficou para a F4: o status/progresso das obras ainda é gravado na nota da obra.

**F4 · Mídia e projetos** no mesmo esquema da F3. O corpo da nota continua sendo do vault. — ✅ feita em 30/11/2026
- Feito: `conectores/vault_notas.py` (uma nota = um registro, `id_externo` = caminho) reusa a
  decisão em 3 vias do diário (`vault_diario.tres_vias`) e só escreve no frontmatter as colunas e
  as chaves de `extra` que mudaram. `extra` virou JSON canônico (chaves ordenadas) em
  `entidades.normal`, para a ordem não contar como mudança. O `cortex.diario` acha a obra no
  banco (`achar_midia`) e grava status/início/fim/progresso/episódio em `midias`; a nota da obra
  recebe a cópia. A ação de mídia da web lê `midias.extra`. Saem `vault.resolver_midia` e
  `entidades.sincronizar`. Transição (VERSAO_ENTIDADES 3): nenhum arquivo reescrito. Validação:
  telas e saídas do MCP idênticas às da F3.
- Limites: o cortex não cria nem apaga notas de obra/projeto (registro apagado no banco com a nota
  ainda lá volta a valer); criar registros sem nota fica para a F5.

**F5 · Modo sem vault** — ✅ feita em 30/11/2026
- `cortex init` (cria config e banco, pergunta quais conectores ligar), `cortex google login`.
- Notas de texto livre criadas pela web e guardadas em `notas` com `fonte = 'cortex'`.
- `cortex exportar` → JSONL por entidade + markdown (opcional, num repositório git). É a saída
  contra o aprisionamento e serve de backup legível.
- Feito: migração 4 (`notas.fonte`); `notas.py` + web (`/notas/nova`, `/editar/...`, "+ nota" e
  "+ diário de hoje" na tela Hoje); `inicio.py` (`init` lê a pasta do diário do
  `.obsidian/daily-notes.json`; `google login` com `InstalledAppFlow`, recusa sobrescrever token);
  `exportar.py`. Sem vault: obra citada e desconhecida nasce em `midias`; `diario()` mostra dias só
  com métricas; links de dia caem no diário do cortex ou na linha do tempo; ações de obra usam o
  id (não o arquivo). Diferenças no modo com vault: "+ nota" em Hoje e `id` nas saídas de `midia`.
  Não testado de ponta a ponta: a troca de código do `google login` (precisa do navegador).

**F6 · Distribuição** (opcional): pacote instalável, README para terceiros, app OAuth do Google.
Em modo de teste, o Google limita o app a 100 usuários cadastrados à mão; acima disso é preciso
passar pela verificação, porque os escopos de Agenda e Tarefas são sensíveis.

## Riscos

- **F3 é a fase arriscada.** Antes dela, fazer backup do vault (git) e do banco, e rodar o
  conector do vault em modo `--simular`, mostrando o que exportaria sem gravar.
- Diferenças de formatação do YAML no export: continuar com o ruamel preservando a ordem
  (`diario.ORDEM`) para não gerar diffs enormes no git do vault.
- O Hermes grava hoje via `cortex.diario`. Manter a mesma interface de linha de comando na F3 e
  trocar só o que fica por baixo.
