"""Roteiro didático do Atlas BPM (D134): textos de estudo que amarram as fontes reais.

Nada aqui é fato novo: cada bloco aponta para os IDs (`P-xx`, `DMN-xx`, `AC-xx`, `Dxxx`), os
arquivos e os eventos do livro que o sustentam, e `tests/unit/test_atlas_bpm.py` confere que todos
existem no repositório. Fatos (preço, contagem, status) vêm do inventário gerado, não daqui.
"""

from __future__ import annotations

from typing import Any, Final

DECISOES_CHAVE: Final = (
    "D094", "D095", "D096", "D097", "D101", "D123", "D124", "D126", "D127",
    "D128", "D129", "D130", "D131", "D132", "D133",
)  # fmt: skip

SERVICOS: Final = {
    "caddy": "Proxy local com TLS (portas 80/443); em produção a borda é o btv-nginx-prod.",
    "app": "FastAPI: webhooks, painel, operador, API do app; /health consulta Postgres e Redis.",
    "worker": "Fila e pipeline de resposta; parada limpa devolve o turno à fila.",
    "scheduler": "Escalonamento a cada 60 s, limpeza diária, relatórios e sincronizações.",
    "migrate": "Só sob demanda (make migrate): aplica as migrações Alembic.",
    "postgres": "PostgreSQL 16 com RLS (FORCE) em toda tabela de negócio.",
    "redis": "Redis 7: fila, debounce e limites por IP.",
    "backup": "Backup cifrado; cópia externa S3 opcional (vazio = só local, com alerta).",
}

