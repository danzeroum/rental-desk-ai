"""Lista "Para resolver" do Início do gestor (D068). Puro: recebe fatos, devolve itens.

Cada tipo de pendência vira no máximo um item, com exatamente uma ação. A ordem é por gravidade
(erro → alerta → info) e, dentro do mesmo nível, a ordem fixa de `_BUILDERS`. Os três primeiros
itens levam o botão primário. O menu lateral conta os itens desta mesma lista (`app/web/nav.py`),
então o número do Início e a lista nunca discordam.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Final

from app.core.config import TIMEZONE
from app.domain.hours import WEEKDAYS
from app.domain.render import plural
from app.domain.search import FRESHNESS_LIMIT

NIVEIS: Final = ("erro", "alerta", "info")
PRIMARIAS: Final = 3
MESES: Final = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
    "outubro", "novembro", "dezembro",
)  # fmt: skip


def hoje_por_extenso(now: datetime) -> str:
    """ "Segunda, 7 de dezembro": linha acima do título do Início, no fuso de São Paulo."""
    day = now.astimezone(TIMEZONE).date()
    weekday = WEEKDAYS[day.weekday()].removesuffix("-feira").capitalize()
    return f"{weekday}, {day.day} de {MESES[day.month - 1]}"


@dataclass(frozen=True)
class FilaItem:
    nivel: str
    icone: str
    titulo: str
    detalhe: str
    acao_texto: str
    acao_href: str
    primaria: bool = False
    so_gestor: bool = True
    """Ação em tela só de gestor; o corretor não vê o item."""


@dataclass(frozen=True)
class Falha:
    """Sincronização falhando (calendário iCal de uma casa ou planilha Google)."""

    nome: str
    falhas: int
    ultima_boa: datetime | None
    erro: str | None = None


@dataclass(frozen=True)
class Pendencias:
    """Fatos lidos do banco, sob RLS da imobiliária (montados em `app/web/nav.py`)."""

    telegram_parado: bool = False
    telegram_ultimo_envio: datetime | None = None
    passagens_abertas: int = 0
    passagem_mais_antiga: datetime | None = None
    passagem_resumo: str | None = None
    pessoa_equipe: str = "corretor"
    datas_atualizadas: datetime | None = None
    rascunhos: tuple[tuple[int, str], ...] = ()
    """(versão, id) das planilhas aguardando aprovação, da mais nova para a mais antiga."""
    calendarios_falhando: tuple[Falha, ...] = ()
    planilha_google: Falha | None = None
    implantacao: tuple[int, int, str] | None = None
    """(passos feitos, total, próximo passo) enquanto a imobiliária não está ativa."""


def _hora(moment: datetime, now: datetime) -> str:
    local, today = moment.astimezone(TIMEZONE), now.astimezone(TIMEZONE).date()
    return local.strftime("%H:%M") if local.date() == today else local.strftime("%d/%m, %H:%M")


def tempo_desde(created: datetime, now: datetime) -> str:
    """ "18 min", "26 h", "3 dias" (horas até 48 h): usado no Início e em Bloqueios."""
    minutes = max(int((now - created).total_seconds() // 60), 0)
    if minutes < 60:  # noqa: PLR2004
        return f"{minutes} min"
    hours = minutes // 60
    return f"{hours} h" if hours < 48 else plural(hours // 24, "dia", "dias")  # noqa: PLR2004


def _canal(p: Pendencias, now: datetime) -> FilaItem | None:
    if not p.telegram_parado:
        return None
    desde = (
        f"Nenhuma mensagem enviada desde {_hora(p.telegram_ultimo_envio, now)}."
        if p.telegram_ultimo_envio
        else "O bot não está recebendo mensagens."
    )
    return FilaItem(
        "erro", "alerta", "Telegram parou de responder",
        f"{desde} Clientes do Telegram estão sem resposta.", "Reconectar", "/painel/canais",
    )  # fmt: skip


def _passagens(p: Pendencias, now: datetime) -> FilaItem | None:
    if not p.passagens_abertas:
        return None
    titulo = plural(p.passagens_abertas, "passagem esperando", "passagens esperando")
    detalhe = "Ninguém assumiu ainda."
    if p.passagem_mais_antiga is not None:
        quem = "A mais antiga" if p.passagens_abertas > 1 else "Chegou"
        detalhe = f"{quem} há {tempo_desde(p.passagem_mais_antiga, now)}"
        detalhe += f": {p.passagem_resumo}." if p.passagem_resumo else "."
    return FilaItem(
        "alerta", "passagem", f"{titulo} {p.pessoa_equipe}", detalhe, "Ver passagens",
        "/painel/passagens", so_gestor=False,
    )  # fmt: skip


def _datas(p: Pendencias, now: datetime) -> FilaItem | None:
    updated = p.datas_atualizadas
    if updated is not None and now - updated <= FRESHNESS_LIMIT:
        return None
    titulo = (
        f"Datas sem confirmação há {tempo_desde(updated, now)}"
        if updated
        else "Datas das casas ainda não confirmadas"
    )
    return FilaItem(
        "alerta", "calendario", titulo,
        "Enquanto isso o assistente responde “disponibilidade a confirmar”.", "Conferir datas",
        "/painel/bloqueios", so_gestor=False,
    )  # fmt: skip


def _planilha(p: Pendencias, _now: datetime) -> FilaItem | None:
    if not p.rascunhos:
        return None
    if len(p.rascunhos) == 1:
        version, snapshot_id = p.rascunhos[0]
        titulo, href = (
            f"Versão {version} da planilha aguarda aprovação",
            f"/painel/dados/{snapshot_id}",
        )
    else:
        titulo, href = f"{len(p.rascunhos)} versões da planilha aguardam aprovação", "/painel/dados"
    return FilaItem(
        "alerta", "planilha", titulo, "Nada vai ao ar sem a sua aprovação.", "Conferir e aprovar",
        href,
    )  # fmt: skip


def _ultima_boa(falha: Falha, now: datetime) -> str:
    if falha.ultima_boa is None:
        return "Nenhuma leitura boa até agora."
    return f"Última leitura boa {_hora(falha.ultima_boa, now)}."


def _calendarios(p: Pendencias, now: datetime) -> FilaItem | None:
    if not p.calendarios_falhando:
        return None
    if len(p.calendarios_falhando) == 1:
        falha = p.calendarios_falhando[0]
        titulo = f"Calendário da {falha.nome} falhou {plural(falha.falhas, 'vez', 'vezes')}"
        detalhe = _ultima_boa(falha, now)
    else:
        nomes = ", ".join(f.nome for f in p.calendarios_falhando)
        titulo = f"Calendários de {len(p.calendarios_falhando)} casas estão falhando"
        detalhe = f"{nomes}. As datas dessas casas podem estar desatualizadas."
    return FilaItem("info", "atualizar", titulo, detalhe, "Ver calendários", "/painel/calendarios")


def _planilha_google(p: Pendencias, now: datetime) -> FilaItem | None:
    falha = p.planilha_google
    if falha is None:
        return None
    detalhe = falha.erro or _ultima_boa(falha, now)
    return FilaItem(
        "info", "atualizar", f"Planilha Google falhou {plural(falha.falhas, 'vez', 'vezes')}",
        detalhe, "Ver planilha", "/painel/dados",
    )  # fmt: skip


def _implantacao(p: Pendencias, _now: datetime) -> FilaItem | None:
    if p.implantacao is None:
        return None
    feitos, total, proximo = p.implantacao
    return FilaItem(
        "info", "inicio", f"Implantação: {feitos} de {total} passos feitos",
        f"Próximo passo: {proximo}.", "Continuar implantação", "/painel/implantacao",
    )  # fmt: skip


_BUILDERS: Final[tuple[Callable[[Pendencias, datetime], FilaItem | None], ...]] = (
    _canal, _passagens, _datas, _planilha, _calendarios, _planilha_google, _implantacao,
)  # fmt: skip


def montar_fila(p: Pendencias, now: datetime, *, gestor: bool = True) -> list[FilaItem]:
    """Itens em ordem de gravidade; primário nos três primeiros."""
    itens = [item for build in _BUILDERS if (item := build(p, now)) is not None]
    itens = [item for item in itens if gestor or not item.so_gestor]
    itens.sort(key=lambda item: NIVEIS.index(item.nivel))  # estável: mantém a ordem fixa
    return [replace(item, primaria=i < PRIMARIAS) for i, item in enumerate(itens)]
