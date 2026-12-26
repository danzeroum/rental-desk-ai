#!/usr/bin/env python3
"""Endpoint externo do dead-man (Alerta 3) --- responde apenas ao POST esperado.

Uso (maquina de monitoramento):

    python3 scripts/deadman_receiver.py --port 9876 --token SEGREDO

Contrato: POST em /ping com cabecalho X-Ping-Token igual ao token configurado =>
200 com {"ok": true}. Qualquer outra coisa (metodo, caminho ou token) nao produz resposta
de teste (404/405/403). Nada de corpo de pedido, nada de dado pessoal.
"""

from __future__ import annotations

import argparse
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class PingHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    token: str = ""

    def log_message(self, formato: str, *args: str) -> None:
        logging.info(formato % args)

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"alive": true}')

    def do_POST(self) -> None:
        if self.path != "/ping":
            self.send_response(404)
            self.end_headers()
            return
        if (self.headers.get("X-Ping-Token") or "") != PingHandler.token:
            self.send_response(403)
            self.end_headers()
            return
        tamanho = int(self.headers.get("Content-Length") or "0")
        try:
            dados = json.loads(self.rfile.read(min(tamanho, 4096)) or b"{}")
        except json.JSONDecodeError:
            dados = {}
        logging.info("ping recebido tipo=%s quando=%s", dados.get("tipo"), dados.get("quando"))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')


def main() -> None:
    ap = argparse.ArgumentParser(description="Recebedor do dead-man (Alerta 3).")
    ap.add_argument("--port", type=int, default=9876)
    ap.add_argument("--token", default="", help="Token compartilhado (X-Ping-Token).")
    args = ap.parse_args()
    PingHandler.token = args.token
    server = ThreadingHTTPServer(("0.0.0.0", args.port), PingHandler)  # noqa: S104 -- servico de borda
    server.serve_forever()


if __name__ == "__main__":
    main()
