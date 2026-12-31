# Robô Drop Certo

Automação de ofertas de afiliado (tecnologia, informática e peças de PC) para o **Drop Certo**:
canal do Telegram [@DropCerto22](https://t.me/DropCerto22), Instagram **@certodrop**, TikTok **@certo.drop**
e o site **dropcerto.tech**.

Você manda um link (ou deixa a fila automática escolher) e o robô faz o resto: lê o produto, monta arte e
vídeo com narração, escreve a legenda com #publi e publica em todos os canais, nos melhores horários.

**Custo: R$ 0** — GitHub Actions, Telegram, Supabase (plano grátis), Netlify, Gemini (nível gratuito),
voz Kokoro (roda no próprio robô), APIs oficiais da Shopee e do Mercado Livre, Zernio para Instagram/TikTok.

---

## 1. Como funciona

```
Telegram (você) ──► Supabase (função telegram-robo, modo instantâneo) ──► GitHub Actions (robo.yml)
                                                                            │
          ┌────────────────────────┬──────────────────────┬─────────────────┼──────────────────┐
          ▼                        ▼                      ▼                 ▼                  ▼
   Canal do Telegram         Site (Supabase +       Instagram Reels    TikTok (Zernio)    Relatórios e
   (link rastreado r.html)   Netlify)               + Story (Zernio)                      alertas no bot
```

- **robo.yml** roda a cada 5 min (cron do GitHub + cron-job.org) e na hora em que você manda mensagem (modo instantâneo).
  Um passo rápido confere se há algo a fazer (mensagem, fila, relatório, conferência, quadro, top do dia…)
  antes de instalar tudo.
- **site.yml** publica a pasta `site/` na Netlify sempre que ela muda.
- Estado (fila, histórico, tokens, horários) fica na tabela `config` do Supabase.

- **Zernio (Instagram e TikTok):** o robô fala a v1 e a v2 da API; em uso fica a v1 até você mandar `/zernio v2` no bot.
  `/zernio testar` confere a v2 sem publicar e `/zernio v1` volta na hora. A v1 recebe correções até 07/03/2027.

## 2. Lojas

| Loja | Leitura do produto | Link de afiliado | Sugestões |
|---|---|---|---|
| **Shopee** | API oficial de afiliados (sem print) | gerado pela API (`generateShortLink`) | `/shopee`, 10h, fila automática |
| **Mercado Livre** | API oficial (produtos de catálogo) | meli.la seu ou link com `matt_word`/`matt_tool` | `/ofertas_ml`, fila automática |
| **Amazon** | print (Gemini lê nome e preço e recorta o produto) | tag `certodrop-20` colocada sozinha | `/ofertas_amazon` (Promobit) |
| **Awin** (Casas Bahia, KaBuM!…) | feed de produtos da loja (nome, preço, foto) ou página/print | gerado pela API da Awin (Link Builder) ou já vem no feed; só lojas que aceitaram você | `/awin_ofertas`, `/casasbahia`, `/awin_cupons`, fila automática (3) |
| **Terabyte** | print (o site bloqueia robôs) ou `preco:` | código de parceira `?p=` colocado sozinho (`TERABYTE_PARCEIRO`) | — |
| **TikTok Shop** | nome e foto da página; preço por print ou `preco:` | o link que você compartilha | — |

## 3. O que roda sozinho

| Quando | O quê |
|---|---|
| 10h–23h | Fila: 1 post a cada 30 min; no pico (11h30–13h30 e 19h–23h) a cada 20 min |
| Cada post | Canal no formato compacto (foto do produto, nome, preço, cupom, link limpo); arte + vídeo (4 modelos em rodízio) + legenda → Reels (máx. 6/dia, 1 h de intervalo) e TikTok (máx. 5/dia, 1h30 de intervalo) |
| Fila acabou | Fila automática: 3 Shopee + 3 KaBuM na hora; com o ajudante em uso, mais 3 Mercado Livre (meli.la), 3 Terabyte e 3 Amazon quando ele devolver; **só marcas conhecidas**, prioridade para peças de PC, para o que está no menor preço em 30 dias e para o que o público mais clica |
| Cada oferta | **Nota de 0 a 100** (desconto real pelo histórico, marca, nota e vendas na loja, comissão, peça de PC, cupom). Da fila automática, nota abaixo de 45 vai só para o site; no pico sai primeiro a de maior nota |
| Cada oferta | **Desconto falso**: se o "de R$" nunca apareceu no histórico de 30 dias, o post sai sem "de R$" e sem "% OFF" (CDC art. 37) |
| 18h | **"🔁 Ainda vale!"**: reposta no canal 1 oferta que teve clique e continua com o mesmo preço (Shopee/ML, conferido pela API) |
| Toda busca/conferência | Histórico de preços próprio (60 dias): "📉 Menor preço em 30 dias" e alerta de **possível erro de preço** (≥ 50% abaixo da mediana) no bot com `/add B1` |
| Horário marcado | Cupons agendados (`hora: 00:00`) saem no canal sozinhos |
| 6h | Conferência de preços (APIs/página), ofertas esgotadas saem do site (2 conferências seguidas), checagem de saúde das conexões |
| a partir das 10h | Avisos de "baixou o preço" no canal (≥ 10%, ML e Shopee) |
| 10h | Sugestões do dia (Promobit + Shopee) |
| Todo dia 11h → 12h e 19h → 20h | Vídeo "Top 5", alternando "custo-benefício" e "mais bem avaliados" (prévia uma hora antes, `/cancelar_top`; publica no Reels, Story, TikTok e canal). `TOP_POR_DIA=1` deixa só o das 20h |
| 21h | Top 5 do dia no canal |
| Segunda 9h | Relatório da semana (posts, cliques do canal e do site) |
| Qualquer erro | Alerta imediato no bot (no máx. 1 por problema a cada 6 h) |

## 4. Comandos do bot

| Comando | Para quê |
|---|---|
| link (ou vários, um por linha) | posta na hora (1 link) ou põe na fila (vários) |
| print + link na legenda | Amazon / TikTok Shop: lê preço e recorta o produto |
| `preco:` `de:` `nome:` `cupom:` `alerta: bug` | linhas embaixo do link para completar/corrigir (`alerta: bug` = post "⚠️ POSSÍVEL ERRO DE PREÇO") |
| post copiado/encaminhado de outro canal | pega link, nome, preço e cupom; troca o link pelo SEU (Amazon, ML, Shopee, KaBuM/Awin, Terabyte, encurtadores tipo aoferta.net); ignora links de Prime/grupos; vários posts = fila |
| `/fila` `/agora` `/limpar` `/intervalo` | fila de posts |
| `/ofertas` `/shopee` `/ofertas_ml` `/ofertas_amazon` `/ofertas_pc` | sugestões (com bloco de links para copiar) |
| `/add S1 M3` · `/add todos` | põe na fila itens da última sugestão |
| `/custo fone com dongle até 300` | vídeo Top 5 de custo-benefício (ficha técnica + preço + nota, IA grátis) |
| `/video_top fone bluetooth até 100` · `/cancelar_top` | vídeo "Top 5" na hora · cancela o próximo Top 5 do dia |
| `/tema mouse sem fio até 120` · `/temas` | põe um tema na fila do Top 5 (usada antes do rodízio fixo) · mostra a fila e as visualizações dos últimos Top 5 |
| `/quero` · `/quero testar` · `/quero desligar` | teste do "Comente QUERO" no Top 5 do Instagram: quem comenta recebe os links no direct (Zernio). Nasce desligado; o teste dura 7 dias, com um Top 5 por dia com QUERO e o outro sem, e o link no canal e na bio continua nos dois |
| áudio + `/musica` · `/musicas` · `/tirar_musica N` | biblioteca de músicas de fundo (Pixabay, sem Content ID) |
| `/cupom CODIGO descrição` + `loja:` `validade:` passos `1.` `2.` `hora: 00:00` | post de cupom com passo a passo, na hora ou agendado · `/cupons` · `/cancelar_cupom CODIGO` |
| `/regras` | publica e fixa as regras do canal |

**De onde vêm as vendas:** links da Shopee saem marcados por rede (`canal`, `site`, `bot`, `aindavale`);
o relatório de segunda mostra os pedidos e a comissão da Shopee por origem (API de conversões).
No site, o clique registra se a pessoa veio do Instagram, TikTok ou Telegram (link da bio com
`?origem=insta` / `?origem=tiktok`, ou automático pelo endereço de origem) — só o nome da rede.
| `/site link` + `preco:` | só no site, sem postar de novo |
| `/relatorio [dias]` `/conferir` | relatório e conferência na hora |
| `/ml` `/instagram` `/tiktok` `/voz` `/instantaneo` | conferir ligações |

**Quadro de ofertas:** `dropcerto.tech/quadro.html` (login do admin) — imagem em cima, link embaixo,
"+" para mais quadros; o robô importa para a fila em até 10 min.

## 4.1 Ajudante do PC (meli.la de verdade)

O Mercado Livre só gera o meli.la para quem está logada, então o robô do GitHub não consegue sozinho.
A pasta `ajudante/` tem um programa para Windows + Edge que roda no computador da dona, com o login
feito por ela, e gera o meli.la dos produtos que o robô pedir (tabela `ajudante_pedidos`).

- **Jeito recomendado: extensão** (`ajudante/extensao/`) no navegador normal da dona, já logado no ML:
  `edge://extensions` → Modo do desenvolvedor → "Carregar sem compactação" → pasta `extensao` → clicar no
  ícone e colar a senha do ajudante. Gera pelo "Gerador de links" de afiliados (plano B: botão Compartilhar).
- A extensão também lê as **páginas de cupons** da Terabyte e do Mercado Livre 1x por dia (9h) e o robô manda
  para a dona só os cupons novos; `/cupons_lojas` pede na hora. O robô não divulga sozinho (CDC art. 37):
  a dona confere e usa `/cupom`. Precisa da extensão v1.2.0 ou mais nova.
- A extensão também faz **buscas** nas lojas que bloqueiam o robô: `/terabyte ssd 1tb` e
  `/amazon_busca monitor até 900` → lista com códigos T1…/Z1… → `/add T1 Z2` (já com o seu código/tag).
  Risco: leitura automática do site pode ir contra as regras de afiliado (Amazon é a mais rígida).
- Alternativa (programa com navegador separado; o ML pode recusar o login nele): rodar `supabase/ajudante.sql` no Supabase (mostra a senha do ajudante) → baixar a pasta
  `ajudante/` → `1 - Instalar.bat` → colar a senha em `senha.txt` → `2 - Fazer login.bat` →
  `3 - Ligar ajudante.bat`.
- O robô pede links em dois casos: link do ML de outro canal/sem afiliado que você manda, e 3 ofertas
  do ML quando a fila acaba (`FILA_AUTO_ML_AJUDANTE`). Quando o ajudante devolve, a oferta entra na fila.
- PC desligado = pedidos esperam (48 h). Login caiu = o robô avisa no Telegram.
- Risco: automação na conta de afiliado pode ir contra as regras do Mercado Livre (decisão da dona).

## 4.2 Canais-fonte (ofertas de outros canais, com o link da dona)

`/canal_add @nome` cadastra um canal PÚBLICO de ofertas do Telegram. A cada 20 min (8h–23h) o robô lê a
página pública `t.me/s/nome` (sem conta), pega dos posts novos só produto, preço, cupom e link, filtra
(tecnologia/marca conhecida, loja em que ela é afiliada, sem repetir, máx. `CANAIS_MAX_DIA`=12 por dia,
fila até `CANAIS_FILA_MAX`=12) e põe na fila; o link é trocado pelo dela (ML via ajudante). Posts só de cupom
viram aviso para ela divulgar com `/cupom`. Texto, arte e vídeo são sempre os do robô.

## 5. Configuração

**Secrets (GitHub → Settings → Secrets and variables → Actions):**
`TELEGRAM_TOKEN`, `ADMIN_CHAT_ID`, `CANAL_ID`, `GEMINI_API_KEY`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`,
`ZERNIO_API_KEY`, `AWIN_TOKEN`, `AWIN_FEED_KEY`, `SHOPEE_APP_ID`, `SHOPEE_APP_SECRET`, `ML_CLIENT_ID`, `ML_CLIENT_SECRET`,
`NETLIFY_AUTH_TOKEN`, `MAKE_WEBHOOK_URL` (reserva do Instagram, opcional).

**Variáveis opcionais (aba Variables)** — todas têm padrão:

| Variável | Padrão | Para quê |
|---|---|---|
| `INSTAGRAM_MAX_DIA` / `INSTAGRAM_SO_PICO` / `INSTAGRAM_INTERVALO_H` | 6 / false / 1 | limite de Reels |
| `TIKTOK_MAX_DIA` / `TIKTOK_SO_PICO` / `TIKTOK_INTERVALO_H` | 5 / false / 1.5 | limite do TikTok |
| `HORARIOS_PICO` | 11:30-13:30,19:00-23:00 | horários de pico |
| `FILA_AUTOMATICA` / `FILA_AUTO_SHOPEE` / `FILA_AUTO_AWIN` | true / 3 / 3 | fila automática (Shopee + KaBuM; Mercado Livre fica de fora) |
| `PALAVRAS_PC` / `PALAVRAS_SHOPEE` / `PALAVRAS_ML` | peças de PC + periféricos | o que buscar |
| `QUEDA_MINIMA` / `AVISAR_QUEDAS` | 10 / true | aviso de queda de preço |
| `NOTA_MINIMA` | 45 | nota mínima para oferta da fila automática ir às redes |
| `MARCAR_ORIGEM_SHOPEE` | true | links da Shopee marcados por rede |
| `AINDA_VALE` | true | repost "Ainda vale!" das 18h |
| `TOP_DO_DIA` / `RASTREAR_CLIQUES` | true / true | top das 21h e cliques do canal |
| `AMAZON_TAG` | certodrop-20 | sua tag da Amazon |
| `ML_MATT_WORD` / `ML_MATT_TOOL` | seus códigos | link de afiliada do ML |
| `VOZ_KOKORO` / `VELOCIDADE_VOZ` / `VARIAR_VOZ` | pm_santa / 1.1 / true | narração (com VARIAR_VOZ cada modelo usa uma voz: Santa, Dora, Alex) |
| `VIDEO_TOP` | true | vídeos Top 5 diários |
| `CAPA_PRODUTO` | true | o vídeo começa numa capa com o produto grande, o preço e o mascote pequeno no canto (`false` volta à abertura só com o mascote) |
| `TOP_POR_DIA` | 2 | quantos Top 5 por dia: 2 (12h e 20h) ou 1 (só 20h) |
| `TOP5_MERCADO_LIVRE` | true | Top 5 com os mais vendidos do Mercado Livre quando o ajudante está ligado (ele gera os meli.la); a Shopee fica de reserva |
| `TOP5_ML_SEM_PRECO` | true | o Mercado Livre não libera o preço pela API: o Top 5 dele sai sem preço ("preço de hoje no link") e sem "até R$ X"; `false` volta a exigir preço (na prática, sai a Shopee) |
| `TOP5_OUTRAS_LOJAS` | true | no Top 5 de produtos escolhidos, mostra o menor preço visto do mesmo modelo na Shopee e nas lojas da Awin (KaBuM); o Mercado Livre continua como link principal |
| `TOP5_AMAZON` | true | no Top 5 de produtos escolhidos, o ajudante busca cada modelo na Amazon (página de busca, no navegador do servidor) e o preço entra na comparação; `false` desliga |
| `MUSICA_FUNDO` / `VOLUME_MUSICA` | true / 0.12 | música da biblioteca por baixo da narração |

**Supabase:** tabelas `produtos` (site), `config` (estado do robô), `cliques` (só inserção pública);
bucket `produtos` (fotos, quadro); função `telegram-robo` (modo instantâneo, Verify JWT desligado,
segredo `GITHUB_TOKEN_ROBO`).

## 6. Regras que o robô segue (legislação brasileira)

- Post do canal: "(ANÚNCIO) #publi · link de afiliado" e "Preço visto em dd/mm hh:mm, pode mudar".
- "📉 Menor preço em 30 dias" só com 7 dias ou mais de histórico próprio (nunca inventado).

- Todo post leva **#publi** e o aviso de link de afiliado (CONAR, CDC art. 36); na tela dos vídeos fica só o "#publi", e o resto vai na legenda; na Amazon também
  "Como Associado da Amazon, eu ganho com compras qualificadas.".
- Preço com data/hora; site esconde o preço da Amazon após 24 h; "de R$" só quando é verdade e é apagado
  quando deixa de ser; ofertas esgotadas saem do site (CDC art. 37).
- Cupom só entra quando você escreve, com regras e validade.
- Nenhuma foto é "inventada" por IA: o recorte usa a foto real do anúncio.
- Cliques são contados sem nenhum dado do visitante (LGPD).
- Chaves só nos Secrets do GitHub / Supabase — nunca no site nem no código.

## 7. Arquivos

`main.py` (comandos e fluxo do post) · `robo/` (um módulo por assunto: `fila`, `sugestoes`, `reabastecer`,
`shopee`, `mercadolivre`, `amazon`, `verificador`, `quedas`, `top`, `alertas`, `rastreio`, `relatorio`,
`arte`, `video`, `recorte`, `legenda`, `instagram`, `tiktok`, `zernio`, `quadro`…) · `site/` (vitrine,
admin, quadro, `r.html` dos cliques, `ml.html` da autorização) · `supabase/functions/telegram-robo` · `supabase/functions/gift-aviso`.


### Canais-fonte: ritmo (13/11/2026)

Leitura a cada 10 min (`CANAIS_MINUTOS`), até 30 ofertas por dia (`CANAIS_MAX_DIA`), fila até 20 (`CANAIS_FILA_MAX`). O mesmo produto pode voltar depois de 6 h (`CANAIS_REPETIR_HORAS`), nunca enquanto ainda está na fila.


### Ajudante sem deixar o PC ligado o dia todo (19/11/2026)

`ajudante/acordar/instalar_acordar.bat` (executar como administrador) cria tarefas agendadas que ACORDAM o PC da suspensão em horários marcados (padrão 9h, 13h, 18h, 21h) e abrem o Edge; a extensão atende os pedidos pendentes (guardados por 48 h) e o PC volta a dormir pelo tempo de suspensão do Windows. `remover_acordar.bat` desfaz. Não funciona com o PC desligado nem hibernado em alguns modelos.


### Vigia de gift cards (22/12/2026, uso pessoal, extensão 1.6.0 ou mais nova)

Fora das ofertas: a extensão deixa um canal do WhatsApp aberto no WhatsApp Web, lê o código que vem na foto e avisa a dona no Telegram na hora. Não passa pelo GitHub Actions, que demoraria minutos. Vem desligado; liga em "Vigia de gift cards", na janelinha da extensão.

- Precisa da função `supabase/functions/gift-aviso` publicada com "Verify JWT" desligado (quem confere é a senha do ajudante) e com os segredos `TELEGRAM_TOKEN` e `GEMINI_API_KEY` nas Edge Functions do Supabase.
- A conta do WhatsApp do servidor precisa seguir o canal. Quando o robô publica no seu canal, a aba volta sozinha ao canal vigiado e recupera o que saiu nesse intervalo.
- O aviso serve para gift card de qualquer loja; o botão leva à página oficial das conhecidas. O resgate automático existe para Epic e Xbox, cada um com a sua chave (extensão 1.7.0).
- Para o aviso ir a um grupo do Telegram: pôr o bot no grupo e gravar o ID em `config`, chave `gift_chat_id`. Se o grupo falhar, vai para a dona.
- **Resgate automático** (chave separada): uma tentativa por código em `epicgames.com/redeem` ou `xbox.com/redeem`, na conta logada no servidor, e o resultado vai no Telegram. Se o site da Epic cair no meio (erro 500, visto em 28/12/2026), tenta o mesmo código no máximo mais duas vezes (extensão 1.7.2). Para e avisa se aparecer verificação anti-robô, login, aceite de termos, vínculo de outra conta, assinatura ou cobrança.
- Risco: os termos da Epic proíbem robôs e ela pode suspender a conta; a Microsoft pode encerrar a conta inteira (e-mail, arquivos, jogos e saldo) por violação do contrato (decisão da dona).
- O código nunca é gravado nos registros nem no banco do Supabase; os já tentados ficam só no navegador do servidor.