NIVEIS: Final = [
    {
        "nivel": 1, "titulo": "Macro · CEO",
        "blocos": [{
            "titulo": "Cadeia de valor L0",
            "resumo": "Da placa na rua ao fechamento pelo corretor: ecossistema → comercial → "
                      "produção do serviço → estratégico, com assinatura mensal fixa por plano "
                      "(C51, D132) e trilha auditável.",
            "refs": ["P-10", "P-05", "P-02", "P-03", "P-13", "D132"],
            "fontes": ["docs/processos/L0-CADEIA-DE-VALOR-CEO.md"],
        }],
    },
    {
        "nivel": 2, "titulo": "Estratégia",
        "blocos": [
            {"titulo": "Negócio & Comercial",
             "resumo": "P-01..P-08 (produção do serviço) e P-10..P-13 com o P-10B: o que a "
                       "imobiliária e o interessado vivem.",
             "refs": ["P-01", "P-02", "P-05", "P-06", "P-10B", "P-12"],
             "fontes": ["docs/processos/MAPA-PROCESSOS-BPMN-DMN.md"]},
            {"titulo": "Infraestrutura, Engenharia & Conformidade",
             "resumo": "P-20..P-23, modelos AC-xx, uma VPS com Docker atrás do btv-nginx-prod, "
                       "FORCE RLS e LGPD (D097, D101).",
             "refs": ["P-20", "P-21", "P-22", "P-23", "AC-04", "D097", "D101"],
             "fontes": ["deploy/docker-compose.yml", "docs/processos/ECOSSISTEMA-E-JORNADAS.md"]},
        ],
    },
    {
        "nivel": 3, "titulo": "Tática · Instância",
        "blocos": [
            {"titulo": "Gatilhos e entradas",
             "resumo": "QR/link /i/{slug}/{ref} ou adesivo /a/{slug}/{código}, webhook da Meta "
                       "Cloud API e ações no painel.",
             "refs": ["P-05", "P-02", "AC-02.1"],
             "fontes": ["app/web/routes_share.py", "app/web/routes_adesivo.py",
                        "app/api/webhook.py"]},
            {"titulo": "Execução e gateways",
             "resumo": "DMN-01..08 e DMN-C01..C08 decidem; Takeover pausa o bot (muted_until, "
                       "24 h no comercial); cobrança só por link oficial com webhook assinado.",
             "refs": ["DMN-02", "DMN-04", "DMN-C06", "DMN-C08", "P-10B"],
             "fontes": ["app/domain/comercial/regras_dmn.py", "app/api/cobranca_webhook.py",
                        "app/workers/comercial.py"]},
            {"titulo": "Evidências e saídas",
             "resumo": "audit_log encadeado, decision_ledger sem dado pessoal, fila de propostas, "
                       "expedição Correios e retenção/arquivamento (D097).",
             "refs": ["P-04", "P-03", "D123", "D097"],
             "fontes": ["app/core/audit.py", "app/domain/decision_ledger.py",
                        "app/workers/expedicao.py"]},
        ],
    },
    {
        "nivel": 4, "titulo": "Rastreabilidade & Governança",
        "blocos": [
            {"titulo": "Evolução por ciclos",
             "resumo": "AC-xx e /fluxo (D094/D095) → camada P-xx (D128) → Ciclos 2, 3 e 4 "
                       "(D129–D131) → fechamento (D132) → marca A-Z (D133).",
             "refs": ["D095", "D128", "D129", "D130", "D131", "D132", "D133"],
             "fontes": ["docs/DECISIONS.md"]},
            {"titulo": "Cobertura e alertas",
             "resumo": "Matriz processo × código × Markdown × .bpmn × /fluxo, calculada a cada "
                       "geração do Atlas.",
             "refs": ["D128"], "fontes": ["tests/unit/test_processos_bpm.py"]},
            {"titulo": "Segurança e LGPD",
             "resumo": "FORCE RLS por tenant, endereço privado (D101), arquivamento (D097), "
                       "paleta e contraste (D096), livro sem dado pessoal (D123).",
             "refs": ["D096", "D097", "D101", "D123", "P-04", "P-23"],
             "fontes": ["docs/seguranca.md"]},
            {"titulo": "Dependências externas",
             "resumo": "Preços por plano (decisão do CEO), provedor de cobrança, Meta Cloud API "
                       "e gráfica/Correios.",
             "refs": ["P-20", "P-10B", "P-05"],
             "fontes": ["app/domain/comercial/catalogo_comercial.yaml",
                        "docs/runbooks/ATIVACAO-NUMERO-META-CLOUD-API.md",
                        "app/adapters/cobranca.py"]},
        ],
    },
    {
        "nivel": 5, "titulo": "Operacional · dia a dia",
        "blocos": [
            {"titulo": "P-02 · Atendimento 24h + Lance",
             "resumo": "Acompanhe passagens e propostas pendentes × retornadas.",
             "refs": ["P-02", "DMN-02"], "fontes": ["app/web/routes_proposals.py"]},
            {"titulo": "P-05/P-06 · Tela-Ponte + Kit Físico + Correios",
             "resumo": "Origens ?src=, cotas do Kit e envelopes na fila de expedição.",
             "refs": ["P-05", "P-06", "DMN-04", "DMN-05"],
             "fontes": ["app/web/routes_expedicao.py", "app/web/routes_kit.py"]},
            {"titulo": "P-10B · Tenant Zero + Cobrança",
             "resumo": "Interessados, Takeovers e pagamentos confirmados (eventos anônimos).",
             "refs": ["P-10B", "DMN-C02", "DMN-C06"], "fontes": ["app/web/routes_comercial.py"]},
            {"titulo": "DMN + caminhos de exceção",
             "resumo": "O que nunca pode falhar: valor só por template, recusa sem eco, 404 "
                       "igual para todos, assinatura inválida = 401.",
             "refs": ["DMN-02", "DMN-04", "DMN-C06"], "fontes": ["app/domain/validator.py"]},
            {"titulo": "Operação VPS",
             "resumo": "Backup cifrado, migração até o head e saúde dos containers (/status, "
                       "Cockpit).",
             "refs": ["P-21"], "fontes": ["scripts/test-restore.sh", "deploy/install.sh"]},
        ],
    },
]  # fmt: skip

