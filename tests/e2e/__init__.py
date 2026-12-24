"""Suíte E2E: navegador real (Playwright) x back-end real (FastAPI + PostgreSQL RLS + Redis).

Todos os cenários rodam 100% local: Postgres/Redis de teste já provisionados pelo ambiente de
teste, Chromium headless e URLs apontando apenas para 127.0.0.1. Nenhum dado real, nenhuma
integração externa real.
"""
