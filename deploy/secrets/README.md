# deploy/secrets

Pasta montada **só leitura** em `/run/secrets/push` nos contêineres `app`, `worker` e
`scheduler` (`deploy/docker-compose.yml`). Tudo aqui, menos este arquivo, fica fora do Git
(`.gitignore`).

Push (D099): coloque o JSON da conta de serviço do Firebase como `fcm.json` e use, no `.env`:

```
PUSH_PROVIDER=fcm
FCM_PROJECT_ID=<id do projeto no Firebase>
FCM_CREDENTIALS_FILE=/run/secrets/push/fcm.json
```

Permissão: o processo roda como o usuário `app` (uid 10001) do contêiner.

```bash
sudo chown 10001:10001 deploy/secrets/fcm.json && sudo chmod 0400 deploy/secrets/fcm.json
```

Passo a passo completo: `docs/runbook.md`, seção "App móvel da equipe".