EVOLUCAO: Final = [
    {"marco": "PR #42", "ref": "D095", "estado": "operando",
     "titulo": "AC-xx em BPMN/DMN e a página /fluxo (D093–D095)",
     "resumo": "Modelos técnicos em níveis 0 a 3; último commit que tocou app/web/static/fluxo "
               "(1e97f83).", "fonte": "docs/DECISIONS.md"},
    {"marco": "D128", "ref": "D128", "estado": "operando",
     "titulo": "Camada de negócio P-xx (L0/L1/L2) com trava doc ↔ código no CI",
     "resumo": "Fichas L1 e regras DMN-01..08 conferidas por tests/unit/test_processos_bpm.py.",
     "fonte": "docs/DECISIONS.md"},
    {"marco": "D129", "ref": "D129", "estado": "operando",
     "titulo": "Ciclo 2: Tela-Ponte, kit de divulgação e captura de lance",
     "resumo": "/i/{slug}/{ref}, DMN-04, DMN-05 e Ficha da Proposta (proposta-v1).",
     "fonte": "docs/DECISIONS.md"},
    {"marco": "D130 / D132", "ref": "D130", "estado": "operando",
     "titulo": "Ciclo 3: Tenant Zero comercial (P-10B), Takeover e fechamento",
     "resumo": "DMN-C01..C08, checkout por link oficial e webhook assinado; D132 fecha com a "
               "narrativa de balcão e a mensalidade fixa.", "fonte": "docs/DECISIONS.md"},
    {"marco": "D131", "ref": "D131", "estado": "implantacao",
     "titulo": "Ciclo 4: Kit Físico em lote e expedição Correios",
     "resumo": "Migração 0032; no catálogo comercial o Kit Físico ainda está em habilitação.",
     "fonte": "app/domain/comercial/catalogo_comercial.yaml"},
    {"marco": "D133", "ref": "D133", "estado": "operando",
     "titulo": "Símbolo A-Z e vitrine na paleta Farol",
     "resumo": "QR → balão → confere → pessoa: a leitura em Z que este Atlas usa no hero.",
     "fonte": "docs/DECISIONS.md"},
    {"marco": "D135", "ref": "D135", "estado": "implantacao",
     "titulo": "QR do quarto (unidade_quarto), DMN-07/08 e custo do LLM em BRL",
     "resumo": "Migração 0033; telemetria Utilidade vs Descoberta e teto mensal de custo.",
     "fonte": "docs/DECISIONS.md"},
    {"marco": "D136", "ref": "D136", "estado": "implantacao",
     "titulo": "Frescor sem atrito, ponte assinada com o turismo e resumo de 4 linhas",
     "resumo": "Migração 0034; iCal e OK HOJE alimentam a DMN-07, webhook HMAC idempotente "
               "liga o SLA do parceiro e o resumo semanal separa a indicação do quarto.",
     "fonte": "app/api/atribuicao_webhook.py"},
    {"marco": "D137", "ref": "D137", "estado": "implantacao",
     "titulo": "Ficha Web com fotos e agenda por anúncio (PR-C1)",
     "resumo": "Migração 0035; até 8 fotos sem EXIF, cache imutável, prévia própria e DMN-07 "
               "por anúncio, ligada por imobiliária só pela operação. Chat embutido no PR-C2.",
     "fonte": "app/workers/ficha_web.py"},
    {"marco": "D138", "ref": "D138", "estado": "operando",
     "titulo": "BTV Guard: normalizacao pt-BR antes do modelo de seguranca",
     "resumo": "Modos off/shadow/enforce em app/services/guardrails_entrada.py rodam antes do dmn08_seguranca.py (limite de 4.000 caracteres).",
     "fonte": "app/services/guardrails_entrada.py"},
    {"marco": "D139", "ref": "D139", "estado": "implantacao",
     "titulo": "Chat embutido na Ficha Web (PR-C2)",
     "resumo": "Migração 0036; chips sem LLM, session_ref HMAC de 24 h, teto de 12 turnos, "
               "alerta de custo a 70% e degradação graciosa, só com galeria_chat.",
     "fonte": "app/workers/ficha_chat.py"},
]  # fmt: skip

