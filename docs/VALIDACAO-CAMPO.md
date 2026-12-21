# Validação de campo da vitrine (D140)

Roteiro curto para conferir, com gente de fora do design, se a vitrine nova se explica sozinha.
Nada aqui vai para o repositório além deste roteiro: anotações, gravações e nomes ficam fora do Git.

## 1. Teste de 5 Segundos (10 min por pessoa)

**Quem (5 pessoas, nenhuma envolvida no design):**

1. dono ou dona de imobiliária tradicional de Bertioga;
2. corretor ou corretora que trabalha só pelo celular;
3. dono ou dona de pousada;
4. operador de passeio local;
5. recepcionista ou atendente de pousada/imobiliária.

**Como:**

1. Abra a home no celular da própria pessoa (link publicado; sem explicar nada antes).
2. Mostre a primeira tela por **5 segundos** e tire o celular.
3. Pergunte, nesta ordem, e anote **literalmente** a resposta:
   - "Para que serve esse serviço?"
   - "Para quem você acha que é?"
   - "O que você clicaria primeiro?"
4. Devolva o celular: "Mostre onde você clicaria para ver um exemplo." Anote se chegou ao
   `/exemplo.html` sem ajuda.
5. Pergunte: "Tem alguma palavra que você não entendeu?"

**Critério de aprovação:**

- **≥ 4 de 5** descrevem o propósito (atendimento no WhatsApp/QR com a marca da empresa, sem
  inventar preço, passando para a equipe);
- **≥ 3 de 5** clicam em "Ver ficha de exemplo" ou "Falar sobre o piloto" sem ajuda.

**Depois:**

- Cada dúvida ou palavra estranha, escrita como a pessoa falou, vira candidata a pergunta do FAQ
  (`marketing/content/comercial.json`, campo `faq`, e `make site`).
- Gravação, se houver, só com consentimento verbal e **apagada em até 7 dias**, fora do
  repositório. Nenhum nome ou telefone no Git.
- Resultado resumido (contagens e frases sem identificação) no PR seguinte da vitrine.

## 2. Ficha curta de autorização de depoimento (LGPD)

Use antes de publicar qualquer depoimento, logotipo ou número de cliente real. Sem esta ficha
assinada, nada substitui o "Exemplo ilustrativo" do bloco 5 da home.

```
AUTORIZAÇÃO DE USO DE DEPOIMENTO — Assistente Certo
(DANZEROUM TECNOLOGIA DA INFORMACAO LTDA)

Empresa: ______________________   Responsável: ______________________
Cargo: ______________________     Data: ___/___/______

Autorizo o uso do texto abaixo, exatamente como está, na vitrine e nos materiais do
Assistente Certo:
"______________________________________________________________"

[ ] Pode mostrar o nome da empresa   [ ] Pode mostrar o logotipo   [ ] Só a cidade
[ ] Pode citar os números abaixo (com o período):  ____________________

Prazo: até ___/___/______ ou até eu pedir a retirada, o que vier primeiro.
Posso pedir a retirada a qualquer momento pelo canal do titular; a retirada é feita
em até 15 dias corridos.
Não autorizo foto de pessoas, telefone, e-mail ou endereço do imóvel.

Assinatura: ______________________
```

Guarde a ficha assinada fora do repositório. Ao publicar, preencha
`resumo_semanal_exemplo.prova_social_autorizada` em `comercial.json` só com o que foi autorizado.

## 3. Mensagens de onboarding para o WhatsApp

Fonte única: `marketing/content/guia.json` (as mesmas de `/guia.html`; o teste
`tests/unit/test_site_gerado.py` falha se divergirem). Para mudar, edite o JSON, rode `make site`
e copie aqui o texto novo.

### 1. Subir 6 boas fotos sem vazar endereço nem senha

> Oi! Para a ficha do seu imóvel, mande 6 fotos boas, de dia e com o celular deitado: fachada sem o número da casa, sala, um quarto, cozinha, banheiro e área externa ou vista. Por segurança, nada de placa da rua, número da porta ou fechadura com código. A primeira foto vira a capa.

### 2. Confirmar a agenda com OK HOJE ou AGENDA OK

> Combinado da agenda: todo dia, depois de conferir as datas, responda OK HOJE (ou AGENDA OK) neste WhatsApp. Se você tiver mais de um anúncio ou passeio, mande AGENDA OK seguido do número dele, por exemplo AGENDA OK 2. Se passar de 24 h sem conferir, a ficha mostra "Sob consulta — confirmar com a equipe" até você confirmar de novo.

### 3. Ler o resumo semanal de 4 linhas

> Toda segunda chega o resumo da semana em 4 linhas: 1) quantas pessoas abriram o QR; 2) quantas dúvidas a tela resolveu e quantas ainda chamaram a recepção; 3) cliques e conversas com os parceiros indicados; 4) atendimentos assumidos e reservas informadas. Semana parada aparece como zero. Olhe a linha 2: é a que mostra o alívio na recepção.
