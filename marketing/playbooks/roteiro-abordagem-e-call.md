# Playbook de campo — abordagem, call de 15 minutos e vídeo curto

Para quem vende o **Assistente Certo**. Toda frase daqui tem lastro em `marketing/CAPACIDADES.md`
(o número `Cxx` entre colchetes aponta a linha). Trechos com **[DEPENDE DO DIA 2 / D119]** só
podem ser usados depois que o resumo do test-drive estiver publicado (ver `marketing/README.md`);
até lá, use a alternativa indicada logo abaixo de cada um.

**Regras de conversa**

- Fale de situações da imobiliária, não de tecnologia: "cliente às 23h de sábado", "planilha que
  você já tem", "corretor recebe o cliente pronto".
- Nunca diga que o assistente fecha reserva, cobra ou negocia. Isso é do corretor [C10].
- Sobre CRM: "funciona por arquivo ou pelo link do XML que o seu CRM já publica para os portais".
  Não é integração nativa com o CRM [C19]. O XML traz venda e locação anual; casas de temporada
  entram pela planilha [C16].
- Só mande mensagem fria a quem tem WhatsApp comercial público e uma única vez. Respondeu
  "PAUSA" ou pediu para parar: não volte a chamar e anote na sua lista.

---

## 1. Três mensagens de WhatsApp (até 5 linhas cada)

### 1.1 Contato quente / indicação

> Oi, {Nome}! Aqui é {Seu nome}, o {Indicador} me passou seu contato.
> Montei um assistente que responde no WhatsApp da imobiliária 24h, só com o catálogo de vocês, e passa o cliente pronto ao corretor.
> Ele não inventa preço nem disponibilidade: o que falta, ele diz que vai confirmar com o corretor.
> Posso te mandar um link para testar com os seus imóveis, sem mexer no WhatsApp de vocês?

Lastro: [C01] [C02] [C03] [C06] [C08] [C20] [C21].

### 1.2 Abordagem direta com oferta de test-drive pelo XML (ZAP/VivaReal)

> Olá, {Nome}! Vi os anúncios da {Imobiliária} no ZAP/VivaReal.
> Tenho um assistente de WhatsApp que atende 24h usando só o catálogo da imobiliária. Se você topar, eu uso o XML que vocês já mandam para os portais e preparo um teste com os seus imóveis — só puxo os dados com o seu ok.
> O teste roda num link privado: nada passa pelo WhatsApp de vocês.
> Se não fizer sentido agora, é só responder PAUSA que não volto a chamar.

Lastro: [C15] [C16] [C17] [C20] [C21]. Se a imobiliária é só de temporada, troque "uso o XML" por
"preparo o teste a partir da planilha de vocês" [C14] [C16].

### 1.3 Envio do link de test-drive pronto

> {Nome}, o seu teste está pronto: {link do test-drive}
> Abra no celular e escreva como um cliente escreveria ("casa pra 6 no feriado, com piscina").
> O link vale até {validade} e, quando vence, as conversas do teste são apagadas.
> Se quiser, faço uma call de 15 min para olharmos juntos. Se não fizer sentido agora, é só responder PAUSA que não volto a chamar.

Lastro: [C20] [C21] [C22] [C23]. Validade: 4 horas, 3 dias ou 7 dias, escolhida ao criar o link [C22].

---

## 2. Roteiro de call de 15 minutos

**Antes da call:** link de test-drive criado (modo **Apresentação** se você vai compartilhar a
tela; modo **Cliente** se o dono vai testar sozinho) [C20] [C22] [C35]. Celular do dono à mão.

### 0:00–3:00 · Diagnóstico rápido (3 min)

Perguntas, sem apresentar nada ainda:

1. "Quantas mensagens chegam fora do horário, num fim de semana de feriado?"
2. "Quem responde hoje à noite e no domingo? Quanto tempo o cliente espera?"
3. "Onde está o catálogo hoje: planilha, CRM que manda XML para os portais, ou os dois?"
4. "O que mais dá problema: preço errado, casa já ocupada, cliente que some?"

Anote as respostas: elas viram a proposta no último bloco.

### 3:00–9:00 · Teste ao vivo no celular do dono (6 min)

1. Mande o link pelo WhatsApp e peça para ele abrir no próprio celular.
2. Peça que ele escreva um pedido real: datas, número de pessoas, um item ("com piscina").
3. Mostre o cartão do imóvel: valor e datas vêm do catálogo, com o aviso "sujeito à confirmação do
   corretor" [C03] [C04].
