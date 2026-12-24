"""Despacho dos comandos da CLI — regressão do bug de produção v1.0.1.

Na v1.0.1 o subcomando `definir-ficha-web` estava registrado no argparse, mas não tinha ramo
em `_run(args)`: caía no fallback silencioso que chama `reset_totp(service, args.email)` e
morria com `AttributeError: 'Namespace' object has no attribute 'email'`. Estes testes travam
dois contratos para sempre:

1. todo subcomando registrado no parser tem handler explícito em `_run`/`_admin`/`_ops` (ou
   caso especial em `main`);
2. nenhuma função de despacho tem queda silenciosa — a última instrução lança
   `ValueError("Comando desconhecido: ...")` (fail-closed).
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import inspect
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app import cli

EXPECTED_COMMANDS = {
    "create-operator",
    "create-tenant",
    "seed-demo",
    "replay-erasures",
    "set-modalities",
    "convert-demo-listings",
    "set-institutional-profile",
    "reset-totp",
    "verify-audit-chain",
    "sync-catalog",
    "feed-push",
    "set-commercial-mode",
    "ativar-plano",
    "definir-teto-custo",
    "definir-ficha-web",
    "provision-demo",
}


def _registered_commands() -> set[str]:
    parser = cli._parser()
    for action in parser._actions:
        if getattr(action, "dest", None) == "command":
            return set(action.choices or ())
    raise AssertionError("subparsers não encontrado no parser da CLI")


def _is_args_command(expr: ast.AST) -> bool:
    return (
        isinstance(expr, ast.Attribute)
        and expr.attr == "command"
        and isinstance(expr.value, ast.Name)
        and expr.value.id == "args"
    )


def _strings_de_comparacao(node: ast.AST) -> list[str]:
    """`args.command == "x"` ou `args.command in {"a", "b"}` → nomes coletados."""
    if not isinstance(node, ast.Compare) or len(node.ops) != 1:
        return []
    op = node.ops[0]
    if isinstance(op, ast.Eq):
        left, right = node.left, node.comparators[0]
        if _is_args_command(left) and isinstance(right, ast.Constant):
            return [right.value] if isinstance(right.value, str) else []
        if _is_args_command(right) and isinstance(left, ast.Constant):
            return [left.value] if isinstance(left.value, str) else []
    elif isinstance(op, ast.In) and _is_args_command(node.left):
        bag = node.comparators[0]
        if isinstance(bag, (ast.Set, ast.Tuple, ast.List)):
            elts = [e.value for e in bag.elts if isinstance(e, ast.Constant)]
            return [v for v in elts if isinstance(v, str)]
    return []


def _handled_commands() -> set[str]:
    """Coleta toda referência literal a `args.command` nas funções de despacho."""
    handled: set[str] = set()
    for func in (cli._run, cli._admin, cli._ops, cli.main):
        tree = ast.parse(inspect.getsource(func))
        for node in ast.walk(tree):
            handled.update(_strings_de_comparacao(node))
    return handled


def test_parser_registra_exatamente_os_comandos_conhecidos() -> None:
    assert _registered_commands() == EXPECTED_COMMANDS


def test_todo_subcomando_registrado_tem_handler_explicito() -> None:
    missing = _registered_commands() - _handled_commands()
    assert not missing, f"sem handler explícito em _run/_admin/_ops/main: {sorted(missing)}"


@asynccontextmanager
async def _service_ctx() -> AsyncIterator[object]:
    yield object()


def test_comando_desconhecido_falha_fechado_sem_tocar_reset_totp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def proibido(*args: object) -> None:
        raise AssertionError("queda silenciosa: caiu num handler que não deveria existir")

    monkeypatch.setattr(cli, "auth_service", _service_ctx)
    monkeypatch.setattr(cli, "reset_totp", proibido)
    monkeypatch.setattr(cli, "_admin", proibido)
    args = argparse.Namespace(command="comando-novo-sem-handler", email="a@b.c")
    with pytest.raises(ValueError, match="Comando desconhecido: comando-novo-sem-handler"):
        asyncio.run(cli._run(args))


def test_run_rota_reset_totp_para_a_funcao_propria(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[str] = []

    async def fake_reset(service: object, email: str) -> None:
        chamadas.append(email)

    monkeypatch.setattr(cli, "auth_service", _service_ctx)
    monkeypatch.setattr(cli, "reset_totp", fake_reset)
    args = cli._parser().parse_args(["reset-totp", "--email", "ana@exemplo.com"])
    saida = asyncio.run(cli._run(args))
    assert chamadas == ["ana@exemplo.com"]
    assert "Autenticador apagado" in saida


@pytest.mark.parametrize(
    "comando",
    [
        "set-modalities",
        "create-operator",
        "convert-demo-listings",
        "set-institutional-profile",
        "set-commercial-mode",
        "ativar-plano",
        "definir-teto-custo",
        "definir-ficha-web",
    ],
)
def test_grupo_admin_recebe_os_comandos_do_painel(
    comando: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    roteados: list[str] = []

    async def fake_admin(service: object, args: argparse.Namespace) -> str:
        roteados.append(args.command)
        return "ok"

    monkeypatch.setattr(cli, "auth_service", _service_ctx)
    monkeypatch.setattr(cli, "_admin", fake_admin)
    params = {
        "set-modalities": ["--slug", "x", "--modalities", "temporada"],
        "create-operator": ["--email", "op@x.com"],
        "convert-demo-listings": ["--slug", "x"],
        "set-institutional-profile": ["--slug", "x"],
        "set-commercial-mode": ["--slug", "x", "--mode", "imobiliaria"],
        "ativar-plano": ["--slug", "x", "--plano", "basico"],
        "definir-teto-custo": ["--slug", "x", "--teto", "150.00"],
        "definir-ficha-web": ["--slug", "x", "--modo", "galeria_chat"],
    }[comando]
    args = cli._parser().parse_args([comando, *params])
    asyncio.run(cli._run(args))
    assert roteados == [comando]


# ---- Regressões da rodada E2E N+2 (S4): auditoria do override e sessão de operação ---


def test_sync_catalog_force_exige_motivo_e_ator() -> None:
    """O override humano so passa com motivo E ator; recusa antes de tocar qualquer banco."""
    service: Any = object()
    casos = (
        {"force": True},
        {"force": True, "actor": "op"},
        {"force": True, "reason": "r"},
    )
    for kwargs in casos:
        with pytest.raises(cli.CliError, match="exige"):
            asyncio.run(cli.sync_catalog_cli(service, "acme", "btv-sync", **kwargs))


def test_slug_sem_database_ops_url_recusa(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sem DATABASE_OPS_URL a busca por slug recusa cedo - nunca usa a sessao do app."""
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(database_ops_url=None))
    service: Any = object()
    with pytest.raises(cli.CliError, match="DATABASE_OPS_URL"):
        asyncio.run(cli._slug_para_tenant(service, "acme"))


