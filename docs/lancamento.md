# Lançamento da Versão 1.0 — definição de pronto

A tag `v1.0.0` só é criada quando **todos** os itens da definição de pronto (SPEC, seção 12) forem
verdade. Situação em 22/11/2026, versão candidata **1.0.0rc1** (tag `v1.0.0-rc.1` após o merge do PR):

| # | Item | Situação | O que falta |
|---|---|---|---|
| 1 | RF01–RF32 implementados, com testes, e documentados na central de ajuda | ✅ código e testes; central de ajuda em `/ajuda` | — |
| 2 | Conjunto de ouro de 100 casos aprovado com o **LLM real** (zero fatos fora da base, 100% dos cards com aviso, passagem correta ≥ 95%) | ⏳ 100 casos (65 + 35) aprovados com o FakeLLM | **Humano:** chave da IA e `make golden-live`; escolher o modelo pela tabela gerada |
| 3 | Teste de carga e de falha aprovados; restauração de backup dentro do RTO | ✅ carga (`docs/carga.md`), falhas e restauração testadas no CI | **Humano:** `make restore-drill` na VPS de produção e registro do tempo |
| 4 | Isolamento entre imobiliárias; varreduras de segurança sem achado alto ou crítico | ✅ (`docs/seguranca.md`) | Teste de invasão por terceiro (recomendado) |
| 5 | Imobiliária fictícia ativada do zero pelo assistente de implantação, sem ajuda, em menos de 2 h | ⏳ percurso completo automatizado (`tests/system/test_onboarding_walkthrough.py`) | **Humano:** uma pessoa de fora, cronometrada, numa VPS de homologação |
| 6 | Runbook, termos de uso, política de privacidade e página de status publicados | ⏳ publicados em `/termos`, `/politica-de-privacidade`, `/status`; runbook em `docs/runbook.md` | **Humano:** revisão jurídica dos textos-base |
| 7 | Contrato e DPA revisados pelo advogado | ⏳ | **Humano** |

## Para criar a tag

1. Feche os itens ⏳ acima.
2. Em `pyproject.toml` e `app/__init__.py`, troque `1.0.0rc1` por `1.0.0`; no `CHANGELOG.md`, renomeie
   a seção `1.0.0rc1` para `1.0.0` com a data.
3. `git tag -a v1.0.0 -m "Versão 1.0"` e `git push origin v1.0.0`.

## Ordem sugerida das suas pendências

Começa pelo que demora mais para voltar (aprovações externas) e pelo que destrava os itens seguintes.
O M12 (tenant próprio, demos por segmento) só começa depois da `v1.0.0`.

1. **Conferir e mesclar o PR do candidato** (danzeroum/rental-desk-ai#1). Depois do merge, a tag
   `v1.0.0-rc.1` é criada em `main` (autorizada).
2. **Abrir já os pedidos com espera longa, em paralelo:**
   - conta no parceiro (BSP) e envio dos 5 templates de `docs/whatsapp-templates.md`;
   - advogado: aviso de privacidade, termos, política de privacidade, contrato e DPA (itens 6 e 7),
     incluindo as cláusulas de transferência internacional (LGPD art. 33; cláusulas-padrão da ANPD)
     com a Meta, o provedor de IA e o de transcrição (D050).
3. **Chave da IA** (`LLM_API_KEY`, `LLM_MODEL`) → `make golden-live` → escolher o modelo pela tabela
   (item 2). A mesma chave deixa o test-drive por link com a IA real.
4. **VPS de homologação + domínio** → `sudo ./deploy/install.sh` com `ENV=staging` → `make seed-demo`
   → criar os links de demonstração em `/operador/demo`. **A partir daqui dá para vender** com o kit
   (seção abaixo), mesmo sem o WhatsApp aprovado.
5. **Teste de implantação com uma pessoa de fora**, cronometrado, na homologação (item 5).
6. **Chaves restantes:** SMTP, conta de serviço do Google, armazenamento S3 dos backups, transcrição.
7. **Número aprovado no parceiro** → cadastro em coexistência → verificação de coexistência
   (`docs/verificacao-coexistencia.md`) → decidir `WHATSAPP_ECHO_MUTE`.
8. **VPS de produção** → monitor externo do `/health` → `make restore-drill` com o tempo registrado
   (item 3) → limite de requisições da conta de IA.
9. **Validação com uma imobiliária real:** casos de cálculo feitos à mão; primeira imobiliária em modo
   sombra.
10. Itens 1 a 7 verdes → **tag `v1.0.0`** (passos acima) → M12.

## Test-drive por link (D106)

Substitui o kit de demonstração com imobiliárias fictícias (D045). Funciona **sem número de
WhatsApp**: o visitante conversa numa tela de celular, e as respostas saem do mesmo pipeline do
produto (debounce, extração, decisão e busca no código, cartões Jinja, validador, `audit_log`),
com o catálogo **real** de uma imobiliária ativa.

- **Quem recebe link:** qualquer imobiliária ativa, com planilha aprovada e fora de suspensa ou
  arquivada. Imobiliária suspensa ou arquivada fecha os links dela na hora.
- **Como criar:** **Operador → Test-drive por link** (`/operador/demo`): imobiliária, validade (4 h,
  3 dias ou 7 dias), limite de mensagens (10 a 2000, padrão 200, compartilhado por todos os
  visitantes), rótulo (sem telefone nem e-mail) e modo (**Cliente** ou **Apresentação**). O link
  aparece uma vez só; o banco guarda só o hash.
- **Cada visitante** ganha um telefone fictício só dele, numa sub-faixa reservada. Nada sai para a
  Meta nem para o celular de ninguém: a passagem ao corretor aparece só na tela, como simulação.
- **Revogar** fecha o link e apaga na hora as conversas dos visitantes daquele link (contatos,
  mensagens, buscas, passagens e imagens). Link vencido é apagado pelo scheduler a cada 5 min. As
  conversas reais da imobiliária, as métricas e o `audit_log` não mudam.
- **IA:** sem chave, usa o FakeLLM; com `LLM_API_KEY`, a IA real. Nada mais muda.

Roteiro de 5 minutos para a reunião:

1. Crie o link da imobiliária do cliente em modo **Apresentação** e abra no celular.
2. "Casa para 8 pessoas de 28/12 a 02/01 com piscina": cartões com valores da planilha e o aviso
   "sujeito à confirmação do corretor". Ao lado, o painel mostra o que o assistente anotou.
3. "Quero a primeira": a tela mostra a simulação da passagem ao corretor.
4. Depois da reunião, revogue o link em `/operador/demo`.

## Pendências humanas consolidadas

- **WhatsApp:** conta no parceiro (BSP), cadastro do número em coexistência, aprovação dos 5 templates de
  `docs/whatsapp-templates.md`, verificação de coexistência (`docs/verificacao-coexistencia.md`) para
  decidir `WHATSAPP_ECHO_MUTE`.
- **Chaves:** IA (`LLM_API_KEY`), transcrição (`TRANSCRIBER_API_KEY`), SMTP, conta de serviço do Google,
  armazenamento S3 dos backups.
- **Operação:** VPS de produção e de homologação, monitor externo do `/health`, limite de requisições da
  conta de IA, exercício de restauração.
- **Jurídico:** aviso de privacidade, termos, política de privacidade, contrato e DPA.
- **Validação:** casos de cálculo feitos à mão por uma imobiliária real; teste de implantação com pessoa
  de fora.
