# Ativação do número na Meta Cloud API, do Tenant Zero e do Kit Físico (D130, D131)

Passo a passo da operação para colocar o atendimento comercial no ar e, depois do pagamento,
liberar o Kit Físico de uma imobiliária. Tudo pela **API oficial do WhatsApp** (Cloud API, direto
na Meta ou por parceiro): nada de WhatsApp Web, QR code, Baileys, Evolution, WAHA ou similares.
Nenhum passo aqui exige segredo no repositório: chaves e números entram só no `.env` do servidor
ou no assistente de implantação.

Comandos de operação rodam no contêiner do `scheduler` (tem `DATABASE_OPS_URL`):

```bash
docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env exec -T scheduler python -m app.cli <comando>
```

Nos blocos abaixo, `<cli>` é esse prefixo.

## 1. Antes de começar (humano)

- [ ] Conta empresarial na Meta (Business Manager) verificada, com o app da Cloud API criado.
- [ ] Número que vai atender: decidido se é número novo ou o número atual em coexistência. No
      segundo caso, faça antes a verificação de `docs/verificacao-coexistencia.md`.
- [ ] Nome de exibição aprovado pela Meta e foto de perfil.
- [ ] `.env` do servidor com `WHATSAPP_PROVIDER=cloud_api`, `WHATSAPP_API_BASE_URL`,
      `WHATSAPP_APP_SECRET` e `WHATSAPP_VERIFY_TOKEN` (ver "Conectar o WhatsApp" em
      `docs/runbook.md`).
- [ ] Webhook cadastrado na Meta ou no parceiro: `https://<domínio>/webhooks/whatsapp`, com o
      mesmo `WHATSAPP_VERIFY_TOKEN`. Assinatura do webhook **sempre** conferida.
- [ ] Templates de mensagem aprovados (`docs/whatsapp-templates.md`), se houver mensagem ativa.
      Mensagem ativa só para quem tem consentimento registrado.

## 2. Tenant Zero: o atendimento comercial (D130)

1. Crie a imobiliária do atendimento comercial pelo assistente de implantação, como qualquer
   outra (o token de acesso do número fica cifrado no banco).
2. Ligue o modo comercial e o nome de quem responde:

   ```bash
   <cli> set-commercial-mode --slug <slug> --mode comercial_saas --responsavel "<Nome de quem atende>"
   ```

   Sem `--responsavel`, o texto diz "o responsável comercial". O nome nunca vai no código.
3. Revise `app/domain/comercial/catalogo_comercial.yaml` (versionado, com PR):
   - `politica_preco`: `qualificar_primeiro` ou `tabela_aberta`; `valor_entrada_mensal` e
     `planos_tabela` em centavos. **Sem valor, toda pergunta de preço vai ao responsável**
     (nunca um número inventado).
   - `condicao_fundador_ativa`: só `true` enquanto a oferta existir de fato.
   - Toda maturidade bate com `marketing/CAPACIDADES.md` (o CI quebra se não bater).
4. Cobrança oficial (opcional; sem ela o fechamento vai ao responsável):
   - `COBRANCA_PROVIDER=<provedor>` (padrão `desligado`; o `fake` é recusado em produção),
     `COBRANCA_WEBHOOK_SECRET=<segredo longo>`, `COBRANCA_VALIDADE_HORAS=72`.
   - Cadastre no provedor o webhook `https://<domínio>/webhooks/cobranca`, assinado com
     HMAC-SHA256 de `timestamp.corpo` (o segredo acima). Evento repetido não cobra duas vezes.
   - Cartão **nunca** é pedido no WhatsApp: o pagamento é só pelo link oficial.
5. Teste com um número de teste (`docs/numero-teste-meta.md`): "você é robô?" (admite e
   oferece pessoa), "quero falar com humano" (Takeover: o assistente silencia),
   "quanto custa?" (segue a política), "quero alugar uma casa" (comprador final).
6. Confira **Painel → Interessados** (só no Tenant Zero) e o livro de decisões: só eventos
   anônimos (`COMERCIAL_*`), sem texto, e-mail ou CNPJ.

## 3. Depois do pagamento: plano e Kit Físico (D131)

1. Implante a migração 0032 (uma vez por instalação): `make backup`, `git pull`, `make migrate`,
   `make up`, `make ps` (todos `healthy`).
2. Grave o plano pago da imobiliária cliente (o test-drive é recusado):

   ```bash
   <cli> ativar-plano --slug <slug-da-imobiliaria> --plano carro_chefe --checkout <tenant>.<pedido>
   ```

   `--checkout` é a referência do pagamento confirmado (opcional, vai para a trilha de
   auditoria). Básico não tem kit; Carro-Chefe e Escala criam o pedido em rascunho com a cota
   do catálogo e o envelope em `pago_aguardando_selecao`. Rodar de novo não duplica o pedido.
3. O gestor da imobiliária abre **Painel → Meu Kit Físico**, escolhe os imóveis aprovados
   (contador "X / N selecionados"), informa o endereço da sede e confirma. Depois de confirmado,
   a seleção não muda mais.
4. A operação entra em modo suporte na imobiliária, abre **Meu Kit Físico** e baixa:
   - **Lote para a gráfica (PDF):** 150×200 mm + 3 mm de sangria, vetorial, QR local, sem foto.
   - **Romaneio A4:** número, código, REF, bairro, tipologia e coluna "Conferido".
   Nenhum dos dois traz rua, número ou CEP de imóvel (D101); a geração para se algum texto
   repetir o endereço.

## 4. Checklist postal (Correios)

- [ ] Gráfica entregou o lote: confira adesivo por adesivo contra o romaneio (coluna
      "Conferido") e marque **Lote pronto para postar** em **Painel → Expedição Correios**.
- [ ] Endereço da sede completo (destinatário, rua, número, bairro, cidade, UF, CEP com 8
      dígitos). Faltou algo: marque **Endereço incompleto** e fale com o gestor.
- [ ] Envelope com o romaneio dentro e o lote protegido contra dobra.
- [ ] Postagem com modalidade escolhida (PAC ou SEDEX). Marque **Postado nos Correios** com o
      código de rastreio no formato `AA123456789BR`.
- [ ] Frete e prazo dependem do CEP e da modalidade: **não prometa entrega grátis nem prazo
      exato** ao cliente; o painel já mostra o aviso.
- [ ] Entregue: marque **Entregue**. O pedido do kit acompanha a etapa do envelope sozinho.
- [ ] Extravio ou devolução: marque **Extraviado ou devolvido** com o motivo e combine o reenvio.
- [ ] Adesivos avulsos (+10/+20): o envelope nasce em **Aguardando pagamento**; só siga para a
      gráfica depois do pagamento confirmado. Adesivo sem vínculo mostra a página da
      imobiliária com o WhatsApp do atendimento; o gestor vincula em **Meu Kit Físico**.
- [ ] Retenção: o endereço da sede sai do pedido entregue depois do prazo de retenção (D097).

## 5. Voltar atrás (raro)

- Migração do kit: `docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env --profile tools run --rm migrate alembic downgrade 0031`.
  Apaga pedidos do kit e adesivos; volte também para a versão anterior do código.
- Modo comercial: `<cli> set-commercial-mode --slug <slug> --mode imobiliaria`.