AS_IS_TO_BE: Final = [
    {"tema": "Diagramas", "hoje": "AC-00, AC-02.x e AC-04.x em /fluxo",
     "depois": "P-02 lance, P-05 Kit Físico, P-10B e DMN-C01..C08 modelados no gerador",
     "estado": "backlog", "fonte": "docs/processos/CATALOGO.md"},
    {"tema": "Regras comerciais", "hoje": "DMN-C01..C08 no código e na ficha P-10B",
     "depois": "Tabelas L2 dedicadas", "estado": "backlog",
     "fonte": "app/domain/comercial/regras_dmn.py"},
    {"tema": "Preço no chat", "hoje": "Sem valor de entrada nem tabela por plano: vai ao responsável",
     "depois": "Valores definidos pelo CEO no catálogo comercial", "estado": "externo",
     "fonte": "app/domain/comercial/catalogo_comercial.yaml"},
    {"tema": "Kit Físico e Ficha A4", "hoje": "Em habilitação no catálogo comercial",
     "depois": "Ativo para todas as imobiliárias", "estado": "implantacao",
     "fonte": "app/domain/comercial/catalogo_comercial.yaml"},
    {"tema": "Process mining", "hoje": "Livro por turno, sem case_key nem actor_type",
     "depois": "View de eventos com case_key HMAC, sem dado pessoal", "estado": "backlog",
     "fonte": "docs/processos/PROCESS-MINING-READINESS.md"},
    {"tema": "Raio-X da carteira", "hoje": "Backlog (DMN-06 a definir)",
     "depois": "Tela, regra e testes", "estado": "backlog",
     "fonte": "docs/processos/L1/P-07-raio-x-carteira.md"},
    {"tema": "Medicao e atribuicao", "hoje": "livro de decisoes por turno; atribuicao pontual por eventos",
     "depois": "ROI e atribuicao consolidados no Cockpit (consumo x fechamentos)", "estado": "backlog",
     "fonte": "docs/processos/PAINEL-BPM-OPERACIONAL.md"},
]  # fmt: skip


def _passo(raia: str, etapa: str, regra: str, infra: str, fail: str, evento: str,
           arquivos: list[str], evento_codigo: str = "") -> dict[str, Any]:  # fmt: skip
    return {
        "raia": raia,
        "etapa": etapa,
        "regra": regra,
        "infra": infra,
        "fail_closed": fail,
        "evento": evento,
        "arquivos": arquivos,
        "evento_codigo": evento_codigo,
    }


