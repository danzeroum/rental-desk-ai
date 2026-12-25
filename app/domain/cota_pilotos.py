"""Cota de pilotos em inteiros sobre btv-meter (PR B, pilares BTV).

Motor puro, sem I/O: monta a politica de limites do piloto (aviso → desaceleração → bloqueio),
avalia cada metrica na janela UTC e produz a telemetria agregada Zero-PII. Toda conta é inteira:
`cost_micros` é milionésimo de real — nunca float, nem aqui, nem no banco.

Regras da casa preservadas:
- nenhuma estimativa inventada: sem preço configurado, o custo não existe e nada é somado;
- o disjuntor de custo (D135) continua soberano no mês; esta cota adiciona as faixas por uso;
- a Ficha Web estática nunca depende deste módulo e não cai quando o LLM pausa.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Final

from btv_meter.engine import evaluate_quota
from btv_meter.models import Decision, Policy, PolicyRule

MILHAO: Final = Decimal(1_000_000)
ZERO: Final = Decimal(0)
_TETO_MINIMO_MICROS: Final = 10_000

METRIC_LLM_TURNS: Final = "llm_turns"
METRIC_OUTBOUND: Final = "outbound_messages"
METRIC_COST_MICROS: Final = "cost_micros"

ESCALA_ORDENACAO: Final = {"allow": 0, "warn": 1, "throttle": 2, "block": 3}


def micros_brl(valor: Decimal | None) -> int:
    """Converte BRL (Decimal, ≤ 6 casas) em micros inteiros, sem arredondamento escondido.

    `None` vira 0 (sem preço configurado ≠ erro); quantidades acima da escala permitida
    levantam `ValueError` em vez de estourar implicitamente.
    """
    if valor is None:
        return 0
    try:
        inteiro = (valor * MILHAO).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:  # pragma: no cover - entrada fora do domínio
        raise ValueError("valor monetário inválido") from exc
    if inteiro > 2**63 - 1:  # pragma: no cover - proteção contra overflow do BIGINT
        raise ValueError("valor monetário fora da escala")
    return int(inteiro)


def brl_de_micros(micros: int) -> Decimal:
    """Inversa exata: micros → BRL com 6 casas (para exibição no Pulso/Cockpit)."""
    if micros < 0:  # pragma: no cover
        raise ValueError("micros não pode ser negativo")
    return Decimal(micros) / MILHAO


@dataclass(frozen=True)
class LimitesPiloto:
    """Faixas determinísticas (inteiros). Cada metrica tem aviso, limite e teto duro."""

    llm_warn: int = 80
    llm_throttle: int = 120
    llm_hard: int = 150
    outbound_warn: int = 50
    outbound_throttle: int = 80
    outbound_hard: int = 100
    custo_mes_micros_warn: int | None = None
    custo_mes_micros_throttle: int | None = None
    custo_mes_micros_hard: int | None = None

    @classmethod
    def com_teto_brl(cls, teto_mensal_brl: Decimal) -> LimitesPiloto:
        """Deriva a faixa de custo mensal a partir do teto existente (D135): 70% / 90% / 100%."""
        if teto_mensal_brl <= ZERO:  # pragma: no cover
            raise ValueError("teto mensal precisa ser positivo")
        cap = micros_brl(teto_mensal_brl)
        if cap < _TETO_MINIMO_MICROS:  # pragma: no cover - tetos ridículos não viram regra
            raise ValueError("teto mensal abaixo da escala mínima de micros")
        return cls(
            custo_mes_micros_warn=int(cap * 7 // 10),
            custo_mes_micros_throttle=int(cap * 9 // 10),
            custo_mes_micros_hard=cap,
        )

    def valida(self) -> None:
        """Checa consistência das três escadas antes de montar a politica."""
        for nome, (w, t, h) in {
            "llm_turns": (self.llm_warn, self.llm_throttle, self.llm_hard),
            "outbound_messages": (self.outbound_warn, self.outbound_throttle, self.outbound_hard),
        }.items():
            if not 0 < w < t <= h:
                raise ValueError(f"limites inválidos para {nome}: {w} < {t} <= {h} deve valer")
        if self.custo_mes_micros_warn is not None:
            w, t, h = (
                self.custo_mes_micros_warn,
                self.custo_mes_micros_throttle,
                self.custo_mes_micros_hard,
            )
            # Quando o aviso de custo existe, os tres pontos vêm juntos (com_teto_brl).
            if t is None or h is None or not (0 < w < t <= h):
                raise ValueError("limites de custo invalidos")


def montar_politica(lim: LimitesPiloto, *, policy_id: str = "rentaldesk.pilotos.cota.v1") -> Policy:
    """Monta a politica btv-meter do piloto a partir dos limites declarados."""
    lim.valida()
    teto = lim.custo_mes_micros_hard
    # O teto so e anexado quando definido: o schema do btv-meter rejeita valores nulos.
    teto_kw: dict[str, int] = {} if teto is None else {"max_cost_micros": teto}
    regras: list[PolicyRule] = [
        PolicyRule(
            metric_name=METRIC_LLM_TURNS,
            unit=METRIC_LLM_TURNS,
            metric_kind="efficiency",
            window_kind="day",
            warn_threshold=lim.llm_warn,
            throttle_threshold=lim.llm_throttle,
            hard_limit=lim.llm_hard,
            **teto_kw,
        ),
        PolicyRule(
            metric_name=METRIC_OUTBOUND,
            unit=METRIC_OUTBOUND,
            metric_kind="effectiveness",
            window_kind="day",
            warn_threshold=lim.outbound_warn,
            throttle_threshold=lim.outbound_throttle,
            hard_limit=lim.outbound_hard,
            **teto_kw,
        ),
    ]
    if lim.custo_mes_micros_hard is not None:
        regras.append(
            PolicyRule(
                metric_name=METRIC_COST_MICROS,
                unit=METRIC_COST_MICROS,
                metric_kind="efficiency",
                window_kind="month",
                warn_threshold=lim.custo_mes_micros_warn or lim.custo_mes_micros_hard // 2,
                throttle_threshold=lim.custo_mes_micros_throttle or lim.custo_mes_micros_hard - 1,
                hard_limit=lim.custo_mes_micros_hard,
            )
        )
    return Policy.model_validate(
        {"schema_version": "btv.meter.policy.v1", "policy_id": policy_id, "rules": tuple(regras)}
    )


def decidir_cota(
    politica: Policy,
    *,
    tenant_ref: str,
    unidades: Mapping[str, tuple[int, int]],
    agora: datetime | None = None,
    custos: Mapping[str, tuple[int, int]] | None = None,
) -> dict[str, Decision]:
    """Avalia uma decisao por metrica presente em `unidades` (corrente, pedido).

    Métricas ausentes ficam de fora (cada chamadora só fornece o que mediu);
    valores não inteiros ou negativos são rejeitados pelo próprio btv-meter.
    `custos`, quando informado, carrega `(custo_atual_micros, custo_pedido_micros)` por
    metrica — é ele que faz o `budget_exceeded` fechar a escada em block (D6).
    """
    decidido: dict[str, Decision] = {}
    referencia = agora.astimezone(UTC) if agora is not None else datetime.now(UTC)
    despesas = custos or {}
    for metrico, (atual, pedido) in unidades.items():
        custo_agora, custo_pedido = despesas.get(metrico, (0, 0))
        decisao = evaluate_quota(
            politica,
            decision_id=f"{tenant_ref}:{metrico}:{int(referencia.timestamp())}",
            tenant_ref=tenant_ref,
            metric_name=metrico,
            current_usage=int(atual),
            requested_units=int(pedido),
            current_cost_micros=int(custo_agora),
            requested_cost_micros=int(custo_pedido),
            evaluated_at=referencia,
            metadata={"componente": "cota_pilotos"},
        )
        decidido[metrico] = decisao
    return decidido


def nivel_escada(decisoes: Mapping[str, Decision]) -> str:
    """Nível mais grave entre as decisoes avaliadas (`allow|warn|throttle|block`)."""
    pior = 0
    acao = "allow"
    for decisao in decisoes.values():
        grau = ESCALA_ORDENACAO.get(decisao.action, 0)
        if grau > pior:
            pior, acao = grau, decisao.action
    return acao


def houve_bloqueio(decisoes: Mapping[str, Decision]) -> bool:
    return any(d.action == "block" for d in decisoes.values())


def decisao_publica(decisao: Decision) -> dict[str, Any]:
    """Envelope JSON seguro para log/evento (Zero-PII: referências opacas + inteiros)."""
    return decisao.to_json_dict()


def resumo_operacional_zeropi(
    eventos: Sequence[Mapping[str, Any]],
    *,
    inicio: datetime,
    fim: datetime,
) -> dict[str, Any]:
    """Telemetria semanal agregada por imobiliária: somente metadados opacos e inteiros.

    Aceita tanto registros de uso (`quantity`/`cost_micros`) quanto rollups
    (`quantity_total`/`cost_micros_total`); ignora qualquer conteúdo de conversa — porque
    nenhum campo desses existe nos eventos medidos.
    """
    acumulado: dict[str, dict[str, int]] = {}
    for ev in eventos:
        ref = str(ev.get("tenant_ref") or "")
        if not ref:
            continue
        metrico = str(ev.get("metric_name") or "")
        quantidade = int(ev.get("quantity") or ev.get("quantity_total") or 0)
        custo = int(ev.get("cost_micros") or ev.get("cost_micros_total") or 0)
        item = acumulado.setdefault(ref, {})
        # Quantidade conta so metrias de unidade (turnos/mensagens); cost_micros e o
        # acumulador monetario puro do tenant — nunca recebe contagem de outras unidades.
        if metrico in (METRIC_LLM_TURNS, METRIC_OUTBOUND):
            item[metrico] = item.get(metrico, 0) + quantidade
        item["cost_micros"] = item.get("cost_micros", 0) + custo

    por_tenant = []
    totais: dict[str, int] = {METRIC_LLM_TURNS: 0, METRIC_OUTBOUND: 0, METRIC_COST_MICROS: 0}
    for ref in sorted(acumulado):
        item = acumulado[ref]
        linha: dict[str, Any] = {"tenant_ref": ref}
        for metrico in (METRIC_LLM_TURNS, METRIC_OUTBOUND, METRIC_COST_MICROS):
            linha[metrico] = int(item.get(metrico, 0))
            totais[metrico] += int(item.get(metrico, 0))
        por_tenant.append(linha)
    return {
        "versao": "zeropi.cota.v1",
        "janela": {
            "inicio": _iso(inicio),
            "fim": _iso(fim),
        },
        "por_tenant": por_tenant,
        "totais": totais,
    }


def _iso(momento: datetime) -> str:
    return momento.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


__all__ = [
    "METRIC_COST_MICROS",
    "METRIC_LLM_TURNS",
    "METRIC_OUTBOUND",
    "MILHAO",
    "LimitesPiloto",
    "brl_de_micros",
    "decidir_cota",
    "decisao_publica",
    "houve_bloqueio",
    "micros_brl",
    "montar_politica",
    "nivel_escada",
    "resumo_operacional_zeropi",
]
