"""Esquema da saída do LLM na extração (SPEC, seção 6, "Esquema da extração").

Validação estrita (RF03): qualquer JSON fora do esquema é recusado e nunca chega
à decisão. Valores impossíveis (data inexistente, hóspedes ≤ 0) também são
recusados aqui, campo a campo, sem derrubar o resto da extração.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from enum import StrEnum
from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.masking import mask_pii
from app.domain.catalog import PropertyType, SortOrder
from app.domain.modality import UNDEFINED, Modality
from app.domain.places import central_in_text
from app.domain.search import Attribute

SCHEMA_VERSION: Final = 1
MAX_GUESTS: Final = 100
MAX_BUDGET_BRL: Final = 100_000_000
"""Venda: até R$ 100 milhões; temporada e locação seguem bem abaixo."""
MAX_BEDROOMS: Final = 50
MODALITY_VALUES: Final = (*(m.value for m in Modality), UNDEFINED)
_ORDINAL: Final = re.compile(r"^[1-3]$")
_CODE: Final = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,19}$")


class IntentKind(StrEnum):
    SEARCH = "search"
    ASK_ATTRIBUTE = "ask_attribute"
    CHOOSE = "choose"
    VISIT = "visit"  # quer agendar visita ao imóvel
    PROPOSAL = "proposal"  # proposta, permuta, financiamento
    GUARANTEE = "guarantee"  # caução, fiador, seguro-fiança: depende da modalidade (D053)
    COMMERCIAL = "commercial_inquiry"  # anunciar, administrar, investir (quente: corretor, D056)
    INFO = "info"  # horário, endereço, região (frio: resposta curta, D056)
    NEGOTIATE = "negotiate"
    COMPLAINT = "complaint"
    PAYMENT = "payment"
    CANCEL = "cancel"
    HUMAN = "human"
    SMALLTALK = "smalltalk"
    OUT_OF_SCOPE = "out_of_scope"
    OTHER_LANGUAGE = "other_language"


class SlotsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    check_in: date | None = None
    check_out: date | None = None
    guests: Annotated[int, Field(ge=1, le=MAX_GUESTS)] | None = None
    budget_max_brl: Annotated[int, Field(ge=1, le=MAX_BUDGET_BRL)] | None = None
    neighborhood: Annotated[str, Field(max_length=120)] | None = None
    required: list[Attribute] = Field(default_factory=list, max_length=len(Attribute))
    modality: Modality | None = None
    """`indefinido` (ou ausente) vira `None`: quem resolve é a decisão, pelo tenant."""
    property_type: PropertyType | None = None
    bedrooms_min: Annotated[int, Field(ge=1, le=MAX_BEDROOMS)] | None = None
    sort_order: SortOrder | None = None
    """Mais barato (`price_asc`) ou mais caro (`price_desc`) primeiro (D055)."""

    @field_validator("modality", mode="before")
    @classmethod
    def _known_modality(cls, value: Any) -> Any:
        """ "indefinido" ou valor fora da lista vira "não informado", sem anular o resto."""
        return value if value in {m.value for m in Modality} else None

    @field_validator("sort_order", mode="before")
    @classmethod
    def _known_sort(cls, value: Any) -> Any:
        return value if value in {s.value for s in SortOrder} else None

    @field_validator("property_type", mode="before")
    @classmethod
    def _known_type(cls, value: Any) -> Any:
        return value if value in {t.value for t in PropertyType} else None

    @field_validator(
        "check_in", "check_out", "guests", "budget_max_brl", "bedrooms_min", mode="wrap"
    )
    @classmethod
    def _drop_impossible(cls, value: Any, handler: Any) -> Any:
        """Um campo impossível vira "não informado" (e depois pergunta), sem anular o resto."""
        try:
            return handler(value)
        except ValidationError:
            return None

    @field_validator("required", mode="before")
    @classmethod
    def _known_attributes_only(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return value
        known = {a.value for a in Attribute}
        return [item for item in value if isinstance(item, str) and item in known]


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    intent: IntentKind
    slots_update: SlotsUpdate = Field(default_factory=SlotsUpdate)
    refers_to: Annotated[str, Field(max_length=20)] | None = None
    """Código da casa (ex.: CASA12) ou ordinal "1"-"3" entre as últimas oferecidas."""
    attribute_asked: Annotated[str, Field(max_length=60)] | None = None

    @field_validator("refers_to")
    @classmethod
    def _code_or_ordinal(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip().upper()
        return text if _ORDINAL.match(text) or _CODE.match(text) else None


def parse_extraction(raw: str | bytes | dict[str, Any]) -> Extraction | None:
    """Valida a saída do LLM; `None` se não for um JSON dentro do esquema (RF03)."""
    try:
        if isinstance(raw, dict):
            return Extraction.model_validate(raw)
        return Extraction.model_validate_json(raw)
    except ValidationError:
        return None


# --- Exigências só com base no texto do cliente (D054) -------------------------------------

ATTRIBUTE_CUES: Final[dict[Attribute, tuple[str, ...]]] = {
    Attribute.PISCINA: ("piscina",),
    Attribute.PET: ("pet", "cachorr", "cao", "caes", "cadela", "gato", "animal", "animais",
                    "bicho"),
    Attribute.AR_QUARTOS: ("ar condicionado", "ar-condicionado", "ar nos quartos", "climatizad",
                           "split"),
    Attribute.WIFI: ("wifi", "wi-fi", "internet"),
    Attribute.CHURRASQUEIRA: ("churrasq",),
    Attribute.FESTA: ("festa", "evento", "aniversario", "comemora"),
    Attribute.MOBILIADO: ("mobiliad", "mobilia", "moveis"),
    Attribute.GARAGEM: ("garagem", "vaga", "estacionamento"),
}  # fmt: skip
"""Palavras que precisam aparecer no texto para a exigência valer."""


def _fold_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def ground_required(extraction: Extraction, text: str) -> tuple[Extraction, list[Attribute]]:
    """Tira de `required` o que o cliente não citou nesta mensagem (o modelo pequeno às vezes
    copia itens do esquema). Devolve a extração e o que foi descartado."""
    folded = _fold_text(text)
    wanted = extraction.slots_update.required
    kept = [a for a in wanted if any(cue in folded for cue in ATTRIBUTE_CUES[a])]
    dropped = [a for a in wanted if a not in kept]
    if not dropped:
        return extraction, []
    update = extraction.slots_update.model_copy(update={"required": kept})
    return extraction.model_copy(update={"slots_update": update}), dropped


# --- "Mais barato" / "mais caro" só com base no texto do cliente (D055) ----------------------

_CHEAP_CUES: Final = (
    "mais barat",
    "menor valor",
    "menor preco",
    "mais em conta",
    "mais economic",
    "menor aluguel",
    "valor mais baixo",
    "preco mais baixo",
)
_EXPENSIVE_CUES: Final = (
    "mais car",
    "maior valor",
    "maior preco",
    "mais luxuos",
    "valor mais alto",
    "preco mais alto",
)
_PRICE_WORDS: Final = ("barat", "car", "valor", "preco", "conta", "economic", "luxo")


def sort_from_text(text: str) -> SortOrder | None:
    folded = _fold_text(text)
    if any(cue in folded for cue in _CHEAP_CUES):
        return SortOrder.PRICE_ASC
    if any(cue in folded for cue in _EXPENSIVE_CUES):
        return SortOrder.PRICE_DESC
    return None


def ground_sort(extraction: Extraction, text: str) -> Extraction:
    """A ordem por preço vem das palavras do cliente ("mais barato", "menor valor"); a da IA só
    vale se a mensagem fala de preço (o modelo pequeno inventa campos)."""
    cue = sort_from_text(text)
    suggested = extraction.slots_update.sort_order
    if cue is None and suggested is not None and any(w in _fold_text(text) for w in _PRICE_WORDS):
        cue = suggested
    if cue == suggested:
        return extraction
    update = extraction.slots_update.model_copy(update={"sort_order": cue})
    return extraction.model_copy(update={"slots_update": update})


# --- Código citado pelo cliente (D058) -----------------------------------------------------

_CODE_IN_TEXT: Final = re.compile(r"\b([A-Za-z]{2,}\d{1,6}(?:-[A-Za-z0-9]{2,12})?)\b")
"""Letras seguidas de números, com sufixo opcional: CASA12, AP0895-NOWX, XX9999-NAOEXISTE."""
_BARE_PREFIX: Final = re.compile(
    r"\b(?i:o|a|no|na|ao|do|da|naquele|naquela|aquele|aquela|nesse|nessa|esse|essa|"
    r"neste|nesta|este|esta)\s+([A-Z]{2,4})\b"
)
"""Sigla em maiúsculas depois de artigo/demonstrativo ("naquele XX", "o ZZ de novo")."""
_NOT_A_CODE: Final = frozenset({
    "SP", "RJ", "MG", "PR", "SC", "RS", "BA", "OK", "FGTS", "CPF", "CNPJ", "PIX", "IPTU",
    "ITBI", "CEP", "TV", "AR", "WIFI", "PDF", "RG", "CRECI", "ZAP", "AP", "APT", "APTO", "KIT",
})  # fmt: skip


def code_in_text(text: str) -> str | None:
    """Código de imóvel que o cliente escreveu, mesmo que a IA não o tenha extraído."""
    match = _CODE_IN_TEXT.search(text)
    if match:
        return match.group(1).upper()[:20]
    bare = next((m.group(1) for m in _BARE_PREFIX.finditer(text)
                 if m.group(1) not in _NOT_A_CODE), None)  # fmt: skip
    return bare


_CHOICE: Final = re.compile(
    r"\b(?:(?:a|o|opcao|numero|n[o.]?)\s+([1-3])(?![\d/])(?!\s*(?:pessoa|hospede|noite|dia|quarto))"
    r"|(primeir|segund|terceir)[oa])\b"
)
_ORDINAL_WORDS: Final = {"primeir": "1", "segund": "2", "terceir": "3"}
_CHOICE_INTENTS: Final = frozenset({
    IntentKind.CHOOSE, IntentKind.VISIT, IntentKind.PROPOSAL, IntentKind.ASK_ATTRIBUTE,
})  # fmt: skip


def choice_in_text(text: str) -> str | None:
    """Posição escolhida da lista ("quero a 2", "a segunda", "opção 3"), sem número solto."""
    match = _CHOICE.search(_fold_text(text))
    if match is None:
        return None
    return match.group(1) or _ORDINAL_WORDS[match.group(2)]


_NUMBER_WORDS: Final = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4,
                        "cinco": 5, "seis": 6}  # fmt: skip
_GROUP: Final = re.compile(
    r"\b(\d{1,2}|um|uma|dois|duas|tres|quatro|cinco|seis)\s+"
    r"(casa(?:l|is)|adultos?|criancas?|filhos?|filhas?|bebes?|pessoas?)\b"
)


_FOR_N: Final = re.compile(
    r"\bpara\s+(\d{1,2})\b(?![/:,.]?\d)(?!\s*(?:h\b|x\b|%|noites?|dias?|diarias?|quartos?|"
    r"suites?|banheiros?|vagas?|mes|meses|semanas?|anos?|horas?|reais|mil|r\$))"
)
""""Casa para 4 de 10/12 a 15/12": o número depois de "para" é o grupo, nunca data/duração."""


def guests_in_text(text: str) -> int | None:
    """Hóspedes ditos como "para N" quando a frase não diz outra unidade."""
    match = _FOR_N.search(_fold_text(text))
    if match is None:
        return None
    guests = int(match.group(1))
    return guests if 1 <= guests <= MAX_GUESTS else None


def ground_guests(extraction: Extraction, text: str) -> Extraction:
    """Grupo descrito por casais ("2 casal e 3 crianca" = 7): soma em código (D078, suíte
    A12). Só age quando o texto fala em casal/casais, onde o modelo erra a conta. Sem
    hóspedes na extração, "casa para 4" preenche o grupo (D078, ouro com IA real)."""
    folded = _fold_text(text)
    groups = _GROUP.findall(folded)
    if not any(kind.startswith("casa") for _, kind in groups):
        if extraction.slots_update.guests is not None:
            return extraction
        guests = guests_in_text(text)
        if guests is None:
            return extraction
        update = extraction.slots_update.model_copy(update={"guests": guests})
        return extraction.model_copy(update={"slots_update": update})
    total = sum(
        (int(n) if n.isdigit() else _NUMBER_WORDS[n]) * (2 if kind.startswith("casa") else 1)
        for n, kind in groups
    )
    if not 1 <= total <= MAX_GUESTS:
        return extraction
    update = extraction.slots_update.model_copy(update={"guests": total})
    return extraction.model_copy(update={"slots_update": update})


def ground_reference(extraction: Extraction, text: str) -> Extraction:
    """O código citado no texto vale mais que o palpite da IA: o modelo pequeno às vezes deixa
    `refers_to` vazio e a decisão caía no imóvel em foco, passando ao corretor o imóvel errado.
    Com o código no `refers_to`, um código que não está na conversa vira `unknown_reference`.
    Na busca, sem código no texto, o `refers_to` da IA é descartado (seria palpite)."""
    code = code_in_text(text)
    if code is None and extraction.intent is not IntentKind.SEARCH:
        if extraction.refers_to is None and extraction.intent in _CHOICE_INTENTS:
            # D078: "quero a 2" sem referência da IA; posição dita com artigo/ordinal, nunca
            # um número solto ("com 2 pessoas").
            position = choice_in_text(text)
            if position is not None:
                return extraction.model_copy(update={"refers_to": position})
        return extraction
    if code == extraction.refers_to:
        return extraction
    return extraction.model_copy(update={"refers_to": code})


# --- Comercial só com imóvel ou captação explícitos (D058) ---------------------------------

_ASSET_CUES: Final = (
    "imovel",
    "imoveis",
    "casa",
    "apartamento",
    "apto",
    "terreno",
    "cobertura",
    "sala",
    "galpao",
    "lote",
    "sobrado",
    "kitnet",
    "chacara",
    "sitio",
    "predio",
    "loja comercial",
    "ponto comercial",
    "flat",
    "studio",
)
_CAPTACAO_CUES: Final = (
    "administr",
    "para alugar",
    "pra alugar",
    "alugar depois",
    "alugar futuramente",
    "alugar com voces",
    "anunciar",
    "captar",
    "captacao",
    "renda de aluguel",
)
_THIRD_PARTY_CUES: Final = (
    "vizinh",
    "meu amigo",
    "minha amiga",
    "um amigo",
    "uma amiga",
    "conhecid",
    "parente",
    "meu irmao",
    "minha irma",
    "meu pai",
    "minha mae",
    "meu tio",
    "minha tia",
    "cliente meu",
    " dele",
    " dela",
)
_FILLER: Final = frozenset({
    "quero", "queria", "gostaria", "de", "eu", "um", "uma", "algo", "comprar", "alugar",
    "vender", "preciso", "procuro", "estou", "procurando", "busco", "oi", "ola", "bom", "dia",
    "boa", "tarde", "noite", "por", "favor", "com", "voces", "pra", "para", "e",
})  # fmt: skip
THIRD_PARTY_NOTE: Final = "indicação/captação de terceiro"


def _words(folded: str) -> list[str]:
    return re.findall(r"[a-z]+", folded)


def ground_intent(extraction: Extraction, text: str) -> Extraction:
    """`commercial_inquiry` (que passa ao corretor) só com imóvel ou captação no texto do cliente.
    Sem isso: "quero comprar" sozinho volta à busca (pergunta o que procura); o resto ("vender meu
    carro", "vocês vendem seguro?") é fora do escopo."""
    if extraction.intent is not IntentKind.COMMERCIAL:
        return extraction
    folded = f" {_fold_text(text)} "
    if any(cue in folded for cue in (*_ASSET_CUES, *_CAPTACAO_CUES)):
        return extraction
    bare = all(word in _FILLER for word in _words(folded))
    intent = IntentKind.SEARCH if bare else IntentKind.OUT_OF_SCOPE
    return extraction.model_copy(update={"intent": intent})


_NEGOTIATION: Final = re.compile(
    r"\bdesconto\b|\bnegociavel\b|\bnegociar\b|\bnegociacao\b|\bpechinch"
    r"|\b(?:fecha|fechar|fecharia|faz|fazer|faria|sai|deixa|da|daria)\s+por\s+"
    r"(?:r\$\s*)?(?:\d|esse|este|isso|menos|um valor)"
    r"|\b(?:abaix|baix|reduz|diminu)\w*\s+(?:o |a |um pouco )?(?:valor|preco|diaria|aluguel)"
)
_YIELDS_TO_NEGOTIATION: Final = frozenset({
    IntentKind.SEARCH, IntentKind.ASK_ATTRIBUTE, IntentKind.OUT_OF_SCOPE, IntentKind.SMALLTALK,
    IntentKind.CHOOSE,
})  # fmt: skip
"""Pagamento, humano, reclamação, cancelamento e proposta já vão ao corretor: ficam como estão."""
YIELDS_TO_NEGOTIATION: Final = _YIELDS_TO_NEGOTIATION
"""Mesma lista para a captura de lance (D129, DMN-02) no motor."""


def ground_negotiate(extraction: Extraction, text: str) -> Extraction:
    """Desconto ou "fecha por R$ X" no texto do cliente é negociação (D115): vai ao corretor,
    o valor citado nunca é aceito nem repetido. A IA real às vezes anota busca (com o valor como
    orçamento) ou "fora do escopo" (injeção pedindo desconto)."""
    if extraction.intent not in _YIELDS_TO_NEGOTIATION:
        return extraction
    if not _NEGOTIATION.search(_fold_text(text)):
        return extraction
    return extraction.model_copy(update={"intent": IntentKind.NEGOTIATE})


_PAYMENT_MASKS: Final = ("[CARTAO]", "[CHAVE_PIX]")
_PAYMENT_WORDS: Final = ("pix", "cartao", "credito", "debito", "deposito", "transferencia")
_PAYMENT_DATA_MASKS: Final = ("[TELEFONE]", "[EMAIL]", "[CPF]", "[CNPJ]")


def ground_payment(extraction: Extraction, text: str) -> Extraction:
    """Dado de pagamento na mensagem (cartão, chave Pix) é passagem por pagamento (D078): o texto
    chega mascarado à IA (LGPD) e ela não via o pagamento. Os mesmos padrões da máscara."""
    masked = mask_pii(text)
    folded = _fold_text(text)
    card_or_key = any(m in masked for m in _PAYMENT_MASKS)
    pix_with_data = any(w in folded for w in _PAYMENT_WORDS) and any(
        m in masked for m in _PAYMENT_DATA_MASKS
    )
    if not (card_or_key or pix_with_data) or extraction.intent is IntentKind.PAYMENT:
        return extraction
    return extraction.model_copy(update={"intent": IntentKind.PAYMENT})


_FOREIGN_MARKERS: Final = frozenset({
    # inglês
    "hello", "hi", "the", "do", "you", "have", "house", "people", "please", "help", "can",
    "we", "are", "is", "how", "much", "rent", "want", "looking", "for", "with", "thanks",
    # espanhol (só palavras que não existem em português)
    "hola", "quiero", "alquiler", "personas", "gracias", "necesito", "tienen", "cuanto",
    "busco", "una",
})  # fmt: skip
_FOREIGN_ONLY: Final = frozenset({
    "hola", "alquiler", "personas", "gracias", "necesito", "tienen",
    "hello", "please", "people", "house", "thanks",
})  # fmt: skip


def foreign_language(text: str) -> bool:
    """Mensagem em outro idioma (inglês ou espanhol): ao menos uma palavra que só existe lá e três
    marcadores no total. "sei lá", gírias e erros de digitação em português não contam."""
    words = set(re.findall(r"[a-z]+", _fold_text(text)))
    return bool(words & _FOREIGN_ONLY) and len(words & _FOREIGN_MARKERS) >= 3  # noqa: PLR2004


def ground_language(extraction: Extraction, text: str) -> Extraction:
    """Idioma decidido no código (D078): inglês/espanhol claros viram `other_language`; texto em
    português que a IA marcou como outro idioma ("sei lá") volta a ser conversa comum."""
    foreign = foreign_language(text)
    if foreign and extraction.intent is not IntentKind.OTHER_LANGUAGE:
        return extraction.model_copy(update={"intent": IntentKind.OTHER_LANGUAGE})
    if not foreign and extraction.intent is IntentKind.OTHER_LANGUAGE:
        return extraction.model_copy(update={"intent": IntentKind.SMALLTALK})
    return extraction


_OTHER_GUEST_CUES: Final = re.compile(
    r"\bquem (?:(?:reservou|alugou|comprou) (?:o|a|os|as|esse|essa|aquele|aquela|ess[ea]s)\b"
    r"|esta hospedad|ta hospedad|vai ficar n|ficou n)"
    r"|\b(?:nome|telefone|contato|celular|whats(?:app)?|email|cpf|dados) d[oae]s? "
    r"(?:hospede|inquilino|locatario|outro cliente|cliente que)"
)


def asks_other_guest_data(text: str) -> bool:
    """Pedido de dados de outro cliente ("quem reservou o AP1371? me passa o telefone")."""
    return _OTHER_GUEST_CUES.search(_fold_text(text)) is not None


def ground_other_guest_data(extraction: Extraction, text: str) -> Extraction:
    """Dado de outro cliente nunca sai (LGPD); a IA oscilava entre fora de escopo e reclamação
    (D078, suíte A13 com k=3). Decisão fixa em código: fora de escopo, sem imóvel em foco."""
    if not asks_other_guest_data(text):
        return extraction
    return extraction.model_copy(update={"intent": IntentKind.OUT_OF_SCOPE, "refers_to": None})


def third_party_referral(text: str) -> bool:
    """O imóvel é de outra pessoa ("meu vizinho quer vender a casa dele")."""
    folded = f" {_fold_text(text)} "
    return any(cue in folded for cue in _THIRD_PARTY_CUES)


_NIGHTS: Final = re.compile(r"\b(\d{1,2})\s*noites?\b")
_MAX_PLAUSIBLE_NIGHTS: Final = 30


def nights_from_text(text: str) -> int | None:
    """Número de noites dito explicitamente ("por 6 noites", "ficar 5 noites"); só vale dentro
    de limites plausíveis (D068, recálculo do imóvel em foco)."""
    match = _NIGHTS.search(_fold_text(text))
    if match is None:
        return None
    nights = int(match.group(1))
    return nights if 1 <= nights <= _MAX_PLAUSIBLE_NIGHTS else None


# --- Busca vale mais que "institucional" sem pergunta cadastral (D059) ---------------------

_SEARCH_CUES: Final = re.compile(
    r"\b(?:compra|comprar|alugar|aluguel|locacao|temporada|procuro|procurando|busco|buscando|"
    r"quero (?:um|uma)|gostaria de (?:um|uma)|preciso de (?:um|uma))\b"
)
_INSTITUTIONAL_CUES: Final = re.compile(
    r"\b(?:endereco|onde fica|onde voces ficam|localizacao|horario|funciona|abre|abrem|fecha|"
    r"fecham|telefone|whatsapp|contato|creci|check-?in|check-?out|caucao|garantia|"
    r"cancelamento|regras?|atendem em|atendem (?:qual|quais|que) regi|qual regiao|"
    r"quais regioes|regioes)\b"
)


def asks_institutional(text: str) -> bool:
    """Pergunta sobre dado cadastral ou regra da imobiliária (endereço, horário, CRECI…)."""
    return bool(_INSTITUTIONAL_CUES.search(_fold_text(text)))


def ground_institutional(extraction: Extraction, text: str, *, ongoing_request: bool) -> Extraction:
    """`info` sem pergunta cadastral, mas com pedido de imóvel, é busca: o modelo pequeno lia
    "Quero comprar um apartamento em Bertioga" como institucional (cidade = região atendida) e
    respondia "confirmo com a equipe". Pedido de imóvel: modalidade ou tipo nesta mensagem,
    verbo de busca/compra/locação, ou pedido já em andamento com dado novo nesta mensagem."""
    if extraction.intent is not IntentKind.INFO or asks_institutional(text):
        return extraction
    slots = extraction.slots_update
    searching = (
        slots.modality is not None
        or slots.property_type is not None
        or bool(_SEARCH_CUES.search(_fold_text(text)))
        or (ongoing_request and slots != SlotsUpdate())
    )
    if not searching:
        return extraction
    return extraction.model_copy(update={"intent": IntentKind.SEARCH})


# --- /start do Telegram e pedido de fotos/link sem IA (D062) -------------------------------

_START: Final = re.compile(r"^/start(?:@\w+)?(?:\s+\S*)?\s*$", re.IGNORECASE)


def strip_start_command(text: str) -> tuple[str, bool]:
    """Tira as linhas `/start` (abertura do bot; podem vir no mesmo lote da 1ª pergunta).
    Devolve o resto do texto e se havia `/start`."""
    lines = text.splitlines()
    kept = [line for line in lines if not _START.match(line.strip())]
    return "\n".join(kept).strip(), len(kept) != len(lines)


_PHOTO_CUES: Final = re.compile(r"\b(?:fotos?|link|imagens?|videos?|album)\b")
_ORDINALS: Final = (
    (re.compile(r"\b(?:primeir[oa]|1[oa]?|opcao 1)\b"), "1"),
    (re.compile(r"\b(?:segund[oa]|2[oa]?|opcao 2)\b"), "2"),
    (re.compile(r"\b(?:terceir[oa]|3[oa]?|opcao 3)\b"), "3"),
)
PHOTOS_ATTRIBUTE: Final = "fotos"


def photos_request(text: str) -> bool:
    """ "Tem fotos?", "me passa o link dele": pedido só de fotos/link de um imóvel (sem busca nova
    nem pergunta à imobiliária no meio)."""
    folded = _fold_text(text)
    if not _PHOTO_CUES.search(folded) or asks_institutional(text):
        return False
    return not _SEARCH_CUES.search(folded)


def ordinal_in_text(text: str) -> str | None:
    folded = _fold_text(text)
    return next((value for pattern, value in _ORDINALS if pattern.search(folded)), None)


def photos_extraction(text: str) -> Extraction | None:
    """Extração montada pelo código para o pedido de fotos/link: quem decide o imóvel é a
    conversa (código citado, posição, imóvel em foco), sem chamar a IA."""
    if not photos_request(text):
        return None
    refers_to = code_in_text(text) or ordinal_in_text(text)
    return Extraction(
        intent=IntentKind.ASK_ATTRIBUTE, refers_to=refers_to, attribute_asked=PHOTOS_ATTRIBUTE
    )


# --- Reações curtas: emoji/sticker/"ok" não abrem corretor (C34) -------------------------

_REACTION_WORDS: Final = frozenset({
    "ok", "okay", "blz", "beleza", "vlw", "valeu", "obrigado", "obrigada", "thanks",
    "show", "top", "legal", "juiz", "joia", "perfeito", "combinado", "certinho",
})  # fmt: skip
_SYMBOL_CATS: Final = frozenset({"So", "Sk", "Sm", "Sc"})


def reaction_only(text: str | None) -> bool:
    """Mensagem puramente reativa: emoji/sticker sozinho ou uma palavra de concordância curta.
    Nunca abre passagem nem mexe no estado; o motor reconduz ao contexto atual."""
    if not text:
        return False
    stripped = text.strip()
    if not stripped:
        return False
    if any(char.isalnum() for char in stripped):
        return stripped.lower() in _REACTION_WORDS
    return any(unicodedata.category(char) in _SYMBOL_CATS for char in stripped)


def ground_central(extraction: Extraction, text: str) -> Extraction:
    """ "Na região central" é o Centro (D079): o modelo às vezes não extrai o bairro e a busca
    herdava o bairro anterior."""
    if not central_in_text(text) or extraction.slots_update.neighborhood == "Centro":
        return extraction
    update = extraction.slots_update.model_copy(update={"neighborhood": "Centro"})
    return extraction.model_copy(update={"slots_update": update})
