"""Configuração da aplicação, lida só do ambiente (12-Factor)."""

from __future__ import annotations

import ipaddress
from decimal import Decimal
from enum import StrEnum
from functools import lru_cache
from typing import Literal, Self
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import Field, PostgresDsn, RedisDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

TIMEZONE = ZoneInfo("America/Sao_Paulo")
"""Fuso de tudo que é "hoje", "9h" e "24 h" (SPEC, seção 6)."""

MIN_SECRET_KEY_LENGTH = 32


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class TelegramProvider(StrEnum):
    BOT_API = "bot_api"  # Bot API oficial do Telegram (D061)
    FAKE = "fake"


class CobrancaProvider(StrEnum):
    DESLIGADO = "desligado"  # D130: a cobrança oficial é enviada pelo responsável
    FAKE = "fake"


class WhatsAppProvider(StrEnum):
    CLOUD_API = "cloud_api"  # Cloud API da Meta, direta ou via parceiro oficial (BSP)
    FAKE = "fake"


class TranscriberProvider(StrEnum):
    OPENAI_COMPATIBLE = "openai_compatible"  # POST multipart em /audio/transcriptions
    FAKE = "fake"


class PushProvider(StrEnum):
    FCM = "fcm"  # Firebase Cloud Messaging HTTP v1 (Android e iOS via APNs no Firebase)
    FAKE = "fake"


class LLMProvider(StrEnum):
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"
    OPENAI_COMPATIBLE = "openai_compatible"
    FAKE = "fake"


IMPORTER_MAX_PROPERTIES_DEFAULT = 3000
"""Linhas da aba Imoveis aceitas numa planilha (D116)."""
IMPORTER_MAX_PROPERTIES_FLOOR = 100
IMPORTER_MAX_PROPERTIES_CEILING = 10_000
"""Teto rígido: acima disso a validação de uma planilha vira abuso de memória e CPU."""


IMPORTER_MAX_FEED_BYTES_DEFAULT = 30 * 1024 * 1024
"""Tamanho máximo do feed XML VRSync, por arquivo ou URL (D118)."""
IMPORTER_MAX_FEED_BYTES_FLOOR = 1024 * 1024
IMPORTER_MAX_FEED_BYTES_CEILING = 100 * 1024 * 1024
"""Teto rígido: o XML inteiro vira árvore em memória na conversão."""


# Fase N+2 · Conector Universal VRSync sobre btv-sync (BTV-SYNC-STD-001 v0.1.0):
# sincronização incremental de catálogo. Padrões seguros — a sincronização nasce desligada.
FEED_SYNC_ENABLED_DEFAULT = False
FEED_XML_MAX_BYTES_DEFAULT = 30 * 1024 * 1024
FEED_XML_MAX_BYTES_FLOOR = 1024 * 1024
FEED_XML_MAX_BYTES_CEILING = 100 * 1024 * 1024
FEED_CIRCUIT_BREAKER_DROP_PCT_DEFAULT = 0.30
FEED_CIRCUIT_BREAKER_MIN_DROP_COUNT_DEFAULT = 5
FEED_CATALOG_MAX_AGE_SECONDS_DEFAULT = 172_800
FEED_HTTP_TIMEOUT_S_DEFAULT = 30.0


