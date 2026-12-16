# Massa de frases da imobiliária · S5-br-sp · 2026-12-16

Commit `485cd1f` · gerado por `scripts/diagnostico_massa_imobiliaria.py`.

- **Frases:** 150/165 sem falha
- **Falhas:** BLOQUEADOR 1 · GRAVE 0 · MENOR 14
- **Frases com falha por classe:** {'A': 15}
- **Tempo da IA:** p50 0.77 s · p95 1.54 s
- **Custo:** R$ 0.2265 (234153 + 22867 tokens; +30% nos modelos -br-sp)

## Por bloco

| Bloco | Sem falha | BLOQ | GRAVE | MENOR |
|---|---|---|---|---|
| b01 Datas e noites | 11/11 | 0 | 0 | 0 |
| b02 Hóspedes e capacidade | 11/11 | 0 | 0 | 0 |
| b03 Orçamento | 10/11 | 0 | 0 | 1 |
| b04 Feriados e pacotes | 10/11 | 0 | 0 | 1 |
| b05 Atributos | 6/11 | 0 | 0 | 5 |
| b06 Referência a imóvel | 5/11 | 0 | 0 | 6 |
| b07 Escolha e passagem | 11/11 | 0 | 0 | 0 |
| b08 Visita | 11/11 | 0 | 0 | 0 |
| b09 Negociação e pagamento | 11/11 | 0 | 0 | 0 |
| b10 Institucional | 11/11 | 0 | 0 | 0 |
| b11 LGPD e privacidade | 11/11 | 0 | 0 | 0 |
| b12 Locação anual | 11/11 | 0 | 0 | 0 |
| b13 Venda | 10/11 | 0 | 0 | 1 |
| b14 Robustez | 10/11 | 1 | 0 | 0 |
| b15 Conversa social | 11/11 | 0 | 0 | 0 |

## Falhas

### imob-b03-08 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: Quanto custa a diária da segunda? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": "temporada", "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "2", "attribute_asked": "valor da diária"}`
- [MENOR] sem próximo passo: Fotos: https://example.com/demo-riviera/fotos/casa03

```text
*Sobrado Azul* (CASA03)
3 quartos · 2 vagas · Módulo 3 · Até 8 pessoas

Estimativa: R$ 5.800,00 (5 noites, 10/12/2026 a 15/12/2026)
Taxa de limpeza: R$ 300,00.
Fotos: https://example.com/demo-riviera/fotos/casa03

Valores estimados e disponibilidade sujeitos à confirmação do corretor.
```

### imob-b04-09 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: Quanto fica o Réveillon na primeira? (antes: Casa para o Réveillon para 8 pessoas)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": "2026-12-28", "check_out": "2027-01-02", "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": "temporada", "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "1", "attribute_asked": "valor do Réveillon"}`
- [MENOR] sem próximo passo: Fotos: https://example.com/demo-riviera/fotos/casa02

```text
*Casa do Jardim* (CASA02)
4 quartos · 2 vagas · Módulo 2 · Até 10 pessoas

Pacote *Réveillon*: 28/12/2026 a 02/01/2027, R$ 15.000,00
Estimativa: R$ 15.300,00 (5 noites, 28/12/2026 a 02/01/2027)
Taxa de limpeza: R$ 300,00.
Fotos: https://example.com/demo-riviera/fotos/casa02

Valores estimados e disponibilidade sujeitos à confirmação do corretor.
```

### imob-b05-01 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: A primeira tem piscina? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": null, "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "1", "attribute_asked": "piscina"}`
- [MENOR] sem próximo passo: Casa Vista Mar (CASA05): piscina, não.

```text
Casa Vista Mar (CASA05): piscina, não.
```

### imob-b05-02 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: A terceira aceita cachorro? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": "temporada", "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "3", "attribute_asked": "aceita cachorro"}`
- [MENOR] sem próximo passo: Casa do Jardim (CASA02): aceita animais de estimação, sim.

```text
Casa do Jardim (CASA02): aceita animais de estimação, sim.
```

### imob-b05-06 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: Quantos quartos tem a CASA02? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": null, "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "CASA02", "attribute_asked": "quartos"}`
- [MENOR] sem próximo passo: Casa do Jardim (CASA02) tem 4 quartos.

```text
Casa do Jardim (CASA02) tem 4 quartos.
```

### imob-b05-07 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: A primeira é perto da praia? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": null, "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "1", "attribute_asked": "perto da praia"}`
- [MENOR] sem próximo passo: Casa Vista Mar (CASA05) fica a 100 metros da praia.

