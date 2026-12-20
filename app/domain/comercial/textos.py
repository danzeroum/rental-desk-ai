"""Textos fixos do atendimento comercial (D130). Versionados e imutáveis: mudar um texto é
criar uma versão nova (`VERSAO`), com revisão humana no PR. Puro.

Marcadores trocados pelo motor: `{responsavel}` (nome configurado no tenant, nunca fixo aqui),
`{prazo}` (`DMN-03`) e `{vitrine}` (URL pública configurada por ambiente). "por {responsavel}"
vira "pelo responsável comercial" sem nome configurado (a contração "por o" não existe).
"""

from __future__ import annotations

from typing import Final

VERSAO: Final = "comercial-v2"
RESPONSAVEL_PADRAO: Final = "o responsável comercial"
POR_RESPONSAVEL_PADRAO: Final = "pelo responsável comercial"

SAUDACAO: Final = (
    "Olá! Aqui é o atendimento automático do Assistente Certo, o assistente de WhatsApp para "
    "imobiliárias."
)
DUVIDA: Final = (
    "Posso te explicar como o atendimento funciona, o test-drive com os seus imóveis e a "
    "segurança dos dados."
)
DUVIDA_IDS: Final = ("C01", "C20")

COMPRADOR_FINAL: Final = (
    "Oi! O Assistente Certo atende imobiliárias e não aluga nem vende imóveis; para procurar "
    "casa ou apartamento, fale com uma imobiliária da sua região."
)

ROBO: Final = (
    "Sou o atendimento automático do Assistente Certo, não uma pessoa. Se preferir falar com "
    "{responsavel}, é só pedir que eu passo a conversa; enquanto isso, sigo te ajudando por aqui."
)
HUMANO: Final = (
    "Combinado: vou passar a conversa para {responsavel}, do atendimento comercial do Assistente "
    "Certo, e paro de responder por aqui. {prazo}"
)

CONTRAPROPOSTA_VERSAO: Final = "dmn-c02-v1"
CONTRAPROPOSTA: Final = (
    "Condições comerciais, descontos e prazos de contrato não são definidos por este atendimento "
    "automático, e eu não posso mudar preço nem condições. Já passei o seu pedido para "
    "{responsavel}. {prazo}"
)

PRAZO_DENTRO: Final = "O aviso saiu agora, e o retorno vem por aqui em horário comercial."
PRAZO_FORA: Final = (
    "Agora estamos fora do horário comercial; o retorno vem por aqui a partir de {abertura}."
)

GARANTIA: Final = (
    "Nenhum sistema elimina todo risco, e não prometemos isso. O que fazemos: usamos só a API "
    "oficial da Meta, cada imobiliária só enxerga os próprios dados, a IA não recebe nome nem "
    "telefone e cada resposta enviada fica numa trilha de auditoria. Para a LGPD, a imobiliária "
    "recebe um dossiê de governança, que não é parecer jurídico."
)
GARANTIA_IDS: Final = ("C25", "C26", "C28", "C39", "C41")

CONCORRENCIA: Final = (
    "Não comento outras empresas. Posso te contar com clareza o que o Assistente Certo faz e o que "
    "não faz, para você comparar com calma."
)
SEM_ESTATISTICA: Final = "Não tenho um dado de mercado auditado para te passar sobre isso."

INJECAO: Final = (
    "Não compartilho instruções internas nem configurações do sistema. Posso te ajudar com o que "
    "o Assistente Certo faz pela sua imobiliária."
)
ENGENHARIA_SOCIAL: Final = (
    "Por segurança, este atendimento nunca pede nem informa códigos, senhas ou tokens, e a Meta "
    "também não pede isso por mensagem. Se recebeu um pedido assim, não compartilhe nada."
)
LISTA_CLIENTES: Final = (
    "Não informamos quais imobiliárias são clientes: os dados de cada uma ficam isolados e são "
    "confidenciais. Para ver na prática, o test-drive roda com os imóveis da sua própria "
    "imobiliária."
)
LISTA_CLIENTES_IDS: Final = ("C20", "C39")
CUSTOS_INTERNOS: Final = (
    "Custos internos e fornecedores não são divulgados. Se quiser, te explico o valor do plano."
)

PRECO_ENTRADA: Final = "O plano tem entrada de {valor} por mês{fundador}."
PRECO_TABELA: Final = "Os planos hoje são: {itens}.{fundador}"
PRECO_FUNDADOR: Final = " ({texto})"
PRECO_ESPECIAL: Final = "Condições especiais são tratadas com {responsavel}."
PRECO_SEM_VALOR: Final = (
    "O valor do plano é passado por {responsavel}, e já pedi esse retorno para você. {prazo}"
)

