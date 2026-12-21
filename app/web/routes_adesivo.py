"""Página pública do adesivo: `GET /a/{slug}/{código}` nos dois modos do mesmo motor de QR.

**Modo `fachada` (D131, intocado):** código numerado `PREFIXO-001`. Adesivo pareado → redirect
para a Tela-Ponte do imóvel (`/i/{slug}/{ref}?src=placa`), que aplica o DMN-04 completo. Sem par
→ página mínima com o WhatsApp do atendimento. Código malformado ou não emitido, slug inexistente
ou imobiliária fora de serviço → o mesmo 404 da Tela-Ponte.

**Modo `unidade_quarto` (D135):** token de 22 caracteres (`token_urlsafe(16)`, não enumerável).
Renderiza a página da unidade direto (sem redirect para `/i/{ref}`): Wi-Fi, check-out, regras,
recepção e até 3 parceiros curados. Sempre `X-Robots-Tag: noindex, nofollow` + `<meta robots>`.
CSP própria: `script-src 'self'` só para o botão de copiar e o beacon (arquivo estático, sem
inline). Sem cookie e sem IA: nunca depende do teto de custo do LLM.

- `POST /a/{slug}/{token}/ev/{evento}[/{vínculo}]`: beacon em lista fechada (`wifi_copied`,
  `rules_viewed`, `tour_card_clicked`); o corpo nunca é lido. Mesmo limite por IP.
- `GET /a/{slug}/{token}/go/recepcao` e `/go/parceiro/{vínculo}`: redirect fechado para o WhatsApp
  (destino só do cadastro), com o contexto de origem assinado (sem PII) no texto do parceiro.
- `Sec-GPC: 1` ou `DNT: 1` → a visita não entra na contagem (opt-out sem cookie).

**Consolidação na passagem (D136):** o texto que o hóspede manda ao parceiro é um resumo travado
(hospedagem, link da ficha e origem assinada). Destino conforme o modo do vínculo:
`whatsapp_externo` (WhatsApp do parceiro) ou `painel_takeover` (linha do turismo). Quem escreve
primeiro é sempre o hóspede: nada é disparado a frio. `GET /o/{origem}` mostra a ficha da
indicação, sem endereço, porta, quarto, Wi-Fi, token do QR ou dado do hóspede, sem script.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Final
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, status
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.rls import tenant_session
from app.domain import curadoria, sharing
from app.domain import telemetria_qr as tq
from app.domain import unidade_quarto as uq
from app.domain.lifecycle import OUT_OF_SERVICE
from app.models import Tenant
from app.web.common import templates
from app.web.routes_share import PUBLIC_HEADERS, _not_found, _rate_limited
from app.workers import unidade_quarto as wu
from app.workers.kit_fisico import adesivo_publico
from app.workers.sharing import Storefront, storefront, tenant_by_slug

router = APIRouter()
CODIGO: Final = re.compile(r"^[A-Z0-9]{6}-\d{3}$")
UNIDADE_HEADERS: Final = {
    **PUBLIC_HEADERS,
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; "
        "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}
LGPD: Final = (
    "Esta página não usa cookies e não guarda seu IP nem seu aparelho. Contamos só aberturas e "
    "toques, de forma anônima, para a hospedagem saber o que ajuda. Navegador com “Não "
    "rastrear” (DNT/GPC) fica fora da contagem."
)


async def _localizar(
    sessions: async_sessionmaker[AsyncSession], slug: str, codigo: str
) -> tuple[Storefront, str | None]:
    """Vitrine da imobiliária e REF pareada (ou `None`); `LookupError` → o 404 público."""
    if not CODIGO.fullmatch(codigo) or len(slug) > 60:  # noqa: PLR2004 - coluna `tenant.slug`
        raise LookupError(codigo)
    tenant_id = await tenant_by_slug(sessions, slug)
    if tenant_id is None:
        raise LookupError(slug)
    async with tenant_session(sessions, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None or tenant.status in OUT_OF_SERVICE:
            raise LookupError(slug)
        ref = await adesivo_publico(session, codigo)
        return await storefront(session, tenant), ref


async def _fachada(request: Request, slug: str, codigo: str) -> Response:
    codigo = codigo.strip().upper()
    try:
        store, ref = await _localizar(request.app.state.sessions, slug, codigo)
    except LookupError:
        return _not_found()
    if ref is not None:
        destino = f"/i/{store.slug}/{ref}?src={sharing.Source.PLACA.value}"
        return RedirectResponse(destino, status.HTTP_303_SEE_OTHER, headers=PUBLIC_HEADERS)
    whatsapp = sharing.whatsapp_url(store.whatsapp, codigo) if store.whatsapp else None
    response = templates.TemplateResponse(
        request, "public/adesivo.html",
        {"store": store, "codigo": codigo, "whatsapp": whatsapp, "notice": sharing.SUBJECT_NOTICE},
    )  # fmt: skip
    response.headers.update(PUBLIC_HEADERS)
    return response


@router.get("/a/{slug}/{codigo}")
async def adesivo(request: Request, slug: str, codigo: str, perfil: str | None = None) -> Response:
    if (limited := await _rate_limited(request)) is not None:
        return limited
    if uq.modo_do_codigo(codigo.strip()) is uq.ModoPonte.UNIDADE_QUARTO:
        return await _unidade(request, slug, codigo.strip(), perfil)
    return await _fachada(request, slug, codigo)


# --- Modo unidade_quarto ----------------------------------------------------------------------


def _agora() -> datetime:
    return datetime.now(UTC)


def _sem_rastreio(request: Request) -> bool:
    return request.headers.get("sec-gpc") == "1" or request.headers.get("dnt") == "1"


def _origem(request: Request, unidade_id: uuid.UUID) -> tuple[str, str, str]:
    ip = request.client.host if request.client else "desconhecido"
    return ip, request.headers.get("user-agent", ""), curadoria.placement_id(unidade_id)


async def _contar(
    request: Request, tenant_id: uuid.UUID, unidade_id: uuid.UUID, evento: tq.EventoQR,
    vinculo_id: uuid.UUID | None = None,
) -> None:  # fmt: skip
    """Só gente (robô e prévia de link não contam), só uma vez a cada 30 min, sem DNT/GPC."""
    if _sem_rastreio(request) or not tq.humano(request.headers.get("user-agent")):
        return
    state = request.app.state
    origem = _origem(request, unidade_id)
    if not await wu.primeira_vez(state.redis, tenant_id, origem, evento, _agora()):
        return
    await wu.gravar_evento(
        state.sessions, tenant_id, evento, unidade_id=unidade_id, partner_link_id=vinculo_id
    )


def _base(slug: str, token: str) -> str:
    return f"/a/{slug}/{token}"


async def _unidade(request: Request, slug: str, token: str, perfil: str | None) -> Response:
    state = request.app.state
    try:
        tenant_id, unidade_id = await wu.localizar(state.sessions, slug, token)
        dados = await wu.pagina(
            state.sessions, state.keyring, tenant_id, unidade_id, agora=_agora(),
            tag=curadoria.parse_tag(perfil),
        )  # fmt: skip
    except LookupError:
        return _not_found()
    await _contar(request, tenant_id, unidade_id, tq.EventoQR.QR_SCAN_OPENED)
    response = templates.TemplateResponse(
        request, "public/unidade_quarto.html",
        {
            "p": dados, "base": _base(dados.store.slug, token), "tags": curadoria.TAG_ROTULO,
            "faixa": curadoria.faixa_texto, "lgpd": LGPD,
            "dominio": urlsplit(state.settings.public_base_url).hostname or "",
        },
    )  # fmt: skip
    response.headers.update(UNIDADE_HEADERS)
    return response


async def _beacon(
    request: Request, slug: str, token: str, evento: str, vinculo: str | None
) -> Response:
    if (limited := await _rate_limited(request)) is not None:
        return limited
    tipo = tq.parse_beacon(evento)
    vinculo_id = _uuid(vinculo) if vinculo is not None else None
    if tipo is None or (vinculo is not None and vinculo_id is None):
        return _not_found()
    if (tipo in tq.COM_VINCULO) != (vinculo_id is not None):
        return _not_found()
    state = request.app.state
    try:
        tenant_id, unidade_id = await wu.localizar(state.sessions, slug, token)
    except LookupError:
        return _not_found()
    if vinculo_id is not None and not await wu.vinculo_visivel(
        state.sessions, tenant_id, vinculo_id
    ):
        return _not_found()
    await _contar(request, tenant_id, unidade_id, tipo, vinculo_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT, headers=PUBLIC_HEADERS)


@router.post("/a/{slug}/{token}/ev/{evento}")
async def beacon(request: Request, slug: str, token: str, evento: str) -> Response:
    """Corpo ignorado (nunca lido): só o nome do evento da lista fechada vale."""
    return await _beacon(request, slug, token, evento, None)


@router.post("/a/{slug}/{token}/ev/{evento}/{vinculo}")
async def beacon_vinculo(
    request: Request, slug: str, token: str, evento: str, vinculo: str
) -> Response:
    return await _beacon(request, slug, token, evento, vinculo)


def _uuid(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def _redirect(destino: str) -> Response:
    return RedirectResponse(destino, status.HTTP_303_SEE_OTHER, headers=PUBLIC_HEADERS)


@router.get("/a/{slug}/{token}/go/recepcao")
async def go_recepcao(request: Request, slug: str, token: str) -> Response:
    if (limited := await _rate_limited(request)) is not None:
        return limited
    state = request.app.state
    try:
        tenant_id, unidade_id = await wu.localizar(state.sessions, slug, token)
        dados = await wu.pagina(
            state.sessions, state.keyring, tenant_id, unidade_id, agora=_agora(), tag=None
        )
    except LookupError:
        return _not_found()
    numero = dados.vista.whatsapp_recepcao
    if not numero:
        return _not_found()
    await _contar(request, tenant_id, unidade_id, tq.EventoQR.RECEPTION_CLICKED)
    return _redirect(f"https://wa.me/{numero}")


@router.get("/a/{slug}/{token}/go/parceiro/{vinculo}")
async def go_parceiro(request: Request, slug: str, token: str, vinculo: str) -> Response:
    if (limited := await _rate_limited(request)) is not None:
        return limited
    state = request.app.state
    vinculo_id = _uuid(vinculo)
    if vinculo_id is None:
        return _not_found()
    try:
        tenant_id, unidade_id = await wu.localizar(state.sessions, slug, token)
    except LookupError:
        return _not_found()
    parceiro = await wu.vinculo_visivel(state.sessions, tenant_id, vinculo_id)
    if parceiro is None:
        return _not_found()
    settings = state.settings
    origem = curadoria.assinar_origem(_chave(request), unidade_id, vinculo_id)
    nome = await wu.nome_hospedagem(state.sessions, tenant_id)
    await _contar(request, tenant_id, unidade_id, tq.EventoQR.WHATSAPP_HANDOFF_STARTED, vinculo_id)
    ficha = f"{settings.public_base_url.rstrip('/')}/o/{origem}"
    mensagem = curadoria.mensagem_whatsapp(nome, origem, ficha)
    destino = curadoria.destino_whatsapp(parceiro, settings.atribuicao_turismo_whatsapp)
    return _redirect(curadoria.link_whatsapp(destino, mensagem))


def _chave(request: Request) -> bytes:
    return curadoria.chave_origem(request.app.state.settings.secret_key.get_secret_value())


@router.get("/o/{origem}")
async def ficha_origem(request: Request, origem: str) -> Response:
    """Ficha da indicação (D136): o link vai no resumo travado que o hóspede manda ao parceiro.
    Origem assinada inválida, unidade desligada ou parceiro fora da vitrine → o 404 público."""
    if (limited := await _rate_limited(request)) is not None:
        return limited
    if len(origem) > 40:  # noqa: PLR2004 - 12 + 8 + 16 hex e dois pontos
        return _not_found()
    try:
        ficha = await wu.ficha_da_origem(
            request.app.state.sessions, _chave(request), origem, _agora()
        )
    except LookupError:
        return _not_found()
    response = templates.TemplateResponse(
        request, "public/ficha_origem.html",
        {"ficha": ficha, "tags": curadoria.TAG_ROTULO, "faixa": curadoria.faixa_texto},
    )  # fmt: skip
    response.headers.update(PUBLIC_HEADERS)
    return response
