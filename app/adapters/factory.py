"""Monta os adaptadores a partir da configuração (provedor por variável de ambiente)."""

from __future__ import annotations

from app.adapters.cobranca import CobrancaGateway, FakeCobrancaGateway
from app.adapters.fake_llm import FakeLLM
from app.adapters.feed_fetch import FakeFeedFetcher, FeedFetcher, HttpFeedFetcher
from app.adapters.ficha_storage import FichaFotoStorage, LocalFichaFotoStorage
from app.adapters.google_calendar import FakeGoogleCalendar, GoogleCalendarApi, HttpGoogleCalendar
from app.adapters.google_sheet import (
    DisabledSheetSource,
    GoogleSheetSource,
    SheetError,
    SheetSource,
)
from app.adapters.http_fetch import FakeFetcher, Fetcher, HttpFetcher
from app.adapters.link_checker import FakeLinkChecker, HttpLinkChecker, LinkChecker
from app.adapters.llm import AnthropicLLMClient, LLMClient
from app.adapters.mailer import FakeMailer, Mailer, SmtpMailer
from app.adapters.media_storage import LocalMediaStorage, MediaStorage
from app.adapters.ollama_llm import OllamaLLMClient
from app.adapters.openai_compatible_llm import OpenAICompatibleLLMClient
from app.adapters.push import FakePushSender, FcmPushSender, PushConfigError, PushSender
from app.adapters.telegram import BotApiGateway, FakeTelegramGateway, TelegramGateway
from app.adapters.transcriber import FakeTranscriber, OpenAICompatibleTranscriber, Transcriber
from app.adapters.whatsapp import CloudApiGateway, FakeWhatsAppGateway, WhatsAppGateway
from app.core.config import (
    CobrancaProvider,
    Environment,
    LLMProvider,
    PushProvider,
    Settings,
    TelegramProvider,
    TranscriberProvider,
    WhatsAppProvider,
)
from app.core.crypto import Keyring
from app.core.logging import get_logger

log = get_logger(__name__)


def build_gateway(settings: Settings) -> WhatsAppGateway:
    """Gateway do WhatsApp. Telefones simulados (simulador e test-drive, D106) nem chegam
    aqui: `send_reply` grava a resposta como `simulated` antes de escolher o gateway."""
    real: WhatsAppGateway = FakeWhatsAppGateway()
    if settings.whatsapp_provider is WhatsAppProvider.CLOUD_API:
        real = CloudApiGateway(
            base_url=settings.whatsapp_api_base_url,
            auth_header=settings.whatsapp_auth_header,
            auth_scheme=settings.whatsapp_auth_scheme,
        )
    return real


def build_cobranca(settings: Settings) -> CobrancaGateway | None:
    """D130: `None` com o provedor desligado (a cobrança vai ao responsável)."""
    if settings.cobranca_provider is CobrancaProvider.FAKE:
        return FakeCobrancaGateway()
    return None


def build_telegram(settings: Settings) -> TelegramGateway:
    if settings.telegram_provider is TelegramProvider.FAKE:
        return FakeTelegramGateway()
    return BotApiGateway(
        base_url=settings.telegram_api_base_url, timeout=settings.telegram_timeout_seconds
    )


def build_transcriber(settings: Settings) -> Transcriber:
    if settings.transcriber_provider is TranscriberProvider.OPENAI_COMPATIBLE:
        key = (
            settings.transcriber_api_key.get_secret_value() if settings.transcriber_api_key else ""
        )
        return OpenAICompatibleTranscriber(
            url=settings.transcriber_api_url, api_key=key, model=settings.transcriber_model
        )
    return FakeTranscriber()