CENARIOS: Final = [
    {
        "id": "qr-domingo", "titulo": "QR da placa lido domingo às 23h", "processos": ["P-05", "P-02", "P-03"],
        "passos": [
            _passo("Interessado", "Escaneia o adesivo /a/{slug}/{código}", "DMN-04",
                   "routes_adesivo → redirect para /i/{slug}/{ref}?src=placa",
                   "Código não emitido, slug inexistente ou imobiliária fora de serviço: o "
                   "mesmo 404 da Tela-Ponte.", "Contador diário anônimo por origem (?src=placa).",
                   ["app/web/routes_adesivo.py", "app/web/routes_share.py"]),
            _passo("Assistente Certo", "Tela-Ponte decide o que mostrar", "DMN-04",
                   "app/domain/sharing.py (decide_listing), limite 60/min por IP",
                   "Imóvel retirado → até 3 semelhantes; limite estourado → 429; sem "
                   "cookie, formulário nem script.", "Nenhum dado pessoal: só a contagem.",
                   ["app/domain/sharing.py", "app/workers/sharing.py"]),
            _passo("Meta Cloud API", "WhatsApp abre com a REF e chega o webhook", "",
                   "POST /webhooks/whatsapp: confere a assinatura e grava a mensagem 1 vez",
                   "Assinatura inválida (x-hub-signature-256) → 401 antes de gravar.", "Mensagem gravada (tenant_id, RLS).",
                   ["app/api/webhook.py", "app/workers/ingest.py"]),
            _passo("Assistente Certo", "Portões de silêncio", "DMN-02.2",
                   "Fila com debounce no Redis; worker processor.py",
                   "Imobiliária pausada, PARAR, equipe na conversa ou excesso: só grava.",
                   "Motivo do silêncio na trilha.", ["app/workers/processor.py", "app/workers/queue.py"]),
            _passo("Assistente Certo", "Motor: IA só extrai a intenção; o código busca e cota",
                   "DMN-02.3", "engine.py + render.py (valores só por template)",
                   "Validador DMN-02 recusa dígito, dinheiro, data ou link; 2 recusas → frases fixas.",
                   "decision_ledger: 1 linha por turno (intent, rule_applied, validator_outcome).",
                   ["app/workers/engine.py", "app/domain/validator.py", "app/domain/render.py"]),
            _passo("Assistente Certo", "Domingo 23h = fora do horário comercial", "DMN-03",
                   "app/domain/activity.py (is_business_hours, America/Sao_Paulo)",
                   "Passagem fora do plantão configurado: a contagem do aviso começa na abertura.",
                   "Atendimento contado como fora do horário em /painel/atividade.",
                   ["app/domain/activity.py", "app/workers/handoffs.py"]),
            _passo("Corretor / Imobiliária", "Segunda de manhã: assume a passagem", "DMN-02.5",
                   "Scheduler a cada 60 s: aviso, rodízio, alerta ao gestor",
                   "Sem resposta: escalonamento pelos prazos da tabela gerada.",
                   "audit_log: handoff_notified → handoff_assumed → handoff_outcome.",
                   ["app/workers/handoffs.py", "app/core/audit.py"]),
        ],
    },
    {
        "id": "lance", "titulo": "Comprador envia lance/proposta no WhatsApp", "processos": ["P-02", "P-03"],
        "passos": [
            _passo("Interessado", "Escreve \"fecho por R$ X\" com o imóvel em foco", "DMN-02",
                   "app/domain/proposal.py (detect_offer), sem IA",
                   "Abaixo de R$ 100 não conta; verbo de orçamento só com imóvel em foco.",
                   "—", ["app/domain/proposal.py"]),
            _passo("Assistente Certo", "Responde com o template fixo proposta-v1", "DMN-03",
                   "Template dentro/fora do horário (régua DMN-03 + plantão configurado)",
                   "O valor citado nunca volta ao cliente; a IA não aceita, recusa nem comenta.",
                   "Evento anônimo proposta_recebida no livro de decisões.",
                   ["app/domain/proposal.py", "app/workers/engine.py"], "proposta_recebida"),
            _passo("Assistente Certo", "Abre passagem proposal + Ficha da Proposta", "DMN-02",
                   "Tabela proposal (migração 0030, RLS), fila em /painel/propostas",
                   "Trecho limitado a 280 caracteres; status retornado exige returned_at.",
                   "Linha em proposal (status pendente).",
                   ["app/models/proposal.py", "migrations/versions/20261221_0030_fila_de_propostas.py"]),
            _passo("Corretor / Imobiliária", "Corretor retorna e marca \"retornado\"", "",
                   "POST /painel/propostas/{id}/retornado",
                   "Só membro da imobiliária (RLS + CSRF).", "Pendentes × retornadas em /painel/atividade.",
                   ["app/web/routes_proposals.py", "app/workers/proposals.py"]),
        ],
    },
    {
        "id": "tenant-zero", "titulo": "Dono de imobiliária pergunta preço e tenta pagar (Tenant Zero)",
        "processos": ["P-10B", "P-20"],
        "passos": [
            _passo("Interessado", "Pergunta o preço no WhatsApp comercial", "DMN-C07",
                   "Tenant com tenant_mode = comercial_saas; classificar() na ordem C07, C08, C06…",
                   "Comprador final (não é imobiliária) sai sem ficha.", "COMERCIAL_DUVIDA (anônimo).",
                   ["app/domain/comercial/regras_dmn.py", "app/workers/comercial.py"], "COMERCIAL_DUVIDA"),
            _passo("Assistente Certo", "Política de preço (qualificar_primeiro)", "",
                   "catalogo_comercial.yaml (politica_preco)",
                   "Sem valor_entrada_mensal configurado: vira passagem imediata ao responsável, "
                   "nunca um valor inventado.", "COMERCIAL_PASSAGEM (anônimo).",
                   ["app/domain/comercial/catalogo_comercial.yaml"], "COMERCIAL_PASSAGEM"),
            _passo("Interessado", "\"Dá para pagar no cartão por aqui?\"", "DMN-C06",
                   "Tema PAGAMENTO_CARTAO", "Resposta fixa: pagamento só pelo link oficial "
                   "enviado na conversa (D132).", "Categoria no livro, sem o texto.",
                   ["app/domain/comercial/regras_dmn.py"]),
            _passo("Provedor de Cobrança", "Link oficial de cobrança gerado", "",
                   "app/workers/checkout.py + adapter de cobrança",
                   "Plano sem item em planos_tabela não gera cobrança pelo chat: vai ao responsável.",
                   "COMERCIAL_CHECKOUT_GERADO.", ["app/workers/checkout.py", "app/adapters/cobranca.py"],
                   "COMERCIAL_CHECKOUT_GERADO"),
            _passo("Provedor de Cobrança", "Webhook de pagamento chega", "",
                   "POST /webhooks/cobranca (HMAC sha256 em x-cobranca-assinatura)",
                   "Assinatura inválida ou fora da janela de tempo → 401, nada é aplicado.",
                   "COMERCIAL_PAGAMENTO_CONFIRMADO.", ["app/api/cobranca_webhook.py"],
                   "COMERCIAL_PAGAMENTO_CONFIRMADO"),
            _passo("Operador / Dono", "Ativa o plano pelo CLI ativar-plano", "",
                   "Papel de operações (a aplicação não tem GRANT na coluna plano_tier)",
                   "Test-drive é recusado.", "KIT_FISICO_PEDIDO_CRIADO quando o plano tem cota.",
                   ["app/cli.py", "app/workers/kit_fisico.py"], "KIT_FISICO_PEDIDO_CRIADO"),
        ],
    },
    {
        "id": "kit-fisico", "titulo": "Imobiliária solicita Kit Físico e adesivo via Correios",
        "processos": ["P-05", "P-06"],
        "passos": [
            _passo("Corretor / Imobiliária", "Escolhe os imóveis em Meu Kit Físico", "",
                   "/painel/kit (kit_fisico_orders, FORCE RLS, migração 0032)",
                   "Débito atômico da cota; não passa da cota_total.", "—",
                   ["app/web/routes_kit.py", "app/models/kit_fisico.py"]),
            _passo("Corretor / Imobiliária", "Informa a sede e confirma (trava)", "",
                   "POST /painel/kit/{id}/confirmar", "Confirmado exige destino da sede gravado.",
                   "audit_log do pedido.", ["app/workers/kit_fisico.py"]),
            _passo("Operador / Dono", "Baixa o PDF vetorial do lote e o romaneio A4", "DMN-05",
                   "Arquivo do lote sem rua, número ou CEP de imóvel (D101)",
                   "Endereço de imóvel nunca vai ao material impresso.", "KIT_FISICO_LOTE_GERADO.",
                   ["app/workers/kit_fisico.py"], "KIT_FISICO_LOTE_GERADO"),
            _passo("Gráfica / Correios", "Envelope na fila Expedição Correios", "",
                   "kit_expedicoes_correios: lote_pronto → postado_correios → entregue",
                   "Postado exige código de rastreio e modalidade; prazo dos Correios nunca é "
                   "prometido (DMN-C03).", "COMERCIAL_CORREIOS_ATUALIZADO.",
                   ["app/web/routes_expedicao.py", "app/workers/expedicao.py"],
                   "COMERCIAL_CORREIOS_ATUALIZADO"),
            _passo("Interessado", "Adesivo PREFIXO-NNN pareado leva à Tela-Ponte", "DMN-04",
                   "/a/{slug}/{código} → /i/{slug}/{ref}?src=placa",
                   "Sem par: página mínima com o WhatsApp do atendimento.", "Contador por origem.",
                   ["app/web/routes_adesivo.py"]),
        ],
    },
    {
        "id": "excecao", "titulo": "Cartão digitado ou adesivo não emitido (caminho de exceção)",
        "processos": ["P-10B", "P-05"],
        "passos": [
            _passo("Interessado", "Digita um número de cartão no chat comercial", "DMN-C06",
                   "classificar(): conferência 0, antes de qualquer outra regra",
                   "Recusa fixa sem eco: o número não é repetido, não vai à IA nem ao log.",
                   "Só a categoria no livro.", ["app/domain/comercial/regras_dmn.py",
                                                "app/domain/comercial/fechamento.py"]),
            _passo("Interessado", "Escaneia um código de adesivo não emitido", "DMN-04",
                   "CODIGO = ^[A-Z0-9]{6}-\\d{3}$ e consulta do adesivo sob RLS",
                   "Mesmo 404 da Tela-Ponte: não revela se o slug ou o código existem.",
                   "Nada é gravado sobre a pessoa.", ["app/web/routes_adesivo.py"]),
            _passo("Assistente Certo", "Imóvel citado não está mais no catálogo", "DMN-04",
                   "decide_listing: retirado → semelhantes; rascunho/inexistente → 404",
                   "Nenhum valor fora do catálogo aprovado em uso.", "Visita de imóvel retirado contada à parte.",
                   ["app/domain/sharing.py"]),
            _passo("Operador / Dono", "Titular pede exclusão dos dados (LGPD)", "",
                   "AC-04.2: exclusão pelo painel; registro da eliminação",
                   "Contato com passagem aberta não é anonimizado pela limpeza (DMN-04.1).",
                   "Registro da eliminação, sem o dado apagado.",
                   ["app/workers/subject_rights.py", "app/core/erasure_ledger.py"]),
        ],
    },
]  # fmt: skip