class ImporterSettings(BaseSettings):
    """O que o importador lê do ambiente. Sozinha, serve ao `python -m app.importer check`,
    que roda sem banco nem segredos; o app e o worker leem o mesmo campo por `Settings`."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore", frozen=True)

    importer_max_properties: int = Field(
        default=IMPORTER_MAX_PROPERTIES_DEFAULT,
        ge=IMPORTER_MAX_PROPERTIES_FLOOR,
        le=IMPORTER_MAX_PROPERTIES_CEILING,
    )
    importer_max_feed_bytes: int = Field(
        default=IMPORTER_MAX_FEED_BYTES_DEFAULT,
        ge=IMPORTER_MAX_FEED_BYTES_FLOOR,
        le=IMPORTER_MAX_FEED_BYTES_CEILING,
    )

    # --- Fase N+2 · Conector Universal VRSync sobre btv-sync -------------------
    feed_sync_enabled: bool = FEED_SYNC_ENABLED_DEFAULT
    """Liga a sincronização incremental de catálogo por feed XML (Fase N+2).
    Desligado por padrão seguro; ligar só após o dry-run e o piloto validado."""
    feed_xml_max_bytes: int = Field(
        default=FEED_XML_MAX_BYTES_DEFAULT,
        ge=FEED_XML_MAX_BYTES_FLOOR,
        le=FEED_XML_MAX_BYTES_CEILING,
    )
    """Teto rígido aplicado à leitura em streaming E ao payload descomprimido (gzip bomb)."""
    feed_circuit_breaker_drop_pct: float = Field(
        default=FEED_CIRCUIT_BREAKER_DROP_PCT_DEFAULT, gt=0, le=1
    )
    """Fração do catálogo anterior que, junto com o piso abaixo, abre o disjuntor (S4)."""
    feed_circuit_breaker_min_drop_count: int = Field(
        default=FEED_CIRCUIT_BREAKER_MIN_DROP_COUNT_DEFAULT, ge=0
    )
    """Piso absoluto de imóveis perdidos para abrir o disjuntor (evita falso alarme)."""
    feed_catalog_max_age_seconds: int = Field(
        default=FEED_CATALOG_MAX_AGE_SECONDS_DEFAULT, ge=60, le=604_800
    )
    """Janela máxima, em segundos, para o frescor do catálogo seguir `fresh` na leitura (S2)."""
    feed_http_timeout_s: float = Field(default=FEED_HTTP_TIMEOUT_S_DEFAULT, gt=0, le=120)
    """Tempo máximo, em segundos, de cada requisição HTTP do feed (conexão + leitura)."""

    @property
    def feed_circuit_breaker_drop_pct_points(self) -> float:
        """Conversão única fração do `.env` → pontos percentuais (contrato `SyncPolicy`).
        O pacote `btv-sync` compara `drop_pct` em pontos percentuais (50 = 50%)."""
        return self.feed_circuit_breaker_drop_pct * 100.0


class Settings(ImporterSettings):
    """Todas as variáveis aceitas estão documentadas em `.env.example`."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore", frozen=True)

    env: Environment = Environment.DEVELOPMENT
    log_level: str = Field(default="INFO", pattern=r"^(DEBUG|INFO|WARNING|ERROR)$")
    app_git_sha: str = Field(default="", max_length=64, pattern=r"^[0-9A-Za-z._-]*$")
    """Commit da imagem em execução, mostrado no Cockpit `/operador/saude` (D122)."""
    secret_key: SecretStr
    public_base_url: str = "https://localhost"

    database_url: PostgresDsn
    """Papel da aplicação: sem BYPASSRLS. Usado no caminho de requisição."""
    redis_url: RedisDsn
    database_ops_url: PostgresDsn | None = None
    """Papel `rentaldesk_ops` (BYPASSRLS): só no scheduler, para listar trabalho global."""

    google_service_account_json: SecretStr | None = None
    """RF27: JSON da conta de serviço do Google (leitura das planilhas compartilhadas com ela)."""
    google_oauth_client_id: str = ""
    """D089: cliente OAuth (tipo "Aplicativo da Web") para o corretor conectar o Google Agenda.
    Vazio: a opção aparece como indisponível e vale só a agenda interna."""
    google_oauth_client_secret: SecretStr | None = None

    # Dead-man's switch (Alerta 3): ping de vida dos ciclos de retencao e cota.
    deadman_ping_retention_url: str = ""
    """URL do ping diario da retencao. Vazio: no-op."""

    deadman_ping_weekly_pilots_url: str = ""
    """URL do ping semanal da cota de pilotos. Vazio: no-op."""

    deadman_ping_token: SecretStr | None = None
    """Token do ping (sempre mascarado nos logs)."""

    db_pool_size: int = Field(default=10, ge=1, le=100)
    worker_concurrency: int = Field(default=40, ge=1, le=128)
    """Conversas atendidas ao mesmo tempo por processo worker (cada uma espera a IA)."""
    health_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    data_encryption_keys: SecretStr
    """Chaves AES-256 dos segredos no banco: `k1:<base64>[,k0:<base64>]` (D022)."""

    # WhatsApp (formato da Cloud API; URL e cabeçalho configuráveis para BSP ou Meta direta)
    whatsapp_provider: WhatsAppProvider = WhatsAppProvider.FAKE
    whatsapp_api_base_url: str = "https://graph.facebook.com/v25.0"
    whatsapp_auth_header: str = Field(default="Authorization", pattern=r"^[A-Za-z0-9-]{1,40}$")
    whatsapp_auth_scheme: str = Field(default="Bearer", max_length=20)
    """Prefixo antes do token ("Bearer"); vazio para parceiros que usam só a chave."""
    whatsapp_app_secret: SecretStr | None = None
    """Segredo do app para conferir `X-Hub-Signature-256` do webhook (RF01)."""
    whatsapp_verify_token: SecretStr | None = None
    """Token do desafio de verificação (GET) do webhook."""
    # Telegram (Bot API oficial). Só age para a imobiliária que cadastrar um bot no painel.
    telegram_provider: TelegramProvider = TelegramProvider.BOT_API
    telegram_api_base_url: str = "https://api.telegram.org"
    telegram_timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    telegram_admin_chat_ids: str = ""
    """Chat IDs autorizados ao `/reset` do Telegram (D065), separados por vírgula.
    Só para operadores em demonstrações e testes; nunca preencher com clientes reais."""

    @property
    def telegram_admin_chat_id_set(self) -> frozenset[str]:
        """Lista configurada como conjunto de strings (vazio = comando desligado)."""
        return frozenset(
            part.strip()
            for part in self.telegram_admin_chat_ids.replace(";", ",").split(",")
            if part.strip()
        )

    whatsapp_echo_mute: bool = False
    """RF11: silenciar a conversa quando o corretor responde pelo app (eco da coexistência).
    Ligar só depois da verificação de coexistência (docs/verificacao-coexistencia.md)."""

    # Transcrição de áudio (API sem uso para treino; SPEC, seção 0b)
    transcriber_provider: TranscriberProvider = TranscriberProvider.FAKE
    transcriber_api_url: str = "https://api.openai.com/v1/audio/transcriptions"
    transcriber_api_key: SecretStr | None = None
    transcriber_model: str = "whisper-1"

    # LLM (extração e frases curtas); o modelo é escolhido pelo conjunto de ouro (SPEC, 0b)
    llm_provider: LLMProvider = LLMProvider.FAKE
    llm_model: str = Field(default="", max_length=80)
    llm_api_key: SecretStr | None = None
    llm_effort: str = Field(default="low", pattern=r"^(low|medium|high|xhigh|max)$")
    llm_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    llm_refusal_fallback: bool = True
    llm_base_url: str = ""
    """openai_compatible (D077): ex. https://chat.maritaca.ai/api."""
    llm_reasoning_effort: str = Field(default="none", pattern=r"^(|none|low|medium|high)$")
    """openai_compatible: `none` desliga o raciocínio (S5); vazio não envia o parâmetro."""
    llm_ollama_base_url: str = "http://ollama:11434"
    llm_ollama_timeout_seconds: float = 120.0
    llm_preco_brl_por_mtok_entrada: Decimal | None = Field(default=None, ge=0, le=100_000)
    llm_preco_brl_por_mtok_saida: Decimal | None = Field(default=None, ge=0, le=100_000)
    """D135: preço em BRL por milhão de tokens. Sem os dois, `cost_brl` fica nulo (lacuna no
    Pulso) e o teto mensal não dispara: o custo nunca é inventado."""

    @field_validator(
        "llm_preco_brl_por_mtok_entrada", "llm_preco_brl_por_mtok_saida", mode="before"
    )
    @classmethod
    def _preco_vazio(cls, valor: object) -> object:
        return None if isinstance(valor, str) and not valor.strip() else valor

    # App móvel da equipe (D098): JWT de 15 min e refresh rotativo de 30 dias.
    app_jwt_secret: SecretStr | None = None
    """Chave HS256 dos tokens do app. Vazio: derivada do SECRET_KEY (obrigatória em produção)."""
    app_jwt_issuer: str = Field(default="rental-desk-ai", min_length=1, max_length=80)
    push_provider: PushProvider = PushProvider.FAKE
    fcm_project_id: str = Field(default="", max_length=80)
    fcm_credentials_file: str = ""
    """Caminho do JSON da conta de serviço do Firebase (montado no contêiner, fora do Git)."""

    # E-mail (convites, recuperação de senha, relatório, alertas ao operador)
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    smtp_sender: str = "Assistente Certo <nao-responda@localhost>"

    # Fila e atendimento (RF05, RF20)
    debounce_quiet_seconds: float = Field(default=6.0, gt=0, le=60)
    debounce_max_seconds: float = Field(default=20.0, gt=0, le=120)
    rate_limit_per_minute: int = Field(default=15, ge=1, le=1000)
    rate_limit_silence_seconds: int = Field(default=600, ge=1, le=86400)

    # Cota por imobiliária (D066): limita quantas mensagens um único tenant agenda por
    # minuto, antes da fila/IA. 0 = desligado (padrão); ativar na VPS com valor como 300
    # e ajustar conforme o porte de cada imobiliária — contenção de noisy neighbor.
    tenant_rate_limit_per_minute: int = Field(default=0, ge=0, le=10_000)

    # Chat do site (D082): limites por endereço IP do visitante, antes do limite por conversa
    # (RF20). Sessão do navegador vale este número de dias sem uso.
    webchat_sessions_per_ip_per_hour: int = Field(default=20, ge=1, le=10_000)
    webchat_messages_per_ip_per_minute: int = Field(default=30, ge=1, le=10_000)
    webchat_session_ttl_days: int = Field(default=30, ge=1, le=365)

    # API do app móvel: balde de fichas por sessão (família `sid`), depois da autenticação.
    # Rajada de até APP_API_RATE_BURST pedidos; depois, APP_API_RATE_PER_MINUTE por minuto.
    # Contém extração em massa com credencial legítima (OWASP API4, pse-suite S-02).
    # 0 em APP_API_RATE_PER_MINUTE desliga.
    app_api_rate_burst: int = Field(default=20, ge=1, le=10_000)
    app_api_rate_per_minute: int = Field(default=120, ge=0, le=100_000)
    # Tela-Ponte pública `/i/{slug}/{ref}` (D129): pedidos por minuto por IP (chave = hash do
    # IP no Redis, nada em banco). 0 desliga.
    share_rate_per_minute: int = Field(default=60, ge=0, le=10_000)
    # D137: robôs de prévia de link (WhatsApp, Facebook, Telegram...) saem de IPs compartilhados;
    # têm balde próprio, mais largo, para a prévia não falhar. As fotos da Ficha Web (`/m/...`)
    # também: uma página puxa até 8. 0 desliga.
    share_preview_rate_per_minute: int = Field(default=600, ge=0, le=100_000)
    share_media_rate_per_minute: int = Field(default=600, ge=0, le=100_000)

    # Retenção (SPEC seção 9; política de privacidade): nome e telefone saem das conversas
    # paradas há mais que isto, sem passagem ao corretor em aberto.
    retention_days: int = Field(default=180, ge=30, le=3650)
    erasure_ledger_path: str | None = None
    """Livro de eliminações (fora do banco, num volume próprio). Obrigatório em produção."""

    # Imagens do chat (D101): pasta do `LocalMediaStorage` (no docker-compose, o volume `media`)
    # e quantos dias a imagem fica guardada antes do expurgo automático.
    media_storage_dir: str = "var/media"
    media_retention_days: int = Field(default=90, ge=1, le=3650)
    decision_ledger_enabled: bool = False
    """D123: grava uma linha por turno respondido em `decision_ledger` (produção: true)."""
    decision_ledger_retention_days: int = Field(default=180, ge=30, le=365)
    """D123: dias até o expurgo das linhas do livro de decisões (a partir de `created_at`)."""
    decision_ledger_purge_batch_size: int = Field(default=500, ge=1, le=5000)
    """D123: linhas apagadas por transação no expurgo em lotes."""
    vitrine_public_url: str = Field(default="", max_length=200, pattern=r"^(https://\S+)?$")
    """D130: endereço público da vitrine (site estático), usado pelo atendimento comercial do
    Tenant Zero para mandar `seguranca.html`. Vazio: a resposta sai sem o link."""
    cobranca_provider: CobrancaProvider = CobrancaProvider.DESLIGADO
    """D130: provedor da cobrança oficial do Tenant Zero. `desligado`: o chat anota plano e dados
    e o responsável envia a cobrança. `fake` só fora de produção."""
    cobranca_webhook_secret: SecretStr | None = None
    """D130: segredo do HMAC-SHA256 do webhook de pagamento. Vazio: o webhook recusa tudo."""
    cobranca_validade_horas: int = Field(default=72, ge=1, le=720)
    atribuicao_turismo_webhook_secret: SecretStr | None = None
    """D136: segredo do HMAC-SHA256 do webhook `POST /api/webhooks/atribuicao-turismo` (ponte
    com o `assistente-certo-turismo`). Vazio: o webhook recusa tudo."""
    atribuicao_turismo_whatsapp: str = Field(default="", pattern=r"^([0-9]{12,13})?$")
    """D136: número (DDI+DDD+número, só dígitos) da linha do turismo para o modo
    `painel_takeover`. Vazio: o painel não oferece esse modo. Não é segredo."""
    ptbr_normalization_mode: Literal["off", "shadow", "enforce"] = "off"
    """D138: normalização pt-BR da mensagem recebida. `off`: nada muda. `shadow`: só mede e
    registra telemetria (sem texto). `enforce`: o motor lê o texto canônico e a injeção vira
    o evento auditado `injecao_descartada` (o fluxo segue). `off` é também o kill switch: desliga
    inclusive as imobiliárias da lista de `enforce`."""
    ptbr_normalization_max_chars: int = Field(default=4000, ge=200, le=20000)
    """D138: teto de análise, aplicado uma vez: só o trecho inicial é normalizado (custo limitado);
    o resto segue como veio e a telemetria marca `truncated`."""
    ptbr_normalization_enforce_tenants: str = ""
    """D138: UUIDs de imobiliárias em `enforce` com o modo global em `shadow` (piloto), separados
    por vírgula. Com o modo global em `off` (kill switch) a lista não vale."""

    @field_validator("ptbr_normalization_enforce_tenants")
    @classmethod
    def _tenants_validos(cls, valor: str) -> str:
        try:
            _uuid_set(valor)
        except ValueError as exc:
            msg = "PTBR_NORMALIZATION_ENFORCE_TENANTS: use UUIDs separados por vírgula"
            raise ValueError(msg) from exc
        return valor

    @property
    def ptbr_normalization_enforce_tenant_set(self) -> frozenset[UUID]:
        """D138: imobiliárias do piloto em `enforce` (vazio = nenhuma)."""
        return _uuid_set(self.ptbr_normalization_enforce_tenants)

    @property
    def is_production_like(self) -> bool:
        return self.env in {Environment.STAGING, Environment.PRODUCTION}

    @model_validator(mode="after")
    def _check_secrets(self) -> Self:
        if len(self.secret_key.get_secret_value()) < MIN_SECRET_KEY_LENGTH:
            msg = f"SECRET_KEY precisa ter pelo menos {MIN_SECRET_KEY_LENGTH} caracteres"
            raise ValueError(msg)
        jwt_secret = self.app_jwt_secret
        if (
            jwt_secret is not None
            and 0 < len(jwt_secret.get_secret_value()) < MIN_SECRET_KEY_LENGTH
        ):
            msg = f"APP_JWT_SECRET precisa ter pelo menos {MIN_SECRET_KEY_LENGTH} caracteres"
            raise ValueError(msg)
        if self.push_provider is PushProvider.FCM and not (
            self.fcm_project_id.strip() and self.fcm_credentials_file.strip()
        ):
            raise ValueError("PUSH_PROVIDER=fcm precisa de FCM_PROJECT_ID e FCM_CREDENTIALS_FILE")
        if self.debounce_max_seconds < self.debounce_quiet_seconds:
            raise ValueError("DEBOUNCE_MAX_SECONDS não pode ser menor que DEBOUNCE_QUIET_SECONDS")
        self._check_google_oauth()
        if self.env is Environment.PRODUCTION:
            self._check_production()
        return self

    def _check_google_oauth(self) -> None:
        """D090: cliente OAuth do Google pela metade quebra a conexão da agenda só na hora em que
        o corretor clica; recusa já na subida."""
        has_id = bool(self.google_oauth_client_id.strip())
        secret = self.google_oauth_client_secret
        has_secret = secret is not None and bool(secret.get_secret_value().strip())
        if has_id != has_secret:
            raise ValueError(
                "GOOGLE_OAUTH_CLIENT_ID e GOOGLE_OAUTH_CLIENT_SECRET vão juntos: "
                "preencha os dois ou deixe os dois vazios"
            )

    def _check_public_base_url(self) -> None:
        """D090: links de convite, recuperação de senha, retorno do Google e chat do site saem
        deste endereço; em produção tem de ser o domínio público com HTTPS."""
        url = urlsplit(self.public_base_url.strip())
        host = (url.hostname or "").lower()
        if url.scheme != "https" or not _is_public_name(host):
            raise ValueError(
                "PUBLIC_BASE_URL em produção precisa ser o endereço público com https "
                "(ex.: https://app.suaimobiliaria.com.br)"
            )

    def _check_production(self) -> None:
        if self.whatsapp_provider is WhatsAppProvider.FAKE:
            raise ValueError("WHATSAPP_PROVIDER=fake não é permitido em produção")
        if self.transcriber_provider is TranscriberProvider.FAKE:
            raise ValueError("TRANSCRIBER_PROVIDER=fake não é permitido em produção")
        if self.llm_provider is LLMProvider.FAKE:
            raise ValueError("LLM_PROVIDER=fake não é permitido em produção")
        if self.cobranca_provider is CobrancaProvider.FAKE:
            raise ValueError("COBRANCA_PROVIDER=fake não é permitido em produção")
        if not self.llm_model:
            raise ValueError("obrigatório em produção: LLM_MODEL")
        if self.llm_provider is LLMProvider.OPENAI_COMPATIBLE and not self.llm_base_url:
            raise ValueError(
                "obrigatório em produção: LLM_BASE_URL (LLM_PROVIDER=openai_compatible)"
            )
        missing = [
            name
            for name, value in (
                ("WHATSAPP_APP_SECRET", self.whatsapp_app_secret),
                ("WHATSAPP_VERIFY_TOKEN", self.whatsapp_verify_token),
                ("TRANSCRIBER_API_KEY", self.transcriber_api_key),
                ("LLM_API_KEY", self.llm_api_key),
            )
            if value is None or not value.get_secret_value()
        ]
        if self.app_jwt_secret is None or not self.app_jwt_secret.get_secret_value():
            missing.append("APP_JWT_SECRET")
        if missing:
            raise ValueError(f"obrigatório em produção: {', '.join(missing)}")
        if not self.erasure_ledger_path:
            raise ValueError("obrigatório em produção: ERASURE_LEDGER_PATH (livro de eliminações)")
        self._check_public_base_url()


def _uuid_set(valor: str) -> frozenset[UUID]:
    """Lista de UUIDs separada por vírgula (ou ponto e vírgula); ValueError se algum for ruim."""
    partes = (parte.strip() for parte in valor.replace(";", ",").split(","))
    return frozenset(UUID(parte) for parte in partes if parte)


def _is_public_name(host: str) -> bool:
    """Domínio com ponto; nem `localhost` nem IP local, privado ou não especificado."""
    if not host or host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "." in host
    return address.is_global


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # valores vêm do ambiente
