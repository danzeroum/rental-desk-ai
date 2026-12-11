"""Contrato entre o código e os desenhos de processo (D098): os números.

Duas pontas amarradas:

1. **Números.** Os desenhos BPMN e as tabelas DMN de `docs/processos/` mostram prazos, limites e
   contagens (10 min de rodízio, 24 h de janela, 3 opções, 180 dias…). A fonte desses números é o
   código; `parametros()` diz de onde cada um vem, e `docs/processos/parametros.json` é a cópia que
   o gerador dos desenhos lê (os desenhos não têm número digitado à mão).
2. **Estrutura.** `CONTRATO` liga cada valor dos enums que o motor decide (motivo de não responder,
   ação, motivo da passagem, passo do escalonamento) à regra DMN ou ao nó BPMN que o desenha.
   Valor novo no código sem lugar no desenho, ou regra/nó apagado do desenho, quebra o teste.

    python -m app.processos            # reescreve docs/processos/parametros.json
    python -m app.processos --conferir # sai com erro se o arquivo não bate com o código

Os testes (`tests/unit/test_processos_coerencia.py`) conferem as duas pontas: o arquivo bate com o
código, os desenhos foram gerados a partir deste arquivo, a tabela DMN-02.5 decide igual ao código
nos limites e o contrato de estrutura cobre os enums nos dois sentidos. Mudou um número no código:
rode o comando, regenere os desenhos (`docs/processos/README.md`) e faça o commit junto.

Regras numéricas:
- tempo guardado em segundos, mostrado na unidade do desenho (min, h, s, dias);
- `relogio`: "comercial" conta só no horário da equipe (escalonamento); "corrido" é o relógio de
  parede (janela de 24 h do WhatsApp, silêncio, retenção);
- `tipo`: "fixo" está no código; "padrão" vem de configuração (variável de ambiente ou ajuste da
  imobiliária) e o desenho mostra o valor padrão, dizendo que é ajustável;
- a comparação ("a partir de" ou "mais de") fica na célula da tabela DMN, e o teste roda a tabela
  contra o código nos limites (um minuto antes, no minuto e depois).
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import asdict, dataclass
from datetime import timedelta
from enum import StrEnum
from pathlib import Path
from typing import Final

from app.core.config import Settings
from app.domain import agenda, decision, escalation, search
from app.scheduler import app as scheduler
from app.workers import engine, handoffs, ingest, retention
from app.workers.processor import SkipReason
from app.workers.visits import WHATSAPP_WINDOW

ARQUIVO: Final = Path(__file__).resolve().parents[1] / "docs" / "processos" / "parametros.json"
UNIDADES: Final = {"s": 1, "min": 60, "h": 3600, "dias": 86400}
"""Unidades de tempo e quantos segundos cada uma tem."""


@dataclass(frozen=True)
class Parametro:
    valor: int
    unidade: str
    fonte: str
    tipo: str = "fixo"
    relogio: str | None = None

    @property
    def segundos(self) -> int | None:
        return self.valor * UNIDADES[self.unidade] if self.unidade in UNIDADES else None


def _tempo(delta: timedelta, unidade: str, fonte: str, **extra: str) -> Parametro:
    segundos = int(delta.total_seconds())
    valor, resto = divmod(segundos, UNIDADES[unidade])
    if resto:
        raise ValueError(f"{fonte}: {segundos} s não é um número inteiro de {unidade}")
    return Parametro(valor, unidade, fonte, **extra)


def _padrao(campo: str) -> int:
    default = Settings.model_fields[campo].default
    if not isinstance(default, int | float):
        raise TypeError(f"Settings.{campo} sem padrão numérico")
    if default != int(default):
        raise ValueError(f"Settings.{campo} = {default}: o desenho só mostra número inteiro")
    return int(default)


def parametros() -> dict[str, Parametro]:
    """Os números que aparecem nos desenhos, lidos do código."""
    env = {"tipo": "padrão (variável de ambiente)"}
    return {
        # Escalonamento da passagem (AC-02.5, DMN-02.5): minutos comerciais.
        "ROTATE_AFTER": _tempo(escalation.ROTATE_AFTER, "min", "app/domain/escalation.py",
                               relogio="comercial"),
        "ALERT_AFTER": _tempo(escalation.ALERT_AFTER, "min", "app/domain/escalation.py",
                              relogio="comercial"),
        "GUEST_AFTER": _tempo(escalation.GUEST_AFTER, "min", "app/domain/escalation.py",
                              relogio="comercial"),
        "ESCALATION_EVERY": Parametro(scheduler.ESCALATION_EVERY_SECONDS, "s",
                                      "app/scheduler/app.py:ESCALATION_EVERY_SECONDS"),
        # Silêncio depois de assumir (AC-02.7) e janela do WhatsApp (AC-02.6, AC-02.8, D096).
        "MUTE_FOR": _tempo(handoffs.MUTE_FOR, "h", "app/workers/handoffs.py", relogio="corrido"),
        "WHATSAPP_WINDOW": _tempo(WHATSAPP_WINDOW, "h", "app/workers/visits.py",
                                  relogio="corrido"),
        "TAKEOVER_MIN": Parametro(min(ingest.TAKEOVER_CHOICES), "min",
                                  "app/workers/ingest.py:TAKEOVER_CHOICES",
                                  tipo="ajuste da imobiliária", relogio="corrido"),
        "TAKEOVER_MAX": _tempo(timedelta(minutes=max(ingest.TAKEOVER_CHOICES)), "h",
                               "app/workers/ingest.py:TAKEOVER_CHOICES",
                               tipo="ajuste da imobiliária", relogio="corrido"),
        # Recepção (AC-02.1): debounce e limite por contato.
        "DEBOUNCE_QUIET": Parametro(_padrao("debounce_quiet_seconds"), "s",
                                    "app/core/config.py:DEBOUNCE_QUIET_SECONDS", **env),
        "DEBOUNCE_MAX": Parametro(_padrao("debounce_max_seconds"), "s",
                                  "app/core/config.py:DEBOUNCE_MAX_SECONDS", **env),
        "RATE_LIMIT_PER_MINUTE": Parametro(_padrao("rate_limit_per_minute"), "mensagens",
                                           "app/core/config.py:RATE_LIMIT_PER_MINUTE", **env),
        "RATE_LIMIT_SILENCE": _tempo(timedelta(seconds=_padrao("rate_limit_silence_seconds")),
                                     "min", "app/core/config.py:RATE_LIMIT_SILENCE_SECONDS",
                                     relogio="corrido", **env),
        # Motor (AC-02.3, DMN-02.3) e busca (AC-02.3.1).
        "MAX_CLARIFICATION_ATTEMPTS": Parametro(decision.MAX_CLARIFICATION_ATTEMPTS, "tentativas",
                                                "app/domain/decision.py"),
        "MAX_WRITER_ATTEMPTS": Parametro(engine.MAX_WRITER_ATTEMPTS, "tentativas",
                                         "app/workers/engine.py"),
        "MAX_OFFERS": Parametro(search.MAX_OFFERS, "opções", "app/domain/search.py"),
        "FRESHNESS_LIMIT": _tempo(search.FRESHNESS_LIMIT, "h", "app/domain/search.py",
                                  relogio="corrido"),
        # Visita (AC-02.6).
        "VISIT_SLOTS": Parametro(agenda.OFFER_COUNT, "horários", "app/domain/agenda.py"),
        "MAX_REOFFERS": Parametro(agenda.Settings().max_reoffers, "vezes",
                                  "app/domain/agenda.py:Settings.max_reoffers",
                                  tipo="ajuste da imobiliária"),
        "HOLD_EXPIRY_EVERY": _tempo(timedelta(seconds=scheduler.HOLD_EXPIRY_EVERY_SECONDS), "min",
                                    "app/scheduler/app.py:HOLD_EXPIRY_EVERY_SECONDS"),
        # Proteção dos dados (AC-04, DMN-04.1).
        "RETENTION_DAYS": Parametro(_padrao("retention_days"), "dias",
                                    "app/core/config.py:RETENTION_DAYS", relogio="corrido", **env),
        "RETENTION_BATCH": Parametro(retention.BATCH, "contatos", "app/workers/retention.py"),
    }  # fmt: skip


@dataclass(frozen=True)
class Lugar:
    """Onde um valor do código aparece nos desenhos.

    `codigo` é o código do catálogo (AC-02.3, DMN-02.2…). Em tabela DMN, `ref` é um texto que
    aparece numa célula (entre aspas no FEEL); em BPMN, é o id do nó.
    """

    codigo: str
    ref: str


def regra(tabela: str, texto: str) -> Lugar:
    return Lugar(tabela, texto)


def no(processo: str, id_no: str) -> Lugar:
    return Lugar(processo, id_no)


CONTRATO: Final[dict[type[StrEnum], dict[str, tuple[Lugar, ...]]]] = {
    # Portões do lote (AC-02.2 e DMN-02.2), app/workers/processor.py.
    SkipReason: {
        "nothing_pending": (no("AC-02.2", "reserva"),),
        "duplicate": (no("AC-02.2", "reserva"),),
        "member_command": (no("AC-02.2", "comando"),),
        "opt_out_now": (no("AC-02.2", "parar"),),
        "reset": (no("AC-02.2", "reset"),),
        "tenant_paused": (regra("DMN-02.2", "imobiliária pausada"),),
        "tenant_inactive": (regra("DMN-02.2", "imobiliária em implantação ou suspensa"),),
        "opted_out": (regra("DMN-02.2", "contato pediu PARAR"),),
        "muted": (regra("DMN-02.2", "alguém da equipe está na conversa"),),
        "channel_disabled": (regra("DMN-02.2", "canal desligado no painel"),),
        "silenced": (regra("DMN-02.2", "excesso de mensagens"),),
        "superseded": (no("AC-02.4", "descarta"),),
    },
    # Próxima ação do motor (AC-02.3 e DMN-02.3), app/domain/decision.py.
    decision.Action: {
        "start_command": (no("AC-02.3", "responde_atalho"),),
        "ask": (regra("DMN-02.3", "perguntar o que falta"),
                regra("DMN-02.3", "perguntar as datas de novo")),
        "search": (regra("DMN-02.3", "buscar"), no("AC-02.3", "busca"),
                   no("AC-02.3", "busca_anuncios")),
        "answer_attribute": (regra("DMN-02.3", "responder o atributo"),),
        "ask_reference": (regra("DMN-02.3", "perguntar qual é o imóvel"),),
        "acknowledge": (no("AC-02.3", "texto"),),
        "handoff": (regra("DMN-02.3", "passagem"), no("AC-02.3", "passagem")),
        "unsupported_modality": (regra("DMN-02.3", "resposta fixa: modalidades atendidas"),),
        "answer_rule": (regra("DMN-02.3", "responder pela regra aprovada (caução)"),),
        "out_of_scope": (regra("DMN-02.3", "resposta fixa: fora do escopo"),),
        "answer_info": (regra("DMN-02.3", "resposta curta: horário, endereço ou região"),),
        "unknown_reference": (regra("DMN-02.3", "dizer que não achou esse imóvel"),),
        "out_of_region": (no("AC-02.3", "fixa"),),
    },
    # Motivo da passagem (DMN-02.3: coluna de motivo ou a própria intenção), decision.py.
    decision.HandoffReason: {
        "negotiate": (regra("DMN-02.3", "negociar"),),
        "complaint": (regra("DMN-02.3", "reclamação"),),
        "payment": (regra("DMN-02.3", "pagamento"),),
        "cancel": (regra("DMN-02.3", "cancelar"),),
        "human": (regra("DMN-02.3", "falar com pessoa"),),
        "choose": (regra("DMN-02.3", "escolher"),),
        "visit": (regra("DMN-02.3", "visitar"),),
        "proposal": (regra("DMN-02.3", "proposta"),),
        "guarantee": (regra("DMN-02.3", "garantia de locação"),),
        "commercial_inquiry": (regra("DMN-02.3", "anunciar, administrar ou investir"),),
        "other_language": (regra("DMN-02.3", "outro idioma"),),
        "clarification_attempts": (regra("DMN-02.3", "tentativas sem entender"),),
        "llm_unavailable": (no("AC-02.3", "contingencia"),),
        # "out_of_scope": só em passagens antigas; desde a D055 fora do escopo não passa ao
        # corretor (ver HISTORICOS).
    },
    # Escalonamento da passagem (AC-02.5 e DMN-02.5), app/domain/escalation.py.
    escalation.EscalationStep: {
        "notify_first": (regra("DMN-02.5", "avisar o corretor da vez no rodízio"),),
        "rotate": (regra("DMN-02.5", "passar ao próximo corretor do rodízio"),),
        "alert": (regra("DMN-02.5", "alertar o gestor (WhatsApp) e o operador (e-mail)"),),
        "tell_guest": (regra("DMN-02.5", "avisar o hóspede da demora, com previsão e telefone"),),
    },
}  # fmt: skip
"""Cada valor do enum → onde o desenho mostra esse caminho."""

HISTORICOS: Final[dict[type[StrEnum], dict[str, str]]] = {
    decision.HandoffReason: {
        "out_of_scope": "D055: fora do escopo virou resposta fixa; o valor fica para ler passagens "
        "antigas e o código não o gera mais",
    },
}
"""Valores que o código só lê (dados antigos): não aparecem nos desenhos, e o teste confere que
nenhum ponto do código os produz."""

SAIDAS: Final[dict[str, tuple[str, frozenset[str]]]] = {
    "DMN-02.2": ("motivo", frozenset({"todos os portões abertos"})),
    "DMN-02.3": ("acao", frozenset()),
    "DMN-02.5": ("acao", frozenset()),
}
"""Saídas das tabelas que o teste confere no sentido inverso: toda célula da coluna tem que ser um
lugar do `CONTRATO` (regra sem valor no código quebra), salvo os textos listados (a regra que deixa
responder não é motivo de silêncio)."""


def documento() -> dict[str, object]:
    itens = {}
    for nome, p in sorted(parametros().items()):
        item = {k: v for k, v in asdict(p).items() if v is not None}
        if p.segundos is not None:
            item["segundos"] = p.segundos
        itens[nome] = item
    return {"versao": 1, "parametros": itens}


def texto() -> str:
    return json.dumps(documento(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def assinatura(conteudo: str) -> str:
    """SHA-256 do arquivo, gravado pelo gerador nos desenhos (`docs/processos/contrato.json`)."""
    return hashlib.sha256(conteudo.encode("utf-8")).hexdigest()


def main(argv: list[str]) -> int:
    atual = texto()
    if "--conferir" in argv:
        gravado = ARQUIVO.read_text(encoding="utf-8") if ARQUIVO.exists() else ""
        if gravado != atual:
            sys.stdout.write("docs/processos/parametros.json não bate com o código: rode "
                             "`python -m app.processos` e regenere os desenhos.\n")  # fmt: skip
            return 1
        sys.stdout.write("parametros.json em dia com o código.\n")
        return 0
    ARQUIVO.write_text(atual, encoding="utf-8")
    relativo = ARQUIVO.relative_to(ARQUIVO.parents[2])
    sys.stdout.write(f"gravado {relativo} ({len(parametros())} parâmetros)\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
