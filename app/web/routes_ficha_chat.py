"""Chat embutido na Ficha Web (D139): rotas `/i/{slug}/{ref}/chat/*`, mesma origem, sem CORS.

- **Fail-closed pelo modo:** fora de `galeria_chat` (ou imobiliária fora de serviço, imóvel fora
  do catálogo ativo aprovado, slug ou código estranhos) toda rota responde o mesmo 404.
- **Sessão:** `session_ref` assinado (HMAC, 24 h, preso à imobiliária e ao imóvel) no cabeçalho
  `X-Ficha-Sessao`. Assinatura errada, prazo vencido ou escopo trocado: o mesmo 401.
- **Limites por hash de IP** (nunca o IP cru): sessões por hora e mensagens por minuto, os mesmos
  números do chat do site (D082). Teto de 12 turnos digitados por sessão; chips não contam.
- **Degradação graciosa:** com o LLM pausado o chat devolve uma frase fixa e o WhatsApp; a ficha
  (`GET /i/...`) não chama nada daqui e segue no ar.
- **Telemetria:** `faq_chip_clicked` e `handoff_cta_clicked` contados no servidor;
  `gallery_swiped` pelo beacon. Só visitante humano, sem DNT/GPC, agregado e sem IP.

O módulo `app/api/webchat.py` (chat do site, com CORS por origem) não é usado nem alterado.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any, Final

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse, RedirectResponse, Response
from redis.exceptions import RedisError

from app.core.logging import get_logger
from app.domain import ficha_chat, ficha_chips, session_ref, sharing, webchat
from app.web.routes_share import PUBLIC_HEADERS, excedeu
from app.workers.custos import CustosService
from app.workers.ficha_chat import Alvo, FichaChatService, alvo
from app.workers.sharing import count_event

log = get_logger(__name__)
router = APIRouter(prefix="/i/{slug}/{ref}/chat")

SESSAO_HEADER: Final = "x-ficha-sessao"
MAX_CORPO: Final = 8_000
JSON_HEADERS: Final = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
NAO_ENCONTRADO: Final = "não encontrado"
SESSAO_INVALIDA: Final = "sessão inválida ou vencida; recarregue a página"
INDISPONIVEL: Final = "O chat está indisponível no momento. Fale com a equipe pelo WhatsApp."


def _json(payload: dict[str, Any], status_code: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status_code, headers=JSON_HEADERS)


def _erro(status_code: int, mensagem: str, **extra: Any) -> JSONResponse:
    return _json({"erro": mensagem, **extra}, status_code)


def _agora(request: Request) -> datetime:
    clock = getattr(request.app.state, "auth", None)
    return clock.clock() if clock is not None else datetime.now(UTC)


def _servico(request: Request) -> FichaChatService:
    state = request.app.state
    custos = CustosService.from_settings(state.sessions, state.settings)
    return FichaChatService(state.sessions, state.redis, state.queue, custos)


def _chave(request: Request) -> bytes:
    return session_ref.chave(request.app.state.settings.secret_key.get_secret_value())


async def _alvo(request: Request, slug: str, ref: str) -> Alvo | None:
    code = sharing.parse_ref(ref)
    if code is None or len(slug) > 60:  # noqa: PLR2004 - tamanho da coluna `tenant.slug`
        return None
    return await alvo(request.app.state.sessions, slug, code)


async def _com_sessao(request: Request, slug: str, ref: str) -> tuple[Alvo, str] | JSONResponse:
    """Ficha com chat + `session_ref` conferido; senão o erro pronto (404 ou 401)."""
    a = await _alvo(request, slug, ref)
    if a is None:
        return _erro(status.HTTP_404_NOT_FOUND, NAO_ENCONTRADO)
    sid = _sid(request, a)
    if sid is None:
        return _erro(status.HTTP_401_UNAUTHORIZED, SESSAO_INVALIDA)
    return a, sid


def _sid(request: Request, a: Alvo) -> str | None:
    resultado = session_ref.conferir(
        _chave(request), request.headers.get(SESSAO_HEADER), a.tenant_id, a.code, _agora(request)
    )
    if isinstance(resultado, session_ref.Recusa):
        log.info("ficha_chat_sessao_recusada", motivo=resultado.value)
        return None
    return resultado


async def _corpo(request: Request) -> dict[str, Any] | None:
    corpo = await request.body()
    if len(corpo) > MAX_CORPO:
        return None
    try:
        dados = json.loads(corpo or b"{}")
    except ValueError:
        return None
    return dados if isinstance(dados, dict) else None


async def _limite(request: Request, tipo: str, limite: int, janela: int) -> JSONResponse | None:
    retry = await excedeu(request, f"chat_{tipo}", limite, janela)
    if retry is None:
        return None
    resposta = _erro(status.HTTP_429_TOO_MANY_REQUESTS, "Muitas tentativas seguidas. Aguarde.")
    resposta.headers["Retry-After"] = str(retry)
    return resposta


def _nao_rastrear(request: Request) -> bool:
    return request.headers.get("sec-gpc") == "1" or request.headers.get("dnt") == "1"


async def _contar(request: Request, a: Alvo, evento: ficha_chat.EventoFicha) -> None:
    bucket = sharing.classify_visitor(request.headers.get("user-agent"))
    if not ficha_chat.conta(bucket, nao_rastrear=_nao_rastrear(request)):
        return
    source = sharing.parse_source(request.query_params.get("src"))
    key = (a.code, source, bucket, sharing.EventType(evento.value))
    await count_event(request.app.state.sessions, a.tenant_id, key, _agora(request))


def _whatsapp(a: Alvo) -> str | None:
    return f"/i/{a.slug}/{a.code}/chat/whatsapp" if a.whatsapp else None


def _estado(estado: ficha_chat.EstadoChat, a: Alvo, usados: int) -> dict[str, Any]:
    aviso = {
        ficha_chat.EstadoChat.LIMITE: ficha_chat.LIMITE_TEXTO,
        ficha_chat.EstadoChat.PAUSADO: ficha_chat.PAUSADO_TEXTO,
    }.get(estado)
    return {
        "estado": estado.value, "restantes": ficha_chat.turnos_restantes(usados),
        "aviso": aviso, "whatsapp": _whatsapp(a),
    }  # fmt: skip


@router.post("/sessao")
async def abrir_sessao(request: Request, slug: str, ref: str) -> Response:
    a = await _alvo(request, slug, ref)
    if a is None:
        return _erro(status.HTTP_404_NOT_FOUND, NAO_ENCONTRADO)
    settings = request.app.state.settings
    limite = settings.webchat_sessions_per_ip_per_hour
    if (barrado := await _limite(request, "sessao", limite, 3600)) is not None:
        return barrado
    token, sid = session_ref.emitir(_chave(request), a.tenant_id, a.code, _agora(request))
    servico = _servico(request)
    try:
        await servico.abrir(sid, a.code)
        estado = await servico.estado(a, sid, _agora(request))
    except RedisError as exc:
        log.warning("ficha_chat_indisponivel", error_type=type(exc).__name__)
        return _erro(status.HTTP_503_SERVICE_UNAVAILABLE, INDISPONIVEL, whatsapp=_whatsapp(a))
    chips = [{"topico": c.topico.value, "rotulo": c.rotulo} for c in ficha_chips.chips(a.prop)]
    return _json(
        {"sessao": token, "chips": chips, "teto": ficha_chat.TETO_TURNOS, **_estado(estado, a, 0)},
        status.HTTP_201_CREATED,
    )


@router.post("/mensagens")
async def enviar(request: Request, slug: str, ref: str) -> Response:
    entrada = await _com_sessao(request, slug, ref)
    if isinstance(entrada, JSONResponse):
        return entrada
    a, sid = entrada
    limite = request.app.state.settings.webchat_messages_per_ip_per_minute
    if (barrado := await _limite(request, "msg", limite, 60)) is not None:
        return barrado
    dados = await _corpo(request)
    if dados is None:
        return _erro(status.HTTP_400_BAD_REQUEST, "pedido inválido")
    client_id = str(dados.get("id") or "")
    if not webchat.CLIENT_ID_FORMAT.match(client_id):
        client_id = str(uuid.uuid4())
    servico = _servico(request)
    try:
        estado = await servico.enviar(
            a, sid, str(dados.get("texto") or ""), client_id, _agora(request)
        )
        usados = await servico.turnos(sid)
    except RedisError as exc:
        log.warning("ficha_chat_indisponivel", error_type=type(exc).__name__)
        return _erro(status.HTTP_503_SERVICE_UNAVAILABLE, INDISPONIVEL, whatsapp=_whatsapp(a))
    return _resposta_envio(estado, a, usados)


def _resposta_envio(estado: ficha_chat.EstadoChat | None, a: Alvo, usados: int) -> JSONResponse:
    """Aceito = 202 (no 12º turno o estado já mostra o limite); recusado = 200 com o motivo."""
    if estado is None:
        return _erro(status.HTTP_400_BAD_REQUEST, "mensagem vazia")
    if estado is not ficha_chat.EstadoChat.ATIVO:
        return _json(_estado(estado, a, usados))
    depois = ficha_chat.estado(turnos_usados=usados, llm_pausado=False)
    return _json(_estado(depois, a, usados), status.HTTP_202_ACCEPTED)


def _cursor(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@router.get("/mensagens")
async def listar(request: Request, slug: str, ref: str, depois: str | None = None) -> Response:
    entrada = await _com_sessao(request, slug, ref)
    if isinstance(entrada, JSONResponse):
        return entrada
    a, sid = entrada
    apos = _cursor(depois)
    if depois and apos is None:
        return _erro(status.HTTP_400_BAD_REQUEST, "cursor inválido")
    itens, aguardando = await _servico(request).mensagens(a, sid, apos)
    cursor = itens[-1].em if itens else (apos.isoformat() if apos else None)
    mensagens = [{"id": i.id, "de": i.de, "texto": i.texto, "em": i.em} for i in itens]
    return _json({"mensagens": mensagens, "cursor": cursor, "aguardando": aguardando})


@router.post("/chip")
async def chip(request: Request, slug: str, ref: str) -> Response:
    entrada = await _com_sessao(request, slug, ref)
    if isinstance(entrada, JSONResponse):
        return entrada
    a, sid = entrada
    limite = request.app.state.settings.webchat_messages_per_ip_per_minute
    if (barrado := await _limite(request, "chip", limite, 60)) is not None:
        return barrado
    dados = await _corpo(request)
    topico = ficha_chips.parse(str((dados or {}).get("topico") or ""))
    if topico is None:
        return _erro(status.HTTP_404_NOT_FOUND, NAO_ENCONTRADO)
    try:
        texto = await _servico(request).chip(a, sid, topico)
    except RedisError as exc:
        log.warning("ficha_chat_indisponivel", error_type=type(exc).__name__)
        return _erro(status.HTTP_503_SERVICE_UNAVAILABLE, INDISPONIVEL, whatsapp=_whatsapp(a))
    if texto is None:
        return _erro(status.HTTP_404_NOT_FOUND, NAO_ENCONTRADO)
    await _contar(request, a, ficha_chat.EventoFicha.FAQ_CHIP_CLICKED)
    return _json({"pergunta": ficha_chips.ROTULOS[topico], "resposta": texto,
                  "fonte": ficha_chips.FONTE})  # fmt: skip


@router.post("/evento")
async def evento(request: Request, slug: str, ref: str) -> Response:
    """Beacon da galeria: sem corpo útil além do nome do evento da lista fechada."""
    a = await _alvo(request, slug, ref)
    if a is None:
        return _erro(status.HTTP_404_NOT_FOUND, NAO_ENCONTRADO)
    if await excedeu(request, "chat_evento", request.app.state.settings.share_rate_per_minute):
        return Response(status_code=status.HTTP_204_NO_CONTENT, headers=JSON_HEADERS)
    dados = await _corpo(request)
    nome = ficha_chat.parse_beacon(str((dados or {}).get("evento") or ""))
    if nome is not None:
        await _contar(request, a, nome)
    return Response(status_code=status.HTTP_204_NO_CONTENT, headers=JSON_HEADERS)


@router.get("/whatsapp")
async def whatsapp(request: Request, slug: str, ref: str) -> Response:
    """CTA do chat para o WhatsApp da imobiliária (destino só do cadastro)."""
    a = await _alvo(request, slug, ref)
    if a is None or a.whatsapp is None:
        return Response(
            "Página não encontrada.", status_code=status.HTTP_404_NOT_FOUND,
            headers=PUBLIC_HEADERS, media_type="text/plain",
        )  # fmt: skip
    if await excedeu(request, "page", request.app.state.settings.share_rate_per_minute) is None:
        await _contar(request, a, ficha_chat.EventoFicha.HANDOFF_CTA_CLICKED)
    destino = sharing.whatsapp_url(a.whatsapp, a.code)
    return RedirectResponse(destino, status_code=status.HTTP_302_FOUND, headers=PUBLIC_HEADERS)