def test_slug_resolve_pelo_fluxo_de_operacao(monkeypatch: pytest.MonkeyPatch) -> None:
    """Com DATABASE_OPS_URL configurado, o slug e resolvido em sessao propria de operacao."""
    tenant_id = uuid.uuid4()
    eng: Any = MagicMock()
    eng.dispose = AsyncMock(return_value=None)
    criados: list[Any] = []

    def _fake_engine(*args: Any, **kwargs: Any) -> Any:
        criados.append((args, kwargs))
        return eng

    monkeypatch.setattr(cli, "create_async_engine", _fake_engine)
    monkeypatch.setattr(cli, "async_sessionmaker", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(cli, "async_url", str)
    monkeypatch.setattr(cli, "existing_tenant", AsyncMock(return_value=tenant_id))
    monkeypatch.setattr(
        cli, "get_settings", lambda: SimpleNamespace(database_ops_url="postgresql://ops/db")
    )
    service: Any = object()
    resultado = asyncio.run(cli._slug_para_tenant(service, " Acme "))
    assert resultado == tenant_id
    assert criados, "nenhum engine foi criado"


def test_slug_nao_encontrada_recusa(monkeypatch: pytest.MonkeyPatch) -> None:
    """Slug sem correspondencia vira erro claro - nunca inventa um tenant."""
    eng: Any = MagicMock()
    eng.dispose = AsyncMock(return_value=None)
    monkeypatch.setattr(cli, "create_async_engine", MagicMock(return_value=eng))
    monkeypatch.setattr(cli, "async_sessionmaker", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(cli, "async_url", str)
    monkeypatch.setattr(cli, "existing_tenant", AsyncMock(return_value=None))
    monkeypatch.setattr(
        cli, "get_settings", lambda: SimpleNamespace(database_ops_url="postgresql://ops/db")
    )
    service: Any = object()
    with pytest.raises(cli.CliError, match="não encontrada"):
        asyncio.run(cli._slug_para_tenant(service, "desconhecida"))


def test_parser_sync_catalog_expoe_ator_auditavel() -> None:
    """O parser registra o parametro auditavel do override (--actor)."""
    base = ["sync-catalog", "--slug", "x", "--connector", "c"]
    args = cli._parser().parse_args(base)
    assert args.actor is None
    args_forcado = cli._parser().parse_args([*base, "--force", "--reason", "r", "--actor", "ana"])
    assert args_forcado.actor == "ana"


def test_sync_catalog_completo_valida_ciclo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Com motivo E ator, o ciclo roda ate o motor e devolve a decisao em JSON."""
    tenant_id = uuid.uuid4()
    monkeypatch.setattr(cli, "_slug_para_tenant", AsyncMock(return_value=tenant_id))
    motor = AsyncMock(return_value={"decisao": {"action": "apply"}, "aplicados": 1})
    monkeypatch.setattr(cli, "sincronizar_catalogo", motor)
    service: Any = SimpleNamespace(db=MagicMock())
    out = asyncio.run(
        cli.sync_catalog_cli(service, "acme", "btv-sync", force=True, reason="queda", actor="op")
    )
    assert "apply" in out
    motor.assert_awaited_once()
