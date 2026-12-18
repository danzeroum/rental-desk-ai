"""Dossiê LGPD & Governança por imobiliária (D120). Puro, sem I/O.

Monta, a partir dos fatos lidos do banco e da configuração efetiva (`app/workers/lgpd_dossier.py`),
o objeto canônico que vira o HTML imprimível (A4, até 2 páginas) e o JSON auditável. Regras:

- **Todo texto fixo mora aqui** (constantes abaixo): o template e o JSON só repetem estas frases.
  Mudou uma frase? É aqui, e o teste da régua regulatória confere de novo.
- **Lacuna é dita, não preenchida:** campo ausente vira "Não configurado", "Em implantação",
  "Nenhum registro", "Indisponível no painel (atendimento operacional)" ou "Não declarado na
  configuração da aplicação".
- **Zero dado pessoal:** nenhum telefone, nome, e-mail, IP ou texto de conversa; nenhum endereço
  ou CEP de imóvel (D101); nenhuma URL de feed nem segredo. A trilha de governança passa por uma
  lista fechada de tipos de evento e de campos (`GOVERNANCE_EVENTS`); o resto é descartado.
- **`dossier_sha256`** é o SHA-256 do JSON canônico (`sort_keys=True`) de tudo que é fato do
  estado, **sem** `gerado_em` e o carimbo de frescor: o mesmo estado dá o mesmo hash.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from app.core.config import TIMEZONE
from app.domain.actor_mask import mask_actor
from app.domain.modality import LABELS as MODALITY_LABELS
from app.domain.modality import ORDER as MODALITY_ORDER

FORMAT: Final = "dossie-lgpd/1"
MAX_EVENTS: Final = 10
SHORT_HASH: Final = 12
DATE_FORMAT: Final = "%d/%m/%Y %H:%M"

# --- Textos fixos (revisão literal: o PR cola estes blocos verbatim) -----------------------

TITLE: Final = "Dossiê LGPD e Governança"
PURPOSE: Final = (
    "Este dossiê descreve, com dados lidos do próprio sistema, como o assistente de atendimento "
    "trata dados nesta imobiliária: o que está configurado, quem aprovou o catálogo, por quanto "
    "tempo os dados ficam guardados e o que fica sob decisão da imobiliária. Serve para a "
    "avaliação dos sócios e do jurídico e para revisões de governança."
)
NOT_LEGAL_OPINION: Final = (
    "Este documento é um relatório técnico-operacional e não constitui parecer jurídico."
)
FRESHNESS: Final = "Este documento reflete o estado aferido em {momento} (horário de Brasília)."
REISSUE: Final = (
    "Reemitir após alterações de catálogo, perfil institucional ou configuração: o dossiê não "
    "se atualiza sozinho depois de impresso ou baixado."
)
HASH_NOTE: Final = (
    "O código de verificação (SHA-256) muda sempre que muda algum fato do estado aqui descrito; "
    "duas emissões com o mesmo código descrevem o mesmo estado."
)

SECTIONS: Final = {
    "identificacao": (
        "1. Identificação e situação",
        "Dados institucionais cadastrados pela imobiliária e situação atual do atendimento.",
    ),
    "governanca_catalogo": (
        "2. Catálogo e decisão humana",
        "A máquina trabalha, a imobiliária decide: só o catálogo aprovado por uma pessoa vai ao "
        "ar, e os fatos da resposta vêm dele, não da inteligência artificial.",
    ),
    "privacidade": (
        "3. Privacidade, dados tratados, subprocessadores, retenção e direitos do titular",
        "O que o assistente trata, com quem, por quanto tempo e como o titular exerce os direitos.",
    ),
    "trilha_governanca": (
        "4. Trilha recente de governança",
        "Últimos eventos de governança registrados na trilha de auditoria (só inclusão, "
        "encadeada por hash). Mostra o papel de quem agiu, nunca nome ou e-mail.",
    ),
    "limites_e_responsabilidades": (
        "5. Limites declarados e responsabilidade compartilhada",
        "O que o software faz por conta própria e o que depende de decisão da imobiliária.",
    ),
}

ROLES_NOTE: Final = (
    "Papéis no tratamento de dados: os textos-base do produto (especificação, seção 9, e "
    "política de privacidade da plataforma) indicam a imobiliária como controladora e a "
    "plataforma como operadora. Esses textos ainda dependem de revisão jurídica, e não há "
    "contrato de tratamento de dados (DPA) assinado registrado no produto: a definição formal "
    "dos papéis cabe ao contrato entre as partes."
)
SYSTEM_CONTROLS: Final = (
    "Isolamento de cada imobiliária no banco de dados (RLS por tenant_id) e filtro na aplicação.",
    "Catálogo só vai ao ar depois de aprovado por uma pessoa; a importação gera rascunho.",
    "Valores, datas, disponibilidade e capacidade calculados pelo código a partir do catálogo "
    "aprovado; a inteligência artificial não decide esses fatos.",
    "Frases da inteligência artificial conferidas por um validador antes do envio.",
    "Nome e telefone do cliente não vão à inteligência artificial; CPF, cartão, e-mail e chave "
    "Pix são mascarados no texto e nos registros técnicos.",
    "Endereço exato e CEP dos imóveis ficam só para a equipe; o cliente vê o bairro.",
    "Trilha de auditoria só de inclusão, encadeada por hash, sem telefone nem texto do cliente.",
    "Retenção e expurgo automáticos nos prazos da seção 3.",
)
AGENCY_DECISIONS: Final = (
    "Finalidade do tratamento e base legal de cada uso dos dados.",
    "Conteúdo do aviso de privacidade publicado aos clientes.",
    "Revisão e aprovação da planilha ou do feed antes de cada versão ir ao ar.",
    "Atendimento depois da passagem ao corretor, inclusive o que a equipe combina com o cliente.",
    "Resposta aos pedidos dos titulares, com as ferramentas do painel ou por atendimento.",
    "Contratos com clientes e proprietários e uso do número de WhatsApp conforme as regras "
    "da Meta.",
)

# Estados vazios e lacunas (transparência sobre limites é requisito, não defeito)
NOT_CONFIGURED: Final = "Não configurado"
ONBOARDING_GAP: Final = "Em implantação"
NO_RECORD: Final = "Nenhum registro"
NO_APPROVED_CATALOG: Final = "Nenhum catálogo aprovado"
UNAVAILABLE_PANEL: Final = "Indisponível no painel (atendimento operacional)"
NOT_DECLARED: Final = "Não declarado na configuração da aplicação"
SIMULATED_PROVIDER: Final = "Não configurado (provedor simulado neste ambiente)"

HOSTING_NOTE: Final = (
    "A localização do servidor e do backup não é uma configuração da aplicação: depende da "
    "instalação contratada. A especificação do produto prevê servidor no Brasil; o sistema não "
    "afere isso."
)
INTERNATIONAL_NOTE: Final = (
    "Provedores de mensageria, inteligência artificial e transcrição podem tratar dados fora do "
    "Brasil; a lista de países fica no contrato de tratamento de dados entre as partes."
)
DATA_CATEGORIES: Final = (
    "Mensagens do atendimento (texto e transcrição de áudio) para responder ao pedido do cliente.",
    "Identificador do canal do cliente (telefone do WhatsApp, chat do Telegram ou código da "
    "sessão do chat do site) e nome do perfil, guardados no banco da imobiliária.",
    "Imagens trocadas na conversa, sem metadados de câmera e localização.",
    "Dados da equipe da imobiliária: nome, e-mail, WhatsApp (só com aceite) e registros de acesso.",
    "Para a inteligência artificial vai só o texto da mensagem, sem nome e sem telefone, com "
    "CPF, cartão, e-mail e chave Pix mascarados.",
)
TEST_DRIVE_NOTE: Final = (
    "Test-drive por link: conversas simuladas dentro do sistema, sem envio pela Meta. Ao vencer "
    "ou ser revogado o link, as conversas são apagadas e ficam só contadores anônimos."
)
AUDIT_RETENTION: Final = (
    "Trilha de auditoria: prazo-alvo de 5 anos (a confirmar com o jurídico); o expurgo "
    "automático da trilha ainda não existe no sistema."
)
AUDIO_RETENTION: Final = "Áudio: apagado depois de transcrito."
NOTICE_ABSENT: Final = "Nenhum aviso publicado"

STATUS_LABELS: Final = {
    "onboarding": "Em implantação",
    "shadow": "Modo sombra (respostas gravadas, sem envio)",
    "active": "Ativa (atendendo)",
    "suspended": "Suspensa",
    "archived": "Arquivada",
}
SOURCE_LABELS: Final = {
    "upload": "planilha enviada no painel",
    "google_sheet": "planilha Google sincronizada",
}
FORBIDDEN_PATTERNS: Final = (
    r"certificado pela anpd",
    r"iso 27001",
    r"conformidade garantida",
    r"conformidade plena",
    r"100% conforme",
    r"garantid[oa]",
    r"assegurad[oa]",
    r"sem risco",
    r"à prova",
    r"blindagem",
)
"""Régua regulatória: nenhuma destas expressões pode sair no dossiê (teste automatizado)."""


def forbidden_terms(text: str) -> list[str]:
    """Expressões proibidas encontradas no texto (sem diferenciar maiúsculas)."""
    return [p for p in FORBIDDEN_PATTERNS if re.search(p, text, flags=re.IGNORECASE)]


# --- Fatos de entrada (lidos pela camada de I/O) -------------------------------------------


@dataclass(frozen=True)
class TenantFacts:
    name: str
    status: str
    paused: bool
    modalities: tuple[str, ...]
    profile: Mapping[str, str]
    """Perfil institucional (`creci`, `service_region`, `office_address`) já filtrado."""
    privacy_path: str | None
    """`/privacidade/<slug>`; `None` sem rota pública."""


@dataclass(frozen=True)
class CatalogFacts:
    version: int
    content_hash: str
    approved_at: datetime | None
    source: str
    approver_role: str
    counts: Mapping[str, int]
    """Imóveis do catálogo em vigor por modalidade (um imóvel pode estar em mais de uma)."""
    total: int


@dataclass(frozen=True)
class NoticeFacts:
    version: int
    content_hash: str
    published_at: datetime | None
    content: str


@dataclass(frozen=True)
class ChannelFacts:
    whatsapp_connected: bool
    telegram_enabled: bool
    webchat_enabled: bool


@dataclass(frozen=True)
class Provider:
    service: str
    purpose: str
    provider: str
    configured: bool
    source: str
    """Variável de ambiente que define o provedor (rastreável na configuração)."""


@dataclass(frozen=True)
class RetentionFacts:
    retention_days: int
    media_retention_days: int
    test_drive_purge_minutes: int
    test_drive_links: int
    test_drive_open: int
    test_drive_purged: int
    test_drive_summaries: int
    decision_ledger_enabled: bool = False
    decision_ledger_retention_days: int = 180


@dataclass(frozen=True)
class SubjectFacts:
    erasures: int
    last_erasure_at: datetime | None
    retention_runs: int
    last_retention_at: datetime | None


@dataclass(frozen=True)
class RawEvent:
    event_type: str
    created_at: datetime
    payload: Mapping[str, Any]
    snapshot_hash: str | None
    actor_role: str


@dataclass(frozen=True)
class DossierFacts:
    tenant: TenantFacts
    catalog: CatalogFacts | None
    notice: NoticeFacts | None
    channels: ChannelFacts
    providers: tuple[Provider, ...]
    retention: RetentionFacts
    subject: SubjectFacts
    events: tuple[RawEvent, ...] = field(default_factory=tuple)


# --- Trilha de governança: lista fechada de eventos e campos --------------------------------


def _int(payload: Mapping[str, Any], key: str) -> int | None:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _num(payload: Mapping[str, Any], key: str) -> str:
    value = _int(payload, key)
    return "—" if value is None else str(value)


def _short(value: object) -> str:
    text = str(value or "")
    return text[:SHORT_HASH] if re.fullmatch(r"[0-9a-f]{64}", text) else "—"


def _label(table: Mapping[str, str], value: object) -> str:
    return table.get(str(value), "—")


TEST_DRIVE_MODES: Final = {"cliente": "cliente", "apresentacao": "apresentação"}
PURGE_REASONS: Final = {"revogado": "revogado", "vencido": "vencido"}


def _imported(p: Mapping[str, Any], h: str | None) -> str:
    return (
        f"Versão {_num(p, 'version')} recebida como rascunho: {_num(p, 'properties')} imóveis, "
        f"{_num(p, 'warnings')} avisos"
    )


def _approved(p: Mapping[str, Any], h: str | None) -> str:
    return f"Versão {_num(p, 'version')} aprovada e no ar (hash {_short(h)})"


def _rejected(p: Mapping[str, Any], h: str | None) -> str:
    return f"Versão {_num(p, 'version')} recusada"


def _feed(p: Mapping[str, Any], h: str | None) -> str:
    return (
        f"Feed XML convertido em rascunho: {_num(p, 'lidos')} lidos, {_num(p, 'validos')} "
        f"válidos, {_num(p, 'excluidos')} excluídos (hash {_short(p.get('catalog_hash'))})"
    )


def _provisioned(p: Mapping[str, Any], h: str | None) -> str:
    return f"Demonstração preparada com o catálogo versão {_num(p, 'snapshot_version')}"


def _drive_created(p: Mapping[str, Any], h: str | None) -> str:
    mode = _label(TEST_DRIVE_MODES, p.get("mode"))
    return f"Link de test-drive criado (modo {mode}, até {_num(p, 'max_messages')} mensagens)"


def _drive_purged(p: Mapping[str, Any], h: str | None) -> str:
    reason = _label(PURGE_REASONS, p.get("reason"))
    return (
        f"Test-drive encerrado ({reason}): conversas de {_num(p, 'contacts')} visitante(s) apagadas"
    )


def _status(p: Mapping[str, Any], h: str | None) -> str:
    before, after = _label(STATUS_LABELS, p.get("from")), _label(STATUS_LABELS, p.get("to"))
    return f"Situação alterada: {before} → {after}"


def _retention_event(p: Mapping[str, Any], h: str | None) -> str:
    return (
        f"Retenção aplicada: {_num(p, 'contacts')} contato(s) anonimizados após "
        f"{_num(p, 'days')} dias"
    )


def _erased(p: Mapping[str, Any], h: str | None) -> str:
    return f"Dados de um titular apagados a pedido ({_num(p, 'conversations')} conversa(s))"


def _fixed(text: str) -> Callable[[Mapping[str, Any], str | None], str]:
    def summary(p: Mapping[str, Any], h: str | None) -> str:
        return text

    return summary


GOVERNANCE_EVENTS: Final[
    Mapping[str, tuple[str, Callable[[Mapping[str, Any], str | None], str]]]
] = {
    "snapshot_imported": ("Catálogo importado", _imported),
    "snapshot_approved": ("Catálogo aprovado", _approved),
    "snapshot_rejected": ("Catálogo recusado", _rejected),
    "vrsync_imported": ("Feed VRSync importado", _feed),
    "assistant_paused": ("Assistente pausado", _fixed("Atendimento automático pausado")),
    "assistant_resumed": ("Assistente retomado", _fixed("Atendimento automático retomado")),
    "status_changed": ("Situação alterada", _status),
    "tenant_created": ("Imobiliária criada", _fixed("Cadastro criado com o aviso de privacidade")),
    "tenant_suspended": ("Imobiliária suspensa", _fixed("Atendimento suspenso pelo operador")),
    "tenant_reactivated": ("Imobiliária reativada", _fixed("Atendimento reativado")),
    "tenant_archived": ("Imobiliária arquivada", _fixed("Cadastro arquivado; nada apagado")),
    "tenant_unarchived": ("Imobiliária desarquivada", _fixed("Cadastro voltou como suspenso")),
    "demo_provisioned": ("Demonstração preparada", _provisioned),
    "test_drive_created": ("Test-drive criado", _drive_created),
    "test_drive_purged": ("Test-drive expurgado", _drive_purged),
    "subject_erased": ("Eliminação de titular", _erased),
    "retention_applied": ("Retenção aplicada", _retention_event),
}
"""Única porta de entrada da trilha: tipo fora daqui não aparece; campo não lido aqui também não."""


def summarize_event(event: RawEvent) -> dict[str, str] | None:
    """Uma linha da trilha, ou `None` se o tipo não está na lista fechada."""
    entry = GOVERNANCE_EVENTS.get(event.event_type)
    if entry is None:
        return None
    label, summary = entry
    return {
        "data_hora": local(event.created_at),
        "evento": label,
        "papel": mask_actor(event.actor_role),
        "resumo": summary(event.payload, event.snapshot_hash),
    }


# --- Montagem -------------------------------------------------------------------------------


def local(moment: datetime | None) -> str:
    """Data e hora em Brasília (texto fixo `dd/mm/aaaa hh:mm`); vazio vira `NO_RECORD`."""
    return moment.astimezone(TIMEZONE).strftime(DATE_FORMAT) if moment else NO_RECORD


def _status_label(tenant: TenantFacts) -> str:
    return STATUS_LABELS.get(tenant.status, NOT_CONFIGURED)


def _identification(tenant: TenantFacts) -> dict[str, Any]:
    profile = tenant.profile
    gap = ONBOARDING_GAP if tenant.status == "onboarding" else NOT_CONFIGURED
    return {
        "nome": tenant.name,
        "creci": profile.get("creci") or gap,
        "regiao_atendida": profile.get("service_region") or gap,
        "endereco_escritorio": profile.get("office_address") or gap,
        "situacao": _status_label(tenant),
        "modalidades": [MODALITY_LABELS[m] for m in MODALITY_ORDER if m in tenant.modalities],
        "aviso_privacidade_rota": tenant.privacy_path or NOT_CONFIGURED,
    }


def _catalog(facts: DossierFacts) -> dict[str, Any]:
    catalog = facts.catalog
    block: dict[str, Any] = {
        "pausa_humana": "Pausado" if facts.tenant.paused else "Atendimento automático ativo",
        "controles": [*SYSTEM_CONTROLS[1:4], TEST_DRIVE_NOTE],
    }
    if catalog is None:
        block["catalogo"] = {"situacao": NO_APPROVED_CATALOG}
        return block
    block["catalogo"] = {
        "situacao": "Aprovado e em vigor",
        "versao": catalog.version,
        "catalog_hash": catalog.content_hash,
        "aprovado_em": local(catalog.approved_at),
        "aprovado_por_papel": mask_actor(catalog.approver_role),
        "origem": SOURCE_LABELS.get(catalog.source, catalog.source),
        "imoveis_por_modalidade": {
            MODALITY_LABELS[m]: int(catalog.counts.get(m.value, 0)) for m in MODALITY_ORDER
        },
        "imoveis_total": catalog.total,
    }
    return block


def _notice(notice: NoticeFacts | None, tenant: TenantFacts) -> dict[str, Any]:
    if notice is None:
        return {"situacao": NOTICE_ABSENT}
    return {
        "situacao": "Publicado",
        "versao": notice.version,
        "sha256": notice.content_hash,
        "publicado_em": local(notice.published_at),
        "rota_publica": tenant.privacy_path or NOT_CONFIGURED,
        "texto": notice.content.strip(),
    }


def _channels(channels: ChannelFacts) -> dict[str, str]:
    def state(on: bool, off: str) -> str:
        return "Ativo" if on else off

    return {
        "WhatsApp (API oficial)": state(channels.whatsapp_connected, "Número não conectado"),
        "Telegram (Bot API)": state(channels.telegram_enabled, "Não habilitado"),
        "Chat do site": state(channels.webchat_enabled, "Não habilitado"),
    }


def _providers(providers: tuple[Provider, ...]) -> list[dict[str, Any]]:
    return [
        {
            "servico": p.service,
            "finalidade": p.purpose,
            "provedor": p.provider,
            "configurado": p.configured,
            "fonte": p.source,
            "localizacao": NOT_DECLARED,
        }
        for p in providers
    ]


def _retention(retention: RetentionFacts) -> dict[str, Any]:
    return {
        "conversas": (
            f"Nome e telefone do cliente retirados das conversas paradas há mais de "
            f"{retention.retention_days} dias, sem passagem ao corretor em aberto "
            "(rotina diária)."
        ),
        "imagens": f"Imagens apagadas após {retention.media_retention_days} dias.",
        "audio": AUDIO_RETENTION,
        "trilha_auditoria": AUDIT_RETENTION,
        "test_drive": {
            "regra": (
                f"{TEST_DRIVE_NOTE} Verificação de links vencidos a cada "
                f"{retention.test_drive_purge_minutes} minutos."
            ),
            "links_criados": retention.test_drive_links,
            "links_abertos": retention.test_drive_open,
            "links_expurgados": retention.test_drive_purged,
            "resumos_anonimos_guardados": retention.test_drive_summaries,
        },
        "livro_decisoes": _ledger(retention),
        "isolamento": [SYSTEM_CONTROLS[0], SYSTEM_CONTROLS[5]],
    }


def _ledger(retention: RetentionFacts) -> str:
    state = "ligado" if retention.decision_ledger_enabled else "desligado"
    return (
        f"Livro de decisões ({state}): por turno, só categorias, números e códigos de imóvel "
        f"do catálogo, sem dado pessoal; apagado após {retention.decision_ledger_retention_days} "
        "dias (rotina horária, em lotes)."
    )


def _subject_rights(subject: SubjectFacts) -> list[dict[str, str]]:
    return [
        {"direito": "Acesso e exportação", "como": "Painel do gestor, Privacidade > Titulares: "
         "busca pelo telefone e baixa os dados em JSON."},
        {"direito": "Eliminação", "como": "Painel do gestor, Privacidade > Titulares: apaga "
         "conversas, mensagens e imagens do titular, com registro na trilha. Eliminações "
         f"registradas: {subject.erasures} (última: {local(subject.last_erasure_at)})."},
        {"direito": "Oposição a mensagens", "como": "O cliente escreve PARAR na conversa."},
        {"direito": "Correção", "como": UNAVAILABLE_PANEL},
        {"direito": "Anonimização por prazo", "como": "Automática (retenção). Execuções "
         f"registradas: {subject.retention_runs} (última: {local(subject.last_retention_at)})."},
    ]  # fmt: skip


def _privacy(facts: DossierFacts) -> dict[str, Any]:
    return {
        "aviso_privacidade": _notice(facts.notice, facts.tenant),
        "categorias_de_dados": list(DATA_CATEGORIES),
        "canais": _channels(facts.channels),
        "subprocessadores": _providers(facts.providers),
        "hospedagem": {"localizacao": NOT_DECLARED, "nota": HOSTING_NOTE},
        "transferencia_internacional": INTERNATIONAL_NOTE,
        "retencao": _retention(facts.retention),
        "direitos_do_titular": _subject_rights(facts.subject),
    }


def _trail(events: tuple[RawEvent, ...]) -> dict[str, Any]:
    rows = [row for row in map(summarize_event, events) if row is not None][:MAX_EVENTS]
    return {"limite": MAX_EVENTS, "eventos": rows, "vazio": NO_RECORD if not rows else None}


def _sections() -> dict[str, dict[str, str]]:
    return {key: {"titulo": t, "abertura": a} for key, (t, a) in SECTIONS.items()}


def canonical_sha256(data: Mapping[str, Any]) -> str:
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def build_lgpd_dossier(facts: DossierFacts, generated_at: datetime) -> dict[str, Any]:
    """Objeto canônico do dossiê. `generated_at` só entra no carimbo, nunca no hash."""
    state: dict[str, Any] = {
        "formato": FORMAT,
        "titulo": TITLE,
        "proposito": PURPOSE,
        "secoes": _sections(),
        "identificacao": _identification(facts.tenant),
        "governanca_catalogo": _catalog(facts),
        "privacidade": _privacy(facts),
        "trilha_governanca": _trail(facts.events),
        "limites_e_responsabilidades": {
            "papeis": ROLES_NOTE,
            "controles_do_sistema": list(SYSTEM_CONTROLS),
            "decisoes_da_imobiliaria": list(AGENCY_DECISIONS),
            "aviso": NOT_LEGAL_OPINION,
        },
    }
    digest = canonical_sha256(state)
    stamp = FRESHNESS.format(momento=local(generated_at))
    return {
        **state,
        "gerado_em": generated_at.isoformat(),
        "carimbo": {
            "frescor": stamp,
            "reemissao": REISSUE,
            "nao_parecer": NOT_LEGAL_OPINION,
            "verificacao": HASH_NOTE,
        },
        "dossier_sha256": digest,
    }
