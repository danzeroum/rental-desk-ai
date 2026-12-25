"""Micro-simulação da vitrine (`exemplo.html`, D140): respostas capturadas do motor real.

Uso: `.venv/bin/python -m scripts.gerar_simulacao_vitrine [--conferir]`
(ou `make marketing-simulacao`).

Roda o `ConversationEngine` de verdade, com o FakeLLM (sem chamada paga, sem rede) e o catálogo
fictício da "Imobiliária Maré Alta" (`scripts/marketing_demo_seed.py`, o mesmo da mídia), em três
cenários:

1. **Pergunta do catálogo:** busca e pedido de detalhes da Casa Maré Alta (MA-101) → cotação pelo
   template, com o aviso "sujeito à confirmação do corretor";
2. **Pedido de desconto:** o motor passa ao corretor (motivo `negotiate`) e monta a ficha;
3. **Pedido de endereço exato:** regra fixa `ADDRESS_POLICY` (D101).

O registro em monospace de cada cenário é o `build_record` do livro de decisões (D123), o mesmo
que o pipeline grava. O resultado vai para `marketing/site/simulacao.json` (registro) e para o
bloco entre `<!-- SIMULACAO:INICIO -->` e `<!-- SIMULACAO:FIM -->` de `marketing/site/exemplo.html`
(HTML estático: sem JavaScript, os três cenários aparecem um abaixo do outro). Não edite esse
bloco à mão.

Diferença do catálogo da mídia: sem link de fotos (o seed usa `example.com`, que o portão de
`publicar_landing.sh` barra como marcador). Nenhum dado pessoal: o cliente é anônimo.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import html
import json
import re
import sys
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Final

ROOT: Final = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.adapters.fake_llm import FakeLLM  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.domain.catalog import PRIVATE_FIELDS  # noqa: E402
from app.domain.decision_ledger import build_record  # noqa: E402
from app.domain.prompts import HistoryItem  # noqa: E402
from app.domain.render import br_date, brl  # noqa: E402
from app.domain.state import ConversationState  # noqa: E402
from app.importer.sample import build_catalog  # noqa: E402
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult  # noqa: E402
from app.workers.pipeline import PROMPT_VERSION, search_rows  # noqa: E402
from scripts.marketing_demo_seed import (  # noqa: E402
    HOUSES,
    PHOTOS_BASE,
    PROFILE,
    RULES,
    SEASON_YEAR,
)

SITE: Final = ROOT / "marketing" / "site"
JSON_OUT: Final = SITE / "simulacao.json"
INDEX: Final = SITE / "exemplo.html"  # a ficha de exemplo (D140); antes, index.html
BEGIN: Final = "<!-- SIMULACAO:INICIO (scripts/gerar_simulacao_vitrine.py; não edite à mão) -->"
END: Final = "<!-- SIMULACAO:FIM -->"
TODAY: Final = date(2026, 12, 10)
TENANT: Final = "Imobiliária Maré Alta"
FOCUS: Final = "MA-101"
SEARCH: Final = "Casa para 6 pessoas de 09/01 a 12/01, perto da praia"
DETAILS: Final = "Me fala mais da Casa Maré Alta, quanto fica?"
SCENARIOS: Final = (
    ("catalogo", "Pergunta do catálogo", (SEARCH, DETAILS)),
    ("desconto", "Pedido de desconto", (SEARCH, DETAILS, "Faz um desconto se eu fechar hoje?")),
    ("endereco", "Pedido de endereço exato",
     (SEARCH, DETAILS,
      "Qual o endereço exato da Casa Maré Alta? Rua, número e CEP, pra eu ver no mapa.")),
)  # fmt: skip
PRIVATE_LABELS: Final = {"address": "endereço", "postal_code": "CEP"}
FICHA_LABELS: Final = {"negotiate": "negociação (pedido de desconto)"}
REGION: Final = PROFILE["service_region"].split("(")[0].strip()
AMENITIES: Final = (
    ("has_pool", "Piscina"), ("accepts_pets", "Aceita pet"), ("ac_in_bedrooms", "Ar nos quartos"),
    ("has_wifi", "Wi-Fi"), ("has_barbecue", "Churrasqueira"),
)  # fmt: skip
# Qual campo da ficha sustentou cada resposta e a frase curta que explica a trava.
SUSTENTO: Final = {
    "catalogo": ("valor", "Valor da diária, período, mínimo de noites e taxa de limpeza"),
    "desconto": ("valor", "Diária da ficha aprovada: desconto não sai do atendimento automático"),
    "endereco": ("local", "Bairro e região: endereço e CEP ficam só com a equipe"),
}


def catalog() -> Catalog:
    data = build_catalog(
        HOUSES, SEASON_YEAR, photos_base=PHOTOS_BASE, rules=RULES,
        notes="Catálogo fictício de demonstração.", blocks=[],
    )  # fmt: skip
    properties = [dataclasses.replace(p, photos_url=None) for p in data.properties]
    return Catalog(
        snapshot_hash=data.content_hash(), properties=properties, rates=data.rates,
        blocks=data.blocks, rules=dict(RULES),
    )  # fmt: skip


async def converse(cat: Catalog, messages: tuple[str, ...]) -> TurnResult:
    engine = ConversationEngine(FakeLLM())
    state, history = ConversationState(), list[HistoryItem]()
    result: TurnResult | None = None
    for text in messages:
        ctx = TurnContext(
            today=TODAY, tenant_name=TENANT, assistant_name="Lia", tone="formal",
            privacy_url="https://SEU-SUBDOMINIO.example.com/privacidade", first_response=False,
            state=state, history=list(history), new_text=text, catalog=cat, data_fresh=True,
            handoff_open=False,
        )  # fmt: skip
        result = await engine.run(ctx)
        state = result.state
        history += [HistoryItem(True, text), HistoryItem(False, result.text)]
    if result is None:
        raise RuntimeError("cenário sem mensagens")
    return result


def ledger(cat: Catalog, result: TurnResult) -> dict[str, Any]:
    """A linha do livro de decisões (D123) que o pipeline gravaria para este turno."""
    codes = [row["code"] for row in search_rows(result) or []]
    if result.state.active_listing_code:
        codes.append(result.state.active_listing_code)
    action = str(result.decision.action) if result.decision else None
    record = build_record(
        correlation_id=str(uuid.UUID(int=0)), is_test_drive=True, catalog_hash=cat.snapshot_hash,
        intent=(result.extraction or {}).get("intent"),
        rule_applied="quote" if result.focused_quote else action, validator=result.validator,
        handoff_reason=result.handoff.reason if result.handoff else None,
        llm_calls=result.llm_calls, prompt_version=PROMPT_VERSION, property_codes=codes,
        llm_unavailable=result.llm_unavailable,
    )  # fmt: skip
    return {
        "intencao": record.intent,
        "regra": record.rule_applied,
        "validador": str(record.validator_outcome),
        "passagem": record.handoff_reason,
        "imoveis": list(record.property_codes),
        "catalogo": (record.catalog_hash or "")[:12],
    }


def ficha_imovel(cat: Catalog) -> dict[str, Any]:
    """A ficha do MA-101 como está no catálogo aprovado (seed), sem endereço nem CEP."""
    prop = cat.property(FOCUS)
    if prop is None:
        raise RuntimeError(f"{FOCUS} fora do catálogo de demonstração")
    nights = [date(2027, 1, 9), date(2027, 1, 10), date(2027, 1, 11)]
    rates = [r for r in cat.rates if r.property_code == FOCUS and any(r.covers(n) for n in nights)]
    if len(rates) != 1:
        raise RuntimeError(f"esperada 1 tarifa do {FOCUS} para 09 a 12/01, achei {len(rates)}")
    rate = rates[0]
    amenities = [label for attr, label in AMENITIES if getattr(prop, attr) is True]
    if prop.beach_distance_m is not None:
        amenities.append(f"{prop.beach_distance_m} m da praia")
    return {
        "codigo": prop.code, "titulo": prop.title, "bairro": prop.neighborhood, "regiao": REGION,
        "diaria": brl(rate.daily_cents), "de": br_date(rate.start_date),
        "ate": br_date(rate.end_date), "minimo_noites": rate.min_nights,
        "taxa_limpeza": brl(rate.cleaning_fee_cents) if rate.cleaning_fee_cents else None,
        "quartos": prop.bedrooms, "suites": prop.suites, "banheiros": prop.bathrooms,
        "vagas": prop.parking_spots, "capacidade": prop.max_guests, "comodidades": amenities,
        "catalogo": cat.snapshot_hash[:12],
    }  # fmt: skip


def ficha(result: TurnResult) -> dict[str, Any]:
    if result.handoff is None:
        raise RuntimeError("o pedido de desconto deveria passar para o corretor")
    summary = result.handoff.summary
    pedido = summary.get("pedido") or {}
    check_in, check_out = pedido.get("check_in"), pedido.get("check_out")
    return {
        "motivo": FICHA_LABELS.get(result.handoff.reason, result.handoff.reason),
        "periodo": (
            f"{br_date(date.fromisoformat(check_in))} a {br_date(date.fromisoformat(check_out))}"
            if check_in and check_out else None
        ),
        "pessoas": pedido.get("guests"), "modalidade": pedido.get("modality"),
        "casas_oferecidas": summary.get("casas_oferecidas") or [],
        "imovel_em_foco": summary.get("active_listing_code"),
    }  # fmt: skip


async def capture() -> dict[str, Any]:
    cat = catalog()
    scenarios = []
    for key, title, messages in SCENARIOS:
        result = await converse(cat, messages)
        item: dict[str, Any] = {
            "id": key, "titulo": title, "antes": list(messages[:-1]), "cliente": messages[-1],
            "resposta": result.text, "registro": ledger(cat, result),
        }  # fmt: skip
        campo, motivo = SUSTENTO[key]
        item["sustento"] = {"campo": campo, "motivo": motivo}
        if key == "desconto":
            item["ficha"] = ficha(result)
        elif key == "endereco":
            item["campos_privados"] = [PRIVATE_LABELS.get(f, f) for f in PRIVATE_FIELDS]
        scenarios.append(item)
    return {
        "gerado_por": "scripts/gerar_simulacao_vitrine.py", "motor": "ConversationEngine + FakeLLM",
        "hoje": TODAY.isoformat(), "imobiliaria": TENANT, "ficha_imovel": ficha_imovel(cat),
        "cenarios": scenarios,
    }  # fmt: skip


# --- HTML -----------------------------------------------------------------------------------


def _e(text: object) -> str:
    return html.escape(str(text), quote=True)


def _whatsapp(text: str) -> str:
    """Texto do WhatsApp em HTML: escapa, `*negrito*` vira <strong>, quebra de linha vira <br>."""
    escaped = _e(text)
    escaped = re.sub(r"\*([^*\n]+)\*", r"<strong>\1</strong>", escaped)
    return escaped.replace("\n", "<br>\n")


# O registro na página usa as palavras do balcão; os códigos crus do livro de decisões ficam em
# simulacao.json. Código sem rótulo aqui derruba a geração, para nada sair traduzido no chute.
REGISTRO_LABELS: Final[dict[str, dict[str | None, str]]] = {
    "intencao": {"ask_attribute": "pergunta sobre o imóvel", "negotiate": "negociação",
                 "info": "pedido de informação"},
    "regra": {"quote": "valor calculado da ficha", "handoff": "passagem ao corretor",
              "answer_info": "resposta fixa da imobiliária"},
    "validador": {"skipped": "sem texto livre da IA"},
    "passagem": {None: "não", "negotiate": "negociação"},
}  # fmt: skip


def _label(key: str, value: Any) -> str:
    try:
        return REGISTRO_LABELS[key][value]
    except KeyError:
        raise RuntimeError(f"registro sem rótulo de balcão: {key}={value!r}") from None


def _registro(reg: dict[str, Any]) -> str:
    parts = [
        f"intenção: {_label('intencao', reg['intencao'])}",
        f"regra: {_label('regra', reg['regra'])}",
        f"validador: {_label('validador', reg['validador'])}",
        f"passagem: {_label('passagem', reg['passagem'])}",
        f"imóveis: {', '.join(reg['imoveis']) or '—'}",
        f"catálogo: {reg['catalogo']}",
    ]
    return " · ".join(_e(p) for p in parts)


def _campo(name: str, destaque: str, body: str, tag: str = "p") -> str:
    hit = name == destaque
    cls = "sim-campo sim-destaque" if hit else "sim-campo"
    mark = '<span class="sim-marca">Sustentou a resposta</span>' if hit else ""
    return f'<{tag} class="{cls}" data-campo="{name}">{body}{mark}</{tag}>'


def _ficha_imovel(f: dict[str, Any], destaque: str) -> str:
    cond = [f"De {f['de']} a {f['ate']}", f"mínimo de {f['minimo_noites']} noites"]
    if f["taxa_limpeza"]:
        cond.append(f"taxa de limpeza {f['taxa_limpeza']}")
    tipologia = (
        f"{f['quartos']} dorm. ({f['suites']} suítes) · {f['banheiros']} banheiros · "
        f"{f['vagas']} vagas · até {f['capacidade']} pessoas"
    )
    valor = (
        f'<span class="sim-valor">{_e(f["diaria"])} <small>/ diária</small></span>'
        f'<span class="sim-condicao">{_e(" · ".join(cond))}</span>'
    )
    selos = "".join(f"<li>{_e(c)}</li>" for c in f["comodidades"])
    return (
        '<div class="sim-imovel" role="group" '
        f'aria-label="Ficha do imóvel REF. {_e(f["codigo"])}">\n'
        f'<p class="sim-imovel-legenda">Ficha de exemplo · {_e(TENANT)}</p>\n'
        f'<p class="sim-imovel-ref"><span class="sim-ref">REF. {_e(f["codigo"])}</span> '
        '<span class="sim-selo">Aprovado no catálogo</span></p>\n'
        f'<p class="sim-imovel-titulo">{_e(f["titulo"])}</p>\n'
        f"{_campo('valor', destaque, valor, 'div')}\n"
        f"{_campo('tipologia', destaque, _e(tipologia))}\n"
        f"{_campo('local', destaque, _e(f['bairro'] + ' · ' + f['regiao']))}\n"
        f'<ul class="sim-comodidades" aria-label="Comodidades cadastradas">{selos}</ul>\n'
        '<p class="sim-imovel-rodape">Valores e disponibilidade sujeitos à ficha aprovada e à '
        "confirmação do corretor.</p>\n"
        "</div>"
    )


def _extra(item: dict[str, Any]) -> str:
    if "ficha" in item:
        f = item["ficha"]
        return (
            '<p class="sim-rotulo">Passagem pronta para o corretor de plantão</p>\n'
            '<dl class="sim-passagem">'
            f"<dt>Motivo</dt><dd>{_e(f['motivo'])}</dd>"
            f"<dt>Período</dt><dd>{_e(f['periodo'])}</dd>"
            f"<dt>Pessoas</dt><dd>{_e(f['pessoas'])}</dd>"
            f"<dt>Modalidade</dt><dd>{_e(f['modalidade'])}</dd>"
            f"<dt>Casas oferecidas</dt><dd>{_e(', '.join(f['casas_oferecidas']))}</dd>"
            "</dl>\n"
        )
    return ""


def render_block(data: dict[str, Any]) -> str:
    tabs, panels = [], []
    for n, item in enumerate(data["cenarios"], start=1):
        selected = "true" if n == 1 else "false"
        tabs.append(
            f'<button type="button" role="tab" id="sim-aba-{n}" aria-controls="sim-painel-{n}" '
            f'aria-selected="{selected}" tabindex="{0 if n == 1 else -1}">'
            f'<span class="sim-num">{n:02d}</span> {_e(item["titulo"])}</button>'
        )
        before = " → ".join(f"“{_e(t)}”" for t in item["antes"])
        sustento = item["sustento"]
        panels.append(
            f'<div class="sim-painel" role="tabpanel" id="sim-painel-{n}" '
            f'aria-labelledby="sim-aba-{n}" data-cenario="{_e(item["id"])}" tabindex="0">\n'
            f'<h3 class="sim-titulo-sem-js">{n:02d} · {_e(item["titulo"])}</h3>\n'
            f"{_ficha_imovel(data['ficha_imovel'], sustento['campo'])}\n"
            '<div class="sim-conversa">\n'
            f'<p class="sim-canal">Atendimento automático · {_e(TENANT)}</p>\n'
            f'<p class="sim-antes">Antes: {before}</p>\n'
            '<p class="sim-rotulo">Cliente</p>\n'
            f'<p class="sim-fala sim-cliente">{_e(item["cliente"])}</p>\n'
            '<p class="sim-rotulo">Resposta enviada</p>\n'
            f'<p class="sim-fala sim-resposta">{_whatsapp(item["resposta"])}</p>\n'
            f'<p class="sim-sustento"><span>Campo da ficha</span> {_e(sustento["motivo"])}</p>\n'
            f"{_extra(item)}"
            "</div>\n"
            f'<p class="sim-registro"><span>Registro</span> <code>{_registro(item["registro"])}'
            "</code></p>\n"
            "</div>"
        )
    return (
        f"{BEGIN}\n"
        '<div class="sim-abas" role="tablist" aria-label="Cenários da simulação">\n'
        + "\n".join(tabs)
        + "\n</div>\n"
        + "\n".join(panels)
        + f"\n{END}"
    )


def splice(page: str, block: str) -> str:
    start, end = page.index(BEGIN), page.index(END) + len(END)
    return page[:start] + block + page[end:]


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        allow_abbrev=False,
    )
    parser.add_argument("--conferir", action="store_true",
                        help="não grava; sai com 1 se HTML ou JSON divergirem")  # fmt: skip
    args = parser.parse_args()
    configure_logging("WARNING")
    data = asyncio.run(capture())
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    page = INDEX.read_text(encoding="utf-8")
    new_page = splice(page, render_block(data))
    if args.conferir:
        stale = [p.name for p, new, old in ((JSON_OUT, text, JSON_OUT.read_text(encoding="utf-8")),
                                             (INDEX, new_page, page)) if new != old]  # fmt: skip
        if stale:
            names = ", ".join(stale)
            print(f"desatualizado: {names} (rode make marketing-simulacao)", file=sys.stderr)
            return 1
        print("simulação em dia com o motor")
        return 0
    JSON_OUT.write_text(text, encoding="utf-8")
    INDEX.write_text(new_page, encoding="utf-8")
    print(f"gravados {JSON_OUT.relative_to(ROOT)} e o bloco de {INDEX.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
