"""Textos fixos do atendimento comercial (D128). Versionados e imutáveis: mudar um texto é
criar uma versão nova (`VERSAO`), com revisão humana no PR. Puro.

Marcadores trocados pelo motor: `{responsavel}` (nome configurado no tenant, nunca fixo aqui),
`{prazo}` (`DMN-03`) e `{vitrine}` (URL pública configurada por ambiente).
"""

from __future__ import annotations

from typing import Final

VERSAO: Final = "comercial-v1"
RESPONSAVEL_PADRAO: Final = "o responsável comercial"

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
