"""Camada neutra de serviços (D138): consumida pelos workers e pela web, sem depender de nenhuma
das duas. Só importa `app.core` e `app.domain` (trava em tests/unit/test_module_boundaries.py)."""
