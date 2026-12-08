"""Menu numérico determinístico (D064, fase 2).

O cliente navega por dígitos, sem LLM: "9" escolhe a opção 9. As opções vêm da configuração
da imobiliária (`tenant.menu_config`) com *fallback* para o padrão abaixo — nada fica
hardcoded no motor. Cada opção mantém uma ação estável (dígito -> comportamento), então o
menu pode crescer/reordenar sem quebrar conversas em andamento.

Regras:
- Dígitos com menu ativo (qualquer fase da conversa): escolhem a opção, sem apagar o pedido,
  a casa em foco nem o histórico;
- dígito fora do menu: reexibe as opções em formato compacto (nunca interpreta como imóvel
  ou busca nova);
- saída sempre em blocos fixos, sem chamar o modelo pequeno.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final


@dataclass(frozen=True)
class MenuOption:
    number: int
    label: str
    action: str
    detail: str | None = None

    def line(self) -> str:
        return f"{self.number}. {self.label}"


MENU_ITEMS: Final = (
    MenuOption(1, "Buscar imóveis", "search", "Diga o tipo, o bairro e a faixa que procura."),
    MenuOption(2, "Minhas opções recentes", "options", "Relembro o que busquei até agora."),
    MenuOption(3, "Ver detalhes de um imóvel", "details", "Me diga qual imóvel quer conhecer."),
    MenuOption(4, "Corretor / atendimento humano", "human", "Passo seu pedido para uma pessoa."),
    MenuOption(9, "Informações da imobiliária", "info", "Endereço, horário, telefone e região."),
)  # fmt: skip
"""Cardápio padrão (fallback quando a imobiliária não configura o próprio menu)."""


def options_for(config: Mapping[str, Any] | None) -> tuple[MenuOption, ...]:
    """Opções vigentes: as configuradas pela imobiliária (reconstruídas do JSON) ou o padrão."""
    if not config:
        return MENU_ITEMS
    wanted = [str(n) for n in config.get("numbers", []) if str(n)]
    if not wanted:
        return MENU_ITEMS
    by_number = {option.number: option for option in MENU_ITEMS}
    items: list[MenuOption] = []
    for number in wanted:
        base = by_number.get(int(number))
        if base is None:
            continue
        label = str(config.get("labels", {}).get(number) or base.label)
        items.append(MenuOption(base.number, label, base.action, base.detail))
    return tuple(items) if items else MENU_ITEMS


def menu_text(options: Sequence[MenuOption], *, greet: bool = True) -> str:
    """Apresentação completa (cabeçalho + opções numeradas + detalhes possíveis). No meio da
    conversa (`greet=False`) não repete o "Olá!" (D079)."""
    header = "Como posso te ajudar? Digite o número da opção desejada:"
    if greet:
        header = f"Olá! {header}"
    lines = [header, "", *(opt.line() for opt in options)]
    details = [f"{opt.number}) {opt.detail}" for opt in options if opt.detail]
    if details:
        lines += ["", *details]
    return "\n".join(lines)


def compact_text(options: Sequence[MenuOption]) -> str:
    """Lista compacta usada quando o dígito veio fora do contexto de menu."""
    return "As opções são: " + "; ".join(opt.line() for opt in options) + "."


def choice_by_digit(text: str | None, options: Sequence[MenuOption]) -> MenuOption | None:
    """Texto de entrada é exatamente um dígito válido do cardápio? Retorna a opção."""
    if text is None:
        return None
    stripped = text.strip()
    if not stripped.isdigit():
        return None
    number = int(stripped)
    return next((opt for opt in options if opt.number == number), None)


def is_menu_command(text: str | None) -> bool:
    """A palavra "menu" sozinha (tolerando pontuação) pede o cardápio."""
    if text is None:
        return False
    return text.strip().lower().rstrip(".!?:") == "menu"
