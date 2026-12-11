# Especificação do app da imobiliária

Complementa `docs/SPEC.md` (fonte da verdade do produto). Tudo aqui respeita as regras
inegociáveis do `CLAUDE.md`: o app **não decide fatos** (preço, data, disponibilidade vêm do
servidor), não monta fichas, não manda dados pessoais para logs e só fala com o cliente pelos
canais oficiais, através do servidor.

## 1. Quem usa

| Papel | Origem | Pode usar o app |
|---|---|---|
| `gestor` | `tenant_member.role` | sim |
| `corretor` | `tenant_member.role` | sim |
| operador (suporte) | `user.is_operator` | **não** — painel web |
| hóspede | — | não (WhatsApp, Telegram, chat do site) |

## 2. Matriz de permissões (aplicada no servidor)

| Ação | Gestor | Corretor | Fora de serviço |
|---|---|---|---|
| Ver passagens abertas | ✔ | ✔ | leitura |
| Ver passagens assumidas por outros | ✔ | — | leitura |
| Assumir passagem aberta | ✔ | ✔ | — |
| Responder / template / ficha | ✔ (assumida) | só as dele | — |
| Ver contato do cliente | ✔ | só as dele (D071) | leitura |
| Desfecho, devolver para a IA | ✔ | só as dele | — |
| Reatribuir | ✔ | — | — |
| Agenda | todas | as dele | leitura |
| Confirmar / pedir outro horário de visita | ✔ | as dele | — |
| Catálogo, ficha, calendário | ✔ | ✔ | leitura |
| Bloquear / remover bloqueio / datas conferidas | ✔ | — | — |
| Resultados | imobiliária + equipe | os próprios | leitura |
| Equipe, convites, encerrar sessões, remover | ✔ | — | — |
| Plantão dos outros | ✔ | — | — |
| Minha disponibilidade | ✔ | ✔ | — |
| Pausar assistente, horário dos corretores | ✔ | — | — |
| Canais (saúde) | ✔ | — | leitura |
| Planilha, privacidade, implantação, conectar canais | painel web | — | — |

Fora de serviço = `tenant.status` em `suspended` ou `archived` (`lifecycle.OUT_OF_SERVICE`).
Em `onboarding` e `shadow`, tudo funciona menos o envio ao cliente.

## 3. Telas

| Rota | Tela | Notas |
|---|---|---|
| `/entrar`, `/entrar/codigo`, `/entrar/imobiliaria` | login em 3 passos | demonstração: atalhos de contas |
| `/bloqueado?de=` | PIN | volta para `de` (só caminhos internos) |
| `/passagens` (`?c=<conversa>`) | lista com abas e contadores; tela larga ≥ 960 px divide lista/conversa | |
| `/conversa/:id` | conversa em tela cheia (celular) | deep link do push |
| `/agenda` | visitas hoje / 7 dias; gestor: minhas / todas | |
| `/imoveis`, `/imoveis/:code` | busca, filtros, ficha, calendário, bloqueios | |
| `/resultados` | KPIs e ranking | |
| `/mais` (+ `/equipe`, `/assistente`, `/canais`, `/seguranca`) | perfil, plantão, gestão, PIN, sair | corretor é mandado de volta a `/mais` nas rotas de gestão |

Navegação: barra inferior abaixo de 768 px, trilho lateral (navy) a partir de 768 px.
Faixas no topo: imobiliária fora de serviço (vermelha), assistente pausado (âmbar), canal com
problema (âmbar).

## 4. Regras do app

- **Conversa:** lista invertida, divisores de dia ("Hoje", "Ontem", "terça, 08/12"), quem
  falou (cliente, Assistente IA, nome do corretor, sistema), status de entrega, falha com o
  motivo, mensagem enviada pelo app do WhatsApp Business identificada.
- **Envio:** mensagem aparece na hora como "Enviando…"; se falhar, fica com "Tentar de novo" e
  "Descartar"; o `client_id` garante que a repetição não duplica.
- **Janela de 24 h (WhatsApp):** aviso com o tempo restante (âmbar nas últimas 2 h); fechada,
  o campo vira "Enviar mensagem aprovada (template)".
- **Valores** sempre vêm prontos do servidor (`estimate_label`, `price_label`, `ficha_lines`) e
  sempre com "sujeito à confirmação do corretor".
- **Datas:** calendário mês a mês, saída livre (fim exclusivo), origem do bloqueio (planilha,
  iCal, painel). Datas não conferidas há mais de 24 h: aviso e, para o gestor, "Datas
  conferidas".
- **Tempo real:** SSE; nova passagem mostra aviso com "Abrir" e sobe o contador; mensagem nova
  atualiza a conversa aberta; sessão revogada leva ao login com explicação.
- **Erros:** sempre a mensagem do servidor; sem rede: "Sem conexão com o servidor. Confira a
  internet e tente de novo." com botão de tentar de novo.

## 5. Paleta Farol (D096)

Valores iguais a `app/web/static/painel.css`, em `lib/core/theme/farol.dart`:

| Token | Claro | Uso |
|---|---|---|
| `fundo` | `#F6F4EF` | fundo |
| `superficie` | `#FFFFFF` | cartões |
| `texto` / `suave` | `#161D2B` / `#545B68` | texto |
| `acento` | `#22304A` | navy de estrutura, botões |
| `marca` | `#BD4E1C` | terracota só na marca |
| `lateralFundo` | `#131B2C` | trilho lateral |
| `ok` / `alerta` / `erro` | `#2C6A4A` / `#8A5A00` / `#B4233F` | estados |

O tema escuro segue os valores escuros do painel. Espaçamentos `Esp.e1…e6` (4–32 px).

## 6. Segurança e LGPD no aparelho

- Access token só em memória; refresh token no Keychain (iOS/macOS) / Keystore (Android).
- Nada de conversa, nome ou telefone de cliente em disco ou em logs (`scrubPii`).
- PIN opcional (4–6 números, hash com sal), pede depois de 1 min fora do app; 5 erros
  encerram a sessão.
- Sair: revoga a sessão no servidor e remove o token de push do aparelho.
- Push e SSE levam só ids.
