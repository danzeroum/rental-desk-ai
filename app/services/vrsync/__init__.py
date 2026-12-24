"""Conector Universal VRSync sobre btv-sync (Fase N+2).

Pacote com as peças de domínio/serviço do sincronismo incremental de catálogo:

- `catalogo.py` — estado por item, hash canônico S5 e saneamento D101 (camada pura);
- `adapter.py`  — extração streaming do XML (`lxml`), namespace-blindado;
- `engine.py`   — orquestração: fetch → parse → disjuntor S4 → persistência append-only.

O HTTP fica em `app/adapters/feed_http.py`, que estende o fetcher anti-SSRF já existente.
"""
