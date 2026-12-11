"""Tipos das conferências do piloto (`app.piloto` e `app.piloto_app`)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Level(StrEnum):
    OK = "OK"
    WARN = "AVISO"
    FAIL = "FALHA"


@dataclass(frozen=True)
class Check:
    name: str
    level: Level
    detail: str = ""


def ok(name: str, detail: str = "") -> Check:
    return Check(name, Level.OK, detail)


def warn(name: str, detail: str) -> Check:
    return Check(name, Level.WARN, detail)


def fail(name: str, detail: str) -> Check:
    return Check(name, Level.FAIL, detail)