GLOSSARIO: Final = [
    {"termo": "Pool", "definicao": "Participante de um diagrama BPMN (ex.: Assistente Certo, Imobiliária).", "fonte": "app/web/static/fluxo/AC-02.5-passagem-e-escalonamento.bpmn"},
    {"termo": "Raia", "definicao": "Faixa dentro do pool com quem executa cada etapa (worker, scheduler, corretor).", "fonte": "docs/processos/CATALOGO.md"},
    {"termo": "Instância", "definicao": "Uma execução real do processo (uma conversa, um pedido de kit); a definição é o desenho.", "fonte": "docs/processos/PROCESS-MINING-READINESS.md"},
    {"termo": "Gateway", "definicao": "Losango de decisão; quando a decisão é uma regra, vira tarefa de regra ligada a uma DMN.", "fonte": "docs/processos/CATALOGO.md"},
    {"termo": "DMN", "definicao": "Tabela de decisão: entradas, saídas e hit policy (FIRST, COLLECT).", "fonte": "docs/processos/L2/DMN-01-elegibilidade-ficha.md"},
    {"termo": "Takeover", "definicao": "Humano assume a conversa e o bot fica em silêncio até muted_until (24 h no comercial).", "fonte": "app/workers/comercial.py"},
    {"termo": "Tela-Ponte", "definicao": "Página pública /i/{slug}/{ref} sem formulário que leva ao WhatsApp com a REF.", "fonte": "docs/processos/L1/P-05-plantao-na-placa-tela-ponte.md"},
    {"termo": "Tenant Zero", "definicao": "Tenant comercial (tenant_mode = comercial_saas) que vende o próprio produto (P-10B).", "fonte": "docs/processos/L1/P-10-a-P-13-comercial-sucesso-cliente.md"},
    {"termo": "FORCE RLS", "definicao": "Row Level Security forçada: nem o dono da tabela escapa do filtro por tenant.", "fonte": "migrations/versions/20261223_0032_kit_fisico.py"},
    {"termo": "D096", "definicao": "Paleta Farol: navy de estrutura, terracota de marca, estados separados.", "fonte": "docs/DECISIONS.md"},
    {"termo": "D097", "definicao": "Arquivar imobiliária: fora de serviço, webhooks só gravam, dados intactos.", "fonte": "docs/DECISIONS.md"},
    {"termo": "D101", "definicao": "Imagem sem EXIF e endereço do imóvel só para a equipe.", "fonte": "docs/DECISIONS.md"},
    {"termo": "Webhook assinado", "definicao": "Aviso externo aceito só com assinatura HMAC válida e dentro da janela de tempo.", "fonte": "app/api/cobranca_webhook.py"},
    {"termo": "Livro de decisões", "definicao": "decision_ledger: uma linha por turno, só categorias, sem texto nem contato (D123).", "fonte": "app/domain/decision_ledger.py"},
    {"termo": "Fail-closed", "definicao": "Na dúvida, bloqueia: valor fora do template, endereço no kit, assinatura inválida.", "fonte": "docs/processos/L1/P-06-kit-divulgacao-um-clique.md"},
    {"termo": "Boundary event", "definicao": "Evento preso à borda de uma tarefa (ex.: timer de prazo) que desvia o fluxo.", "fonte": "app/web/static/fluxo/AC-02.8-conversa-parada.bpmn"},
]  # fmt: skip