def build_llm(settings: Settings) -> LLMClient:
    if settings.llm_provider is LLMProvider.ANTHROPIC:
        if not settings.llm_model:
            raise ValueError("LLM_MODEL é obrigatório com LLM_PROVIDER=anthropic")
        return AnthropicLLMClient(
            model=settings.llm_model,
            api_key=settings.llm_api_key.get_secret_value() if settings.llm_api_key else None,
            effort=settings.llm_effort,
            timeout_seconds=settings.llm_timeout_seconds,
            refusal_fallback=settings.llm_refusal_fallback,
        )
    if settings.llm_provider is LLMProvider.OPENAI_COMPATIBLE:
        return OpenAICompatibleLLMClient(
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key.get_secret_value() if settings.llm_api_key else "",
            reasoning_effort=settings.llm_reasoning_effort,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    if settings.llm_provider is LLMProvider.OLLAMA:
        return OllamaLLMClient(
            base_url=settings.llm_ollama_base_url,
            model=settings.llm_model or "qwen2.5:7b",
            timeout_seconds=settings.llm_ollama_timeout_seconds,
        )
    return FakeLLM()


def build_mailer(settings: Settings) -> Mailer:
    if not settings.smtp_host:
        return FakeMailer()
    return SmtpMailer(
        host=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.smtp_username,
        password=settings.smtp_password.get_secret_value() if settings.smtp_password else "",
        sender=settings.smtp_sender,
    )


def build_google_calendar(settings: Settings) -> GoogleCalendarApi | None:
    """D089: testes usam o Google em memória; sem cliente OAuth configurado, só agenda interna."""
    if settings.env == Environment.TEST:
        return FakeGoogleCalendar()
    if not settings.google_oauth_client_id or settings.google_oauth_client_secret is None:
        return None
    return HttpGoogleCalendar(
        client_id=settings.google_oauth_client_id,
        client_secret=settings.google_oauth_client_secret.get_secret_value(),
    )


def build_push(settings: Settings) -> PushSender:
    """D098/D099: `fake` (padrão) não sai da máquina. `fcm` exige a conta de serviço montada no
    contêiner e legível: sem ela o processo NÃO sobe (`PushConfigError`), em vez de seguir
    calado com o fake e a equipe descobrir no piloto que o celular não toca."""
    if settings.push_provider is not PushProvider.FCM:
        return FakePushSender()
    try:
        sender = FcmPushSender.from_file(
            project_id=settings.fcm_project_id, path=settings.fcm_credentials_file
        )
    except PushConfigError as exc:
        log.error("credencial_fcm_invalida", error_type=type(exc).__name__)
        raise
    log.info("push_fcm_ativo")
    return sender


def build_media_storage(settings: Settings) -> MediaStorage:
    """D101: imagens do chat no disco local (volume `media`), nunca servidas direto."""
    return LocalMediaStorage(settings.media_storage_dir)


def build_ficha_storage(settings: Settings) -> FichaFotoStorage:
    """D137: fotos da Ficha Web numa subpasta própria do volume `media`."""
    return LocalFichaFotoStorage(settings.media_storage_dir)


def build_keyring(settings: Settings) -> Keyring:
    return Keyring.parse(settings.data_encryption_keys.get_secret_value())


def build_link_checker(settings: Settings) -> LinkChecker:
    """Testes não saem para a internet; os demais ambientes conferem os links de fotos."""
    return FakeLinkChecker() if settings.env == Environment.TEST else HttpLinkChecker()


def build_fetcher(settings: Settings) -> Fetcher:
    """Calendários iCal: testes não saem para a internet."""
    return FakeFetcher() if settings.env == Environment.TEST else HttpFetcher()


def build_feed_fetcher(settings: Settings) -> FeedFetcher:
    """Feed XML VRSync por link (D118): testes não saem para a internet."""
    if settings.env == Environment.TEST:
        return FakeFeedFetcher()
    return HttpFeedFetcher(max_bytes=settings.importer_max_feed_bytes)


def build_sheet_source(settings: Settings) -> SheetSource:
    """Sem conta de serviço (ou com JSON inválido) a ligação com o Google fica desligada: o
    resto do sistema sobe normalmente e o erro aparece no log (RF27 é opcional)."""
    raw = settings.google_service_account_json
    if raw is None or not raw.get_secret_value().strip():
        return DisabledSheetSource()
    try:
        return GoogleSheetSource(raw.get_secret_value())
    except SheetError:
        log.error("conta_de_servico_google_invalida")
        return DisabledSheetSource()
