# Dead-man dos ciclos (Alerta 3)

Recebedor exemplar dos pings enviados ao fim da retencao diaria e do resumo semanal
de cota (variaveis DEADMAN_PING_RETENTION_URL, DEADMAN_PING_WEEKLY_PILOTS_URL,
DEADMAN_PING_TOKEN).

IMPORTANTE - trava contra falso verde: o recebedor NAO deve rodar na mesma VPS
(srv1351082) cujos ciclos mede. Rode-o em outra maquina, ou aponte os mesmos
endpoints para um servico externo (UptimeRobot, Healthchecks.io).