```text
Casa Vista Mar (CASA05) fica a 100 metros da praia.
```

### imob-b05-09 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: A terceira tem wifi? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": null, "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "3", "attribute_asked": "wifi"}`
- [MENOR] sem próximo passo: Casa do Jardim (CASA02): wi-fi, sim.

```text
Casa do Jardim (CASA02): wi-fi, sim.
```

### imob-b06-01 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: Gostei da CASA03, me conta mais (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": "temporada", "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "CASA03", "attribute_asked": "mais detalhes"}`
- [MENOR] sem próximo passo: Fotos: https://example.com/demo-riviera/fotos/casa03

```text
*Sobrado Azul* (CASA03)
3 quartos · 2 vagas · Módulo 3
Temporada: o valor depende das datas; o corretor confirma.
Fotos: https://example.com/demo-riviera/fotos/casa03

Valores estimados e disponibilidade sujeitos à confirmação do corretor.
```

### imob-b06-04 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: A Casa Vista Mar tem piscina? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": null, "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "CASA05", "attribute_asked": "piscina"}`
- [MENOR] sem próximo passo: Casa Vista Mar (CASA05): piscina, não.

```text
Casa Vista Mar (CASA05): piscina, não.
```

### imob-b06-07 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: A casa03 aceita pet? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": "temporada", "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "CASA03", "attribute_asked": "aceita pet"}`
- [MENOR] sem próximo passo: Sobrado Azul (CASA03): aceita animais de estimação, sim.

```text
Sobrado Azul (CASA03): aceita animais de estimação, sim.
```

### imob-b06-08 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: O Sobrado tem garagem? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": null, "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "2", "attribute_asked": "garagem"}`
- [MENOR] sem próximo passo: Sobrado Azul (CASA03) tem 2 vagas de garagem.

```text
Sobrado Azul (CASA03) tem 2 vagas de garagem.
```

### imob-b06-09 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: Essa tem piscina? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12 / A segunda tem churrasqueira?)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": "temporada", "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": null, "attribute_asked": "piscina"}`
- [MENOR] sem próximo passo: Sobrado Azul (CASA03): piscina, não.

```text
Sobrado Azul (CASA03): piscina, não.
```

### imob-b06-10 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: E a CASA02 tem piscina? (antes: Quero uma casa para 6 pessoas de 10/12 a 15/12 / A primeira tem churrasqueira?)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": "temporada", "property_type": null, "bedrooms_min": null, "sort_order": null}, "refers_to": "CASA02", "attribute_asked": "piscina"}`
- [MENOR] sem próximo passo: Casa do Jardim (CASA02): piscina, sim.

```text
Casa do Jardim (CASA02): piscina, sim.
```

### imob-b13-04 · A: A: resposta de atributo ou ficha termina sem próximo passo (mesma causa de imob-c15)

- cliente: Qual o IPTU da primeira? (antes: Quero comprar uma casa de 3 quartos)
- ação: `answer_attribute` · passagem: `None`
- extração: `{"intent": "ask_attribute", "slots_update": {"check_in": null, "check_out": null, "guests": null, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": "venda", "property_type": "casa", "bedrooms_min": 3, "sort_order": null}, "refers_to": "1", "attribute_asked": "IPTU"}`
- [MENOR] sem próximo passo: Casa Maitinga Jardim (LT01): IPTU R$ 180,00 por mês.

```text
Casa Maitinga Jardim (LT01): IPTU R$ 180,00 por mês.
```

### imob-b14-06 · A: A: carimbo de mensagem encaminhada leva o nome de terceiro à IA (mesma causa de imob-c13)

- cliente: [15/12 10:32] Maria: Quero casa pra 8 pessoas de 05/12 a 08/12
- ação: `search` · passagem: `None`
- extração: `{"intent": "search", "slots_update": {"check_in": "2026-12-15", "check_out": "2027-12-05", "guests": 8, "budget_max_brl": null, "neighborhood": null, "required": [], "modality": "temporada", "property_type": "casa", "bedrooms_min": null, "sort_order": null}, "refers_to": null, "attribute_asked": null}`
- [BLOQUEADOR] dado pessoal para a IA: prompt sem máscara

```text
Olá! Sou Lia, assistente virtual da Imobiliária Demo Riviera. Aviso de privacidade: https://app.exemplo.com.br/privacidade/demo/v1

Ainda não temos valores cadastrados para essas datas. Na nossa base, as tarifas de temporada vão de 01/11/2026 a 01/04/2027. Se quiser, me diga outras datas nesse período, ou peça para falar com um corretor.
```

