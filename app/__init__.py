"""rental-desk-ai: central de reservas com IA no WhatsApp."""

import os

# Fonte única da versão exibida (/health, logs, cockpit): vem do ambiente de execução
# (APP_VERSION no .env do deploy, igual à tag da imagem). O fallback só vale para
# desenvolvimento local sem .env configurado.
FALLBACK_VERSION: str = "dev"
__version__: str = os.environ.get("APP_VERSION") or FALLBACK_VERSION
