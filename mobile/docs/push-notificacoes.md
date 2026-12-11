# Push (FCM e APNs) — passos humanos

O app já tem a interface `PushService` (`lib/core/push.dart`) com implementação vazia
(`NoPushService`) e falsa para testes (`FakePushService`). O toque na notificação abre a
conversa (`/passagens?c=<id>`); isso já está testado. Falta ligar o Firebase, o que depende
de contas.

## 1. Contas (responsável: dono do produto)

1. Projeto no Firebase (console.firebase.google.com) para o Assistente Certo.
2. Apps no projeto: Android `br.com.buildtovalue.assistente_certo`; iOS e macOS
   `br.com.buildtovalue.assistenteCerto` (o bundle id da Apple não aceita `_`).
3. Apple Developer: chave APNs (.p8) enviada ao Firebase (Configurações → Cloud Messaging).
4. Conta de serviço do Firebase para o **servidor** (JSON). Guardar como segredo do
   servidor (arquivo montado), **nunca** no repositório.

## 2. App

1. `flutterfire configure` em `mobile/` gera `firebase_options.dart`, `google-services.json`
   e `GoogleService-Info.plist`. Esses arquivos identificam o projeto (não são segredos), mas
   ficam fora do repositório por padrão; o CI os recria a partir de segredos do GitHub.
2. Adicionar `firebase_core` e `firebase_messaging`; criar `FcmPushService implements
   PushService` (permissão, `getToken`, `onTokenRefresh`, `onMessageOpenedApp`,
   `getInitialMessage`) e trocar o provider `pushServiceProvider` quando houver
   configuração.
3. iOS/macOS: capacidade "Push Notifications" e "Background Modes → Remote notifications" no
   Xcode.

## 3. Servidor (Fase 0, feito)

- `app/adapters/push.py`: `PushSender`, `FakePushSender` (padrão) e `FcmPushSender` (HTTP v1
  com conta de serviço). Env: `PUSH_PROVIDER=fcm`, `FCM_PROJECT_ID`, `FCM_CREDENTIALS_FILE`.
- `app/workers/app_push.py`: só membros `online` com aparelho registrado; `passagem.criada`
  para a equipe, `mensagem.nova` do cliente para gestores e quem assumiu. Token recusado pelo
  FCM (`UNREGISTERED`) apaga o aparelho. O token fica cifrado no banco (`app_device`).

## 4. Conteúdo (LGPD)

```json
{
  "notification": {"title": "Nova passagem", "body": "Um cliente quer falar com a equipe. Abra o app."},
  "data": {"type": "passagem.criada", "conversation_id": "…"}
}
```

Nunca nome, telefone, texto da mensagem, valores ou datas do cliente: o Google e a Apple não
precisam ver isso. O app busca o resto pela API depois de aberto.
