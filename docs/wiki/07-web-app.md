# 07 · Web app

Endereço: **http://127.0.0.1:8765** (no PC) · **https://pop-os.tail81cce4.ts.net** (celular, via Tailscale).
Roda como `cortex-web.service` (systemd `--user`). Tema claro/escuro segue o sistema.

## Telas

| Tela | Rota | O que mostra |
|---|---|---|
| Hoje | `/` | agenda de hoje e amanhã; tarefas (atrasadas, hoje, 7 dias) com caixinha para concluir; diário do dia com chips de métricas; obras em andamento com botões; projetos ativos; "Neste dia" (1 semana, 1 mês, 1 ano atrás) |
| Linha do tempo | `/linha` | diário, obras começadas/terminadas, agenda e tarefas concluídas, dia a dia; filtros por tipo; "carregar mais" busca 2 semanas anteriores |
| Estante | `/estante` | filmes, séries e livros em cartões por status; filtros por tipo e status |
| Métricas | `/metricas?p=30\|90\|mes\|tudo` | treinos, gastos, média de acordar, episódios; treinos por semana (colunas por modalidade); gastos por categoria (sem transferências); hora de acordar; séries, leitura e filmes do período. Cada gráfico tem "Ver tabela" e dica ao passar o mouse/tocar |
| Treinos | `/metricas/treinos?p=…[&semana=2026-W47]` | aberta pelo card Treinos (período todo) ou por uma coluna do gráfico (só aquela semana): treinos com dia, hora, modalidade, distância, duração, obs e resumo por modalidade; o dia leva à nota do diário |
| Gastos | `/metricas/gastos?p=…[&cat=lazer]` | aberta pelo card Gastos (tudo) ou por uma barra de categoria (só ela): total por categoria (sem transferências; cada linha filtra) e os lançamentos, transferências marcadas à parte (`cat=transferencia`) |
| Pendências | `/pendencias` | tarefas atrasadas e sem data; métricas que parecem faltar (30 dias); obras paradas há 21+ dias; terminadas sem nota; dias sem diário (14 dias); projetos ativos sem registro há 30+ dias |
| Busca | `/busca?q=` | resultados enquanto digita (tecla `/` foca a busca); botão **Perguntar ao GLM** responde a pergunta com base nos 8 melhores trechos, com citações [n] que levam às notas (`/perguntar?q=` abre direto) |
| Nota | `/nota/<caminho>` | markdown renderizado, wikilinks clicáveis, propriedades, "Citada em", link "abrir no Obsidian" |
| Atalho | `/ir?q=Herege` | abre a nota se o nome bater; senão busca |

O número vermelho na aba Pendências conta só tarefas atrasadas + métricas faltando nos últimos 7 dias.

## Ações (escrevem dados)

| Onde | Ação | O que acontece |
|---|---|---|
| Tarefas (Hoje, Pendências) | caixinha | conclui no **Google Tarefas**; clicar de novo reabre |
| Série em andamento | **+1 ep** | `cortex.diario serie … --ate TxE(y+1) --episodios N+1`: grava no diário de hoje e na nota da série |
| Livro em andamento | campo + **ok** | grava progresso ("120" vira "120/páginas" se a nota tiver `paginas`; ou "45%") |
| Qualquer obra | **terminei** | pede confirmação; marca `concluido`, `fim` = hoje e registra no diário |

Depois de cada ação o índice é atualizado na hora.

## Celular

- Barra de abas embaixo (Hoje, Linha, Estante, Métricas, Pendências); busca no topo.
- Instalável: no navegador, "Adicionar à tela inicial" (manifesto + ícones).
- Acesso pela rede **Tailscale** (só seus aparelhos): app Tailscale no celular, mesma conta,
  e no PC `sudo tailscale set --operator=$USER` (uma vez) + `deploy/celular.sh`.
  Se o HTTPS falhar, ative "HTTPS Certificates" no painel do Tailscale (DNS).

## Segurança

- Servidor escuta só em `127.0.0.1`; o Tailscale faz o proxy dentro da sua rede privada.
- Ações `POST` exigem o cabeçalho `HX-Request` (que outro site não consegue mandar sem CORS) e
  `Origin` igual ao `Host`; o resto recebe 403.
- `/nota/...` só abre caminhos que estão no índice (sem acesso a arquivos arbitrários).
- O banco tem permissão 600. Observação: notas de tarefas do Google (ex.: senhas/PIN anotados)
  também ficam copiadas no índice local.

## Detalhes técnicos

- Gráficos são HTML/CSS + uma linha SVG (texto sempre no tamanho real, no celular também).
  Cores validadas para daltonismo (azul, laranja, verde-água), claro e escuro.
- CSS/JS com `?v=<versão>`: muda a cada alteração, então o navegador nunca usa versão velha.
- Para recarregar à força: Ctrl+Shift+R (PC) ou puxar a página para baixo (celular).

No celular, o 1º toque numa coluna/barra do gráfico mostra a dica e o 2º abre a lista.
