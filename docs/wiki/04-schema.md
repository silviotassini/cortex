# 04 · Schema das notas

O validador confere tudo: `uv run python -m cortex.schema` (sai com código 1 se houver erro).
Rode depois de mexer no vault à mão.

## Diário — `01-Diario/YYYY-MM-DD.md`

```yaml
---
tipo: diario
data: 2026-11-24
sono:
  dormiu: "23:10"        # hora em que foi dormir na noite deste dia
  acordou: "04:30"
  qualidade: 4           # 1–5, só se o Silvio informar
humor: 4                 # 1–5, só se o Silvio informar
exercicio:
  - tipo: natacao        # corrida|natacao|musculacao|pilates|bicicleta|caminhada|outro
    hora: "17:00"
    distancia_km: 0.75
    duracao_min: 30
    obs: tiros
    id: k3p9xa           # posto pelo cortex: identifica o item (não apague nem copie)
gastos:
  - valor: 7.8
    descricao: Lanche
    categoria: alimentacao   # ver lista abaixo
    hora: "09:22"
    id: m7q2rd
leitura:
  - livro: "[[O avesso da pele]]"
    progresso: início do cap. 7
filmes:
  - "[[Herege]]"
series:
  - serie: "[[A Leste do Éden]]"
    episodios: 1         # quantos viu NO DIA
    ate: T1E5            # último episódio visto
---
```

- Só aparecem as métricas registradas naquele dia; dia sem métrica tem só `tipo` e `data`.
- A ordem das chaves é sempre `tipo, data, sono, humor, exercicio, gastos, leitura, filmes, series`.
- Horas sempre entre aspas (`"05:30"`), para o YAML não confundir com número.
- **O banco é o dono destas métricas** (F3): o `cortex.diario` grava no banco e o conector do
  vault escreve aqui. Pode editar à mão no Obsidian: o próximo `cortex atualizar` (timer de 10 min)
  importa a mudança. Item de `exercicio`/`gastos` escrito sem `id` ganha um. Leitura, filmes e
  séries são identificados pelo título (um registro por obra e dia).
- **Categorias de gasto:** `alimentacao, lazer, contas, saude, compras, casa, transporte, educacao,
  transferencia, outros`. Combinado: bar/restaurante/festa = lazer; lanche/mercado = alimentação;
  Pix para pessoa = transferência (não entra no total de gastos).

Corpo da nota (seções fixas): `Resumo do dia`, `Acontecimentos` (linhas `- HH:MM — texto`),
`Evolução`, `Ideias e pendências`, `Referências`.

## Filmes, séries e livros — `06-Entretenimento/{filmes,series,livros}/`

Campos comuns, nesta ordem:

| Campo | Valor |
|---|---|
| `tipo` | `filme` \| `serie` \| `livro` |
| `titulo` | título em português (vem do nome do arquivo; " - " vira ": ") |
| `titulo_original` | |
| `ano` | |
| `genero` | lista em minúsculas: `[drama, suspense]` |
| `status` | `quero` \| `em_andamento` \| `concluido` \| `abandonado` |
| `inicio`, `fim` | datas `YYYY-MM-DD` |
| `nota` | **a sua** nota, 0–10 |
| `nota_critica` | nota da crítica |
| `plataforma` | Netflix, Kindle… |

Campos por tipo:

- **filme:** `diretor`
- **série:** `criador, diretor, temporada, episodio, total_temporadas, total_episodios`
- **livro:** `autor, paginas, progresso`

Estes campos são gravados no banco (o dono, desde a F4) e copiados para a nota; editar à mão no
Obsidian também vale (o próximo `cortex atualizar` importa). Regras automáticas (`cortex.diario` e ações da web): `inicio` só é preenchido na passagem
`quero → em_andamento`; "terminei" marca `concluido` e preenche `fim`; `--ate T1E5` atualiza
`temporada`/`episodio` da série.

## Projetos — `04-Projetos/`

```yaml
---
tipo: projeto
titulo: Cortex
status: ativo          # ideia|ativo|pausado|concluido|descartado
prioridade: alta
inicio: 2026-11-24
prazo:
repo: ~/Documentos/workspace/git/cortex
tags: [projeto]
---
## 📅 Histórico
- [[2026-11-24]] — o que foi feito
## ❓ Em aberto
- …
## Notas
```

A tela Pendências usa a última linha do Histórico: projeto ativo sem registro há 30+ dias aparece lá.

## Templates

`99-Templates/filme.md`, `serie.md`, `livro.md`, `projeto.md` seguem esse schema. O título vem
entre aspas (`titulo: "<% tp.file.title.replace(" - ", ": ") %>"`) porque títulos com ":" quebravam
o YAML.
