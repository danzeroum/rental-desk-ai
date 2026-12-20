# Roteiro de demo presencial: da placa na rua ao corretor

Para a visita ao gestor de uma imobiliária, com o celular na mão e duas folhas A4 impressas.
Catálogo **fictício** (Imobiliária Maré Alta, MA-101, MA-102); nenhum dado real. Cada promessa
falada tem lastro em `marketing/CAPACIDADES.md` (código entre colchetes). Se a pergunta sair do
que está ali, a resposta é "isso o produto não faz hoje".

## Antes de sair

- [ ] Imprimir `marketing/demo/placa-mare-alta-exemplo.pdf` e `marketing/demo/ficha-mare-alta-exemplo.pdf`
      (A4, retrato, "tamanho real"). Para gerar de novo: `make marketing-demo-presencial`.
- [ ] Ambiente de demonstração no ar com o catálogo fictício (`make marketing-media` sobe o
      descartável; em produção, use o tenant de demonstração do operador), com as migrações 0029
      e 0030 aplicadas e `DECISION_LEDGER_ENABLED=true`.
- [ ] O QR das folhas de exemplo aponta para o marcador `SEU-SUBDOMINIO.example.com`: para o QR
      funcionar na visita, gere a placa pelo painel do ambiente de demonstração (`/painel/imoveis`
      → MA-101 → "Placa A4") e imprima essa.
- [ ] Celular com WhatsApp e o test-drive aberto em modo Apresentação [C20, C35].
- [ ] Nada de dado de cliente real na tela, nem na aba ao lado.

## 60 segundos: do papel ao WhatsApp

| Tempo | Você faz | Você diz |
|---|---|---|
| 0–10 s | Põe a placa A4 na mesa. | "Esta é a placa que o senhor já coloca no imóvel. A diferença é o QR." |
| 10–25 s | Escaneia o QR com o celular do gestor. | "Abre uma página leve do imóvel: bairro, valores da ficha aprovada, atributos. Sem endereço exato, sem cadastro, sem formulário." [C46, C37] |
| 25–40 s | Toca em "Consultar ou enviar proposta no WhatsApp". | "Cai no WhatsApp da imobiliária já com o código do imóvel. Quem atende é o assistente, a qualquer hora." [C01, C28] |
| 40–55 s | Digita "Ofereço 1.400 de diária". | "Repare: ele não negocia. Anota a proposta, diz que não tem autonomia sobre valores e passa para o corretor." [C48, C09] |
| 55–60 s | Mostra `/painel/propostas` no notebook. | "A proposta está aqui, com o valor que o cliente citou, marcada como intenção não vinculante. O corretor liga e marca como retornado." [C48] |

## 10 minutos: a conversa completa

1. **A dor (1 min).** Pergunte: "Quantos contatos chegam à noite e no fim de semana?" Mostre a
   página Atividade do Atendimento se o ambiente tiver dados [C43].
2. **Só o catálogo aprovado (1 min).** Abra a ficha A4. "Tudo o que aparece aqui saiu da planilha
   que o senhor aprova. A IA não inventa preço nem disponibilidade." [C02, C03, C12]
3. **A placa e o link curto (2 min).** Escaneie a placa. Mostre que, se o imóvel sair do
   catálogo, o mesmo QR mostra opções parecidas em vez de uma página quebrada [C46]. Diga que o
   link não guarda dado pessoal de quem abriu.
4. **O kit de divulgação (2 min).** No painel, "Divulgar imóveis" → MA-101: post para grupos,
   status curto, chamada para portal sem link e link da bio [C47]. Copie o status curto e mostre
   o aviso "sujeito à confirmação do corretor" ao lado do valor [C04].
5. **O lance (2 min).** No WhatsApp: "Pago 1.300 à vista se fechar hoje". Mostre a resposta fixa
   e a ficha na fila; marque como retornado e mostre a data e o nome [C48]. Fora do horário, a
   resposta muda para "o corretor retorna assim que o expediente abrir".
6. **Os números (1 min).** Atividade: propostas pendentes × retornadas e visitas/cliques por
   origem (placa, redes, ficha, bio, portal com link, direto) [C49].
7. **Fechamento (1 min).** "O próximo passo é um test-drive com os seus imóveis, por link
   privado, sem tocar no seu WhatsApp oficial." [C20, C21]

## Perguntas difíceis

| Pergunta | Resposta |
|---|---|
| "Ele negocia por mim?" | Não. Ele anota a proposta e passa ao corretor; não aceita, não recusa e não comenta valor [C48, C10]. |
| "Sei quantos contatos vieram da OLX/ZAP?" | Só o que vem por link com origem. Quem liga ou chama pelo número do anúncio não tem atribuição automática [C49]. |
| "Mostra o endereço da casa?" | Não. Bairro e atributos; o endereço exato fica com a equipe [C37]. |
| "E se eu tirar o imóvel do ar?" | O QR continua funcionando e mostra imóveis parecidos com o WhatsApp [C46]. |
| "Manda mensagem para quem escaneou?" | Não. Abrir o link não é consentimento; o assistente só responde a quem escreve. |

## O que **não** dizer

"Fecha negócio", "recebe e analisa propostas", "garantido", "100% automático", "atribui contatos
dos portais", qualquer preço do produto (veja "O que o material não diz" em
`marketing/CAPACIDADES.md`).