CEO: Final = {
    "rotina": [
        {"frequencia": "Semanal", "acao": "Abrir o Cockpit (/operador/saude): semáforo, corrente da trilha e consumo.", "ref": "P-13"},
        {"frequencia": "Semanal", "acao": "Conferir o Pulso deste Atlas: Takeovers ativos, propostas pendentes e envelopes parados.", "ref": "P-03"},
        {"frequencia": "Semanal", "acao": "Revisar interessados do Tenant Zero e passagens comerciais.", "ref": "P-10B"},
        {"frequencia": "Mensal", "acao": "Fechar margem e custo de IA por imobiliária (livro de decisões).", "ref": "P-20"},
        {"frequencia": "Mensal", "acao": "Rodar a restauração isolada do backup e conferir RPO/RTO.", "ref": "P-21"},
        {"frequencia": "Mensal", "acao": "Revisar os alertas de consistência e decidir o próximo ciclo.", "ref": "D128"},
    ],
    "perguntas": [
        {"pergunta": "Quem decide preço, data e disponibilidade?", "resposta": "Só o banco e o código. A IA extrai intenção e escreve frases sem números (DMN-02)."},
        {"pergunta": "O que acontece com um lance no WhatsApp?", "resposta": "Vira Ficha da Proposta com template fixo; o valor nunca volta ao cliente e o corretor retorna (P-02)."},
        {"pergunta": "Como o dinheiro entra?", "resposta": "Mensalidade fixa por plano, cobrada só por link oficial com webhook assinado (P-10B, D132)."},
        {"pergunta": "Onde está o risco de LGPD?", "resposta": "Endereço e contato: endereço só para a equipe (D101), livro sem dado pessoal (D123), retenção diária (DMN-04.1)."},
        {"pergunta": "O que ainda depende de mim?", "resposta": "Preços por plano no catálogo comercial, provedor de cobrança, número na Meta e gráfica (ver Alertas)."},
    ],
    "quiz": [
        {"pergunta": "Qual regra decide se o QR da placa mostra o imóvel, semelhantes ou 404?", "opcoes": ["DMN-01", "DMN-04", "DMN-C05"], "correta": 1, "explicacao": "DMN-04 (decide_listing) roteia o link da placa."},
        {"pergunta": "Um número de cartão no chat comercial é…", "opcoes": ["repetido para confirmar", "recusado sem eco (DMN-C06)", "enviado ao provedor"], "correta": 1, "explicacao": "C06 é a primeira conferência e não repete o número."},
        {"pergunta": "Quanto dura o Takeover comercial pedido pelo interessado?", "opcoes": ["30 min", "24 h", "7 dias"], "correta": 1, "explicacao": "PAUSA = 24 h em app/workers/comercial.py."},
        {"pergunta": "O que o decision_ledger guarda?", "opcoes": ["o texto da conversa", "só categorias por turno", "nome e telefone"], "correta": 1, "explicacao": "D123: uma linha por turno, só categorias."},
        {"pergunta": "Webhook de cobrança com assinatura inválida recebe…", "opcoes": ["200 e ignora", "401", "redirect"], "correta": 1, "explicacao": "cobranca_webhook responde 401 antes de aplicar."},
    ],
    "cartoes": [
        {"titulo": "Leitura em Z", "texto": "QR/placa → triagem 24h → regra DMN → corretor fecha."},
        {"titulo": "Fatos", "texto": "Banco e código decidem; IA só conversa."},
        {"titulo": "Dinheiro", "texto": "Mensalidade fixa; cobrança só por link oficial."},
        {"titulo": "Exceção", "texto": "Na dúvida, fail-closed: 404 igual, recusa sem eco, 401."},
    ],
}  # fmt: skip

