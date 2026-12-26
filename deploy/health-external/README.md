# Monitor de saude externo (Alerta 1)

Sonda o endpoint publico `GET /health` (espera HTTP 200 com `"status": "ok"`)
de fora da VPS, avisando somente em transicao UP/DOWN. Zero-PII, zero segredos no repo.

IMPORTANTE - trava contra falso verde: este monitor NAO pode rodar na mesma VPS
que ele mede (srv1351082). Uma queda da hospedagem derrubaria o monitor junto.
Rode-o em outra maquina, ou aponte os mesmos checks para um servico externo
(UptimeRobot, Healthchecks.io).

Arquivos:
- check_health_external.sh : sonda; guarda o estado em arquivo e avisa em transicao.
- health-external.service  : unidade systemd (oneshot).
- health-external.timer    : disparo a cada 5 minutos.

Configuracao (por ambiente/cofre, nunca no repositorio):
- HEALTH_URL ............. alvo do GET /health
- HEALTH_STATE_DIR ....... pasta de estado (padrao /var/lib/rentaldesk-healthcheck)
- HEALTH_WEBHOOK_URL ..... canal de aviso (opcional)