4. Peça uma pergunta que o catálogo **não** responde ("aceita cachorro grande?"). Mostre o "vou
   confirmar com o corretor" [C06].
5. Peça para ele pedir desconto ou dizer "quero fechar". Mostre a passagem para o corretor, e
   que, no teste, ninguém da equipe foi chamado [C08] [C09] [C21].

### 9:00–12:00 · Leitura do resumo pós-test-drive (3 min) **[DEPENDE DO DIA 2 / D119]**

- Abra o resumo do teste e leia com ele: o que foi pedido, o que foi respondido, o que foi passado
  ao corretor [C32].
- Pergunta-chave: "Se isso tivesse acontecido às 23h de sábado, quantos desses clientes você teria
  perdido?"

**Alternativa enquanto o D119 não estiver no ar:** volte à conversa do teste com ele e recapitule
em voz alta os três momentos (cartão do imóvel, "vou confirmar com o corretor", passagem). Na
Apresentação, o painel ao lado da conversa mostra o que o assistente anotou [C35].

### 12:00–15:00 · Proposta de piloto e próximos passos (3 min)

1. **Catálogo:** planilha modelo ou XML do CRM; conferência com erros e avisos por linha e
   aprovação dele no painel [C12] [C13] [C14] [C15]. Catálogo grande não é problema [C18].
2. **WhatsApp:** o mesmo número de hoje, pela API oficial, via parceiro oficial [C28].
3. **Segurança na largada:** 2 dias em modo sombra (o assistente grava o que responderia, sem
   enviar) e botão de pausa com efeito imediato [C30] [C11].
4. **Acompanhamento:** painel com contatos fora do horário, passagens e desfechos [C31].
5. Feche com data: "Posso marcar a ativação para {dia}? Preciso só de {planilha/XML} e do contato
   de quem cuida do WhatsApp."

**Objeções comuns**

| Ele diz | Você responde |
|---|---|
| "E se o robô falar besteira?" | "Ele não escolhe imóvel, preço nem data. Isso vem do seu catálogo, num modelo fixo. O que não está no catálogo, ele passa ao corretor." [C03] [C05] [C06] |
| "Funciona com o meu CRM?" | "Por arquivo ou pelo link do XML que o seu CRM já manda para ZAP e VivaReal. Não é integração nativa: cada versão nova passa pela sua aprovação." [C15] [C17] [C19] |
| "Vou perder meu número?" | "Não. É o mesmo número, pela API oficial do WhatsApp. Sua equipe continua atendendo pelo app quando assume." [C28] [C34] |
| "E a LGPD?" | "Cada imobiliária tem o próprio aviso de privacidade, gravado em cada conversa, e nome e telefone não vão para a IA." [C24] [C26] |

---

## 3. Roteiro de gravação de tela (60–90 segundos)

Formato vertical (celular) para WhatsApp e Instagram; sem música alta; legenda em todas as falas.
Use uma imobiliária com catálogo aprovado para o test-drive (D117) e um link em modo **Cliente**.

| Tempo | Tela | Fala / legenda |
|---|---|---|
| 0–5 s | Celular com WhatsApp, 23h | "Sábado, 23h. Um cliente quer casa para o feriado." |
| 5–18 s | Painel: Dados → envio da planilha ou "Importar de Feed XML"; tela de conferência com avisos | "O catálogo vem da planilha ou do XML que o seu CRM já manda para os portais. Você confere e aprova." [C12] [C13] [C15] |
| 18–45 s | Celular no link do test-drive: pedido com datas, pessoas e "com piscina"; cartões com imóveis do catálogo | "O assistente filtra no seu catálogo. Valor e datas saem do catálogo, sempre sujeitos à confirmação do corretor." [C03] [C04] |
| 45–58 s | Cliente pede desconto ou diz "quero fechar"; aviso de passagem na tela | "Negociou ou quis fechar? Vai para o corretor de plantão, com o resumo pronto." [C08] [C09] |
| 58–75 s | Resumo pós-test-drive **[DEPENDE DO DIA 2 / D119]** | "No fim, você recebe um resumo objetivo do teste." [C32] |
| 75–90 s | Tela final: logo + "Testar com meu catálogo" | "Quer ver com os seus imóveis? Mande a planilha ou o XML e receba o link do teste." [C20] |

**Versão de 60 s enquanto o D119 não estiver no ar:** corte o bloco 58–75 s e estenda a passagem
ao corretor até 60 s, mostrando que, no teste, ninguém da equipe é chamado [C21].