VERIFICAR_EXISTENCIA: Final = [
    {"caminho": "docs/especificacoes", "titulo": "Ficha Oficial A4 em implantação sem especificação",
     "acao": "Criar docs/especificacoes/ com a especificação da ficha antes de ativá-la.",
     "fonte": "app/domain/comercial/catalogo_comercial.yaml"},
]  # fmt: skip

LACUNAS_DO_PEDIDO: Final = [
    {"titulo": "/fluxo parado no PR #42",
     "detalhe": "O último commit em app/web/static/fluxo é o do PR #42 (1e97f83, D093–D095); "
                "os ciclos D129–D131 não têm desenho .bpmn.",
     "acao": "Ciclo de modelagem pós-deploy no gerador docs/processos/fonte/."},
]  # fmt: skip


def roteiro() -> dict[str, Any]:
    return {
        "decisoes_chave": list(DECISOES_CHAVE),
        "servicos": SERVICOS,
        "niveis": NIVEIS,
        "evolucao": EVOLUCAO,
        "as_is_to_be": AS_IS_TO_BE,
        "cenarios": CENARIOS,
        "glossario": GLOSSARIO,
        "ceo": CEO,
        "verificar_existencia": VERIFICAR_EXISTENCIA,
        "lacunas_do_pedido": LACUNAS_DO_PEDIDO,
    }