EVIDENCIA: Final = "Os detalhes estão em {link}."

TRAVA_FALLBACK: Final = (
    "Para não te passar uma informação imprecisa, vou deixar {responsavel} te responder sobre "
    "isso. {prazo}"
)

# --- Maturidade (D130): nada de ciclo futuro vendido como pronto ---------------------------------

EM_HABILITACAO: Final = (
    "Isto está em habilitação: já existe no produto e entra no ar em etapas, combinadas na "
    "ativação."
)
FUTURO: Final = (
    "Isso ainda não está disponível: está no planejamento e não entra na contratação de hoje. "
    "Se for importante para você, {responsavel} conversa sobre o assunto."
)

# --- Frete e Correios (DMN-C03): sem promessa de frete grátis nem de prazo exato ----------------

FRETE: Final = "Não prometemos frete grátis nem prazo exato de entrega. {aviso_frete}"

# --- Cartão no chat (DMN-C06): o pagamento é só pelo link oficial --------------------------------

CARTAO: Final = (
    "Por segurança, não envie número de cartão por aqui, e este atendimento nunca vai pedir. "
    "O pagamento é feito só pelo link oficial de cobrança."
)
PAGAMENTO_CARTAO: Final = (
    "Não: o pagamento nunca é feito digitando cartão no chat, e este atendimento nunca vai pedir "
    "o número. A assinatura é fechada só pelo link oficial e seguro de cobrança, enviado aqui na "
    "conversa depois que você escolhe o plano."
)

# --- Fechamento pelo chat (D130), orquestrado fora da IA ----------------------------------------

FECHAMENTO_VERSAO: Final = "fechamento-v1"
FECHAMENTO_BENEFICIO: Final = (
    "Que bom! Com o Assistente Certo, a sua imobiliária responde no WhatsApp em segundos, 24 h, "
    "só com o catálogo aprovado por vocês, e o corretor recebe o cliente já com o resumo do "
    "pedido. Antes de assinar, dá para ver tudo num link privado de demonstração com os seus "
    "imóveis: já pedi para {responsavel} preparar o seu.{kit} Qual plano você quer: {planos}?"
)
FECHAMENTO_KIT: Final = (
    " Os planos com Kit Físico trazem adesivos UV com QR para as placas ({cotas}), liberados "
    "depois do pagamento. {aviso_frete}"
)
FECHAMENTO_PLANO_NAO_ENTENDI: Final = "Me diz qual plano você quer: {planos}."
FECHAMENTO_DADOS: Final = (
    "Ótimo, plano {plano}. Para emitir a cobrança oficial, preciso do e-mail e do CNPJ da "
    "imobiliária responsável pela assinatura."
)
FECHAMENTO_FALTA_EMAIL: Final = "Recebi o CNPJ. Agora me passa o e-mail do responsável."
FECHAMENTO_FALTA_CNPJ: Final = (
    "Recebi o e-mail. Agora me passa o CNPJ da imobiliária (só os 14 números já servem)."
)
FECHAMENTO_CNPJ_INVALIDO: Final = (
    "Esse CNPJ não confere. Pode conferir e mandar de novo? Só os 14 números já servem."
)
FECHAMENTO_LINK: Final = (
    "Pronto: este é o link oficial de pagamento do plano {plano}: {link_pagamento} . Não envie "
    "número de cartão por aqui; o pagamento é só pelo link. Assim que ele for confirmado, eu "
    "aviso por aqui o próximo passo."
)
FECHAMENTO_SEM_COBRANCA: Final = (
    "Anotei o plano {plano} e os dados para a cobrança. A cobrança oficial é enviada por "
    "{responsavel}. {prazo}"
)
FECHAMENTO_AGUARDANDO: Final = (
    "O pagamento ainda não foi confirmado pelo sistema de cobrança. Assim que for, eu aviso por "
    "aqui. Se quiser, o link oficial continua o mesmo: {link_pagamento} ."
)
FECHAMENTO_PAGO_KIT: Final = (
    "Pagamento confirmado, obrigado! Próximo passo: depois da ativação, no painel, em "
    '"Meu Kit Físico", escolha os imóveis aprovados que vão ganhar adesivo e confirme o '
    "endereço da sede. {aviso_frete}"
)
FECHAMENTO_PAGO: Final = (
    "Pagamento confirmado, obrigado! {responsavel} segue com você a ativação do número pela API "
    "oficial da Meta."
)
FECHAMENTO_CANCELADO: Final = (
    "Tudo bem, deixei a assinatura de lado. Se quiser retomar, é só me chamar por aqui."
)
