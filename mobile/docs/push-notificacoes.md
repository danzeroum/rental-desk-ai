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

## 3. Servidor (Fase 0)

- `PushSender` com `FakePushSender` e `FcmPushSender` (HTTP v1).
- Enviar só para membros `online` com aparelho registrado; tirar o token quando o FCM
  responder `UNREGISTERED`.

## 4. Conteúdo (LGPD)

```json
{
  "notification": {"title": "Assistente Certo", "body": "Nova passagem para a equipe."},
  "data": {"type": "passagem.criada", "conversation_id": "…"}
}
```

Nunca nome, telefone, texto da mensagem, valores ou datas do cliente: o Google e a Apple não
precisam ver isso. O app busca o resto pela API depois de aberto.
