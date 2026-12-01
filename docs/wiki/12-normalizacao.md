# 12 · Plano: normalizar o banco

Proposta de 01/12/2026, sobre o banco na versão 5 (migrações até `_m005_faturas`). O núcleo já
está bem modelado: ids UUIDv7, tabelas `STRICT`, lápides, `vinculos` e `mudancas`. O que falta
normalizar está em quatro lugares, mais a ausência de restrições nos valores.

## O que está desnormalizado

| Onde | Problema | Dado real (01/12) |
|---|---|---|
| `gastos.categoria`, `fatura_itens.categoria`, `regras_categoria.categoria` | Texto livre. A lista válida só existe no código (`schema.CATEGORIAS_GASTO`), assim como a regra "transferência não entra no total". | 10 categorias, nenhuma inválida |
| `fatura_itens.cartao` + `titular` | O titular se repete em cada linha, e "quais cartões são meus" mora no `cortex.toml`. | 4 cartões (os de outras pessoas deixaram de ser gravados em `1c4a820`) |
| `midias.extra` (JSON) | Campos fixos (autor, diretor, temporada, episodio, paginas…) ficam escondidos no JSON. `genero` e `tags` são listas dentro de uma coluna (fere a 1FN). | 11 chaves; gêneros inconsistentes ("ficcao cientifica" sem acento, "ciência política" com) |
| `notas.links` (JSON) | Os backlinks são achados com `links LIKE ?` (`web/app.py`). Isso casa por trecho do nome: um link para "Herege" também acha "Hereges". | |
| Enums (`status`, `tipo`, `situacao`, `prioridade`) e datas | Sem `CHECK`: o banco aceita qualquer valor, e só o código valida. | |

## Fases

Cada fase é uma migração nova (`_m006…`), deixa o sistema funcionando e vira um commit, como
na F0–F5 do [plano do banco central](11-banco-central.md).

**N0 · Base para reconstruir tabelas** (sem mudança de comportamento)
- Para adicionar FK ou `CHECK` no SQLite é preciso recriar a tabela. Há duas armadilhas aqui:
  - o `migrar()` roda dentro de `BEGIN IMMEDIATE`, onde `PRAGMA foreign_keys = OFF` não faz efeito;
  - `ALTER TABLE gastos RENAME` reescreveria a FK de `fatura_itens` para apontar para a tabela
    antiga.
- Solução: um helper `_reconstruir(con, tabela, ddl_nova)` que faz `PRAGMA defer_foreign_keys = ON`,
  cria `x_nova`, copia os dados, apaga `x`, renomeia `x_nova` para `x` e roda
  `PRAGMA foreign_key_check` antes do `COMMIT`.
- Um comando `cortex verificar` para o que FK não cobre: as referências polimórficas
  `vinculos`/`mudancas`/`conflitos` → (entidade, id) e se `consumos.tipo` bate com o tipo da obra.

**N1 · Domínios** (maior ganho, menor risco)
- Tabela `categorias(id, nome, rotulo, conta_no_total)`. `gastos`, `fatura_itens` e
  `regras_categoria` passam a ter FK para ela. `CATEGORIAS_GASTO` e o filtro de transferência
  deixam de estar fixos no código.
- `CHECK` nos enums pequenos: tipo de exercício, status de mídia e de projeto, `situacao`, `secao`
  e `categoria_origem` da fatura, `prioridade`.
- `CHECK` de formato: `data = date(data)` e `hora GLOB '[0-2][0-9]:[0-5][0-9]'`.
- `NOT NULL` em `gastos.valor`/`categoria` e `exercicios.tipo`. Antes, confirmar que não há nulos.

**N2 · Cartões**
- Tabela `cartoes(id, final, titular, meu INTEGER)`. `fatura_itens.cartao_id` vira FK e `titular`
  sai da tabela.
- A migração preenche a partir dos pares distintos. `meu` vem do `[fatura] cartoes` do toml, que
  passa a ser só o valor inicial.
- Mexe em `faturas/__init__.py` (`importar`, `_conciliar`), `faturas/itau.py` e
  `web/v2.py:_gastos_do_cartao`.

**N3 · Mídias** (a fase arriscada, por causa da sincronização em 3 vias)
- Promover a colunas de `midias` (anuláveis): `autor, diretor, criador, paginas, progresso,
  temporada, episodio, total_temporadas, total_episodios`. `extra` fica só para chaves
  desconhecidas do vault.
- `generos(id, nome)` + `midia_generos(midia_id, genero_id)`. `tags` segue o mesmo modelo, se
  valer a pena.
- Ao migrar, normalizar os nomes de gênero (uma lista de equivalências para revisar à mão).
- **Cuidado:** `entidades.normal()` e `hash_de()` mudam (colunas novas, lista de gêneros
  ordenada). A migração precisa recalcular `vinculos.hash_base` das mídias. Sem isso, todas as
  obras parecerão "alteradas no arquivo" no próximo `cortex atualizar`.
- Ajustar `COLUNAS`/`CAMPOS` (`entidades.py`), `conectores/vault.py`, `vault_notas._extra`,
  `diario.py`, `consultas.py`, `web/v2.py` e `exportar.py`. O JSONL exportado ganha uma versão
  de formato.

**N4 · Links entre notas**
- Tabela `links(nota_id FK ON DELETE CASCADE, alvo TEXT)` com índice em `alvo`, preenchida em
  `indexar`/`notas.py`.
- A consulta de backlinks deixa o `LIKE` e passa a usar igualdade. A coluna JSON `notas.links`
  sai, porque é derivada e pode ser refeita.

Ordem sugerida: **N0 → N1 → N2 → N4 → N3**, deixando a fase arriscada por último.

## O que fica como está (de propósito)

- **`consumos.titulo`/`tipo`**: todos os consumos estão ligados a uma obra e nenhum diverge dela.
  Mesmo assim, `titulo` é o valor como foi escrito no diário e é a chave de pareamento com o
  vault, e `tipo` é necessário quando a obra não existe. Fica, e o `cortex verificar` confere a
  coerência.
- **`notas.fm`, `tipo`, `data`, `status`**: `notas` é um índice do texto que pertence ao vault.
  Copiar os dados ali é cache, não erro de modelagem.
- **`eventos`, `trechos`, FTS e vetores**: camadas derivadas e reconstruíveis.
- **`g_eventos.agenda`, `g_tarefas.lista`**: espelho do Google, com 1 lista e 2 agendas.
  Normalizar não traz ganho.
- **`vinculos`/`mudancas` polimórficos**: FK aqui exigiria uma tabela por entidade. O
  `cortex verificar` cobre.

## Validação (igual à F3/F4)

1. `cortex backup` e commit do vault antes de cada fase.
2. `cortex atualizar --simular --diff` numa cópia do banco: nenhum arquivo do vault pode ser
   reescrito.
3. Comparar as telas (Métricas, Gastos/Cartão, Estante, Pendências) e as saídas do MCP antes e
   depois: os números têm de ser idênticos.
4. `cortex verificar` e `PRAGMA foreign_key_check` sem nenhuma linha.

## Decisões em aberto

1. **Categorias:** tabela com FK (recomendado: permite rótulo e `conta_no_total` sem mexer no
   código) ou só `CHECK`?
2. **`dias.data` única:** o comentário em `db.py` diz que renomear a nota cria o dia novo antes
   de apagar o antigo. Um índice único parcial (`WHERE apagado IS NULL`) exigiria inverter essa
   ordem no conector.
3. **N3:** colunas na própria `midias` (recomendado: a sincronização muda pouco) ou tabelas por
   subtipo (`livros`, `series`)?
