# Push (FCM e APNs)

Decisões: D098 (Fase 0) e **D099** (FCM real, fallback seguro, higiene de tokens) em
`docs/DECISIONS.md`. Contrato do conteúdo: seção "Push" de `contrato-api.md`.

## Como funciona

| Peça | Onde | O que faz |
|---|---|---|
| Interface | `lib/core/push.dart` | `PushService`: `register`, `tokenRefreshes`, `taps`, `forget`; `NoPushService` e `FakePushService` |
| FCM | `lib/core/push_fcm.dart` | `FcmPushService` (atrás de `MessagingPort`) e `createPushService` (decide na abertura) |
| Sessão | `lib/features/auth/auth_controller.dart` | depois do login: permissão → `POST /devices`; troca de token → reenvia e tira o antigo; sair → `DELETE /devices` (token no corpo) e apaga o token local |
| Toque | `lib/app/push_navigation.dart` | guarda o destino até haver sessão **e** o PIN estar desbloqueado; descarta ao sair da conta |
| Servidor | `app/adapters/push.py`, `app/workers/app_push.py` | FCM HTTP v1 com conta de serviço; quem recebe; aparelho morto apagado |

O app só usa Firebase quando **as duas** coisas valem:

1. build com `--dart-define=PUSH_FCM=true`;
2. arquivo de configuração do Firebase presente no build (abaixo).

Faltando qualquer uma — e sempre no modo demonstração, nos testes e na web —, o app usa
`NoPushService`: funciona normalmente, sem notificação (o tempo real continua com o app
aberto). Com a flag mas sem o arquivo, `Firebase.initializeApp()` falha, o erro vai para o log
(`push_firebase_indisponivel`, só o tipo do erro) e o app segue sem push.

Destinos do toque: `passagem.criada` e `mensagem.nova` abrem a conversa
(`/passagens?c=<conversation_id>`); `visita.atualizada` abre a agenda. Vale com o app aberto,
em segundo plano e encerrado (`getInitialMessage`). Com o app bloqueado por PIN, a conversa só
aparece depois do PIN.

## Passo a passo (dono do produto, uma vez)

### 1. Projeto e apps no Firebase

1. console.firebase.google.com → criar o projeto do Assistente Certo (sem Google Analytics).
2. Adicionar os apps:
   - Android: pacote `br.com.buildtovalue.assistente_certo`;
   - iOS: bundle `br.com.buildtovalue.assistenteCerto`;
   - macOS: bundle `br.com.buildtovalue.assistenteCerto` (o mesmo app Apple no Firebase serve
     aos dois, ou crie um segundo app Apple se o bundle do Mac for diferente).
3. Apple Developer → Keys → nova chave com **Apple Push Notifications service (APNs)** (.p8).
   No Firebase: Configurações do projeto → Cloud Messaging → app Apple → enviar a chave .p8
   (Key ID e Team ID).

### 2. Arquivos do app (nunca no Git)

Baixe no Firebase (Configurações do projeto → Seus apps) e coloque **exatamente** em:

| Arquivo | Caminho no repositório |
|---|---|
| `google-services.json` | `mobile/android/app/google-services.json` |
| `GoogleService-Info.plist` (app iOS) | `mobile/ios/Runner/GoogleService-Info.plist` |
| `GoogleService-Info.plist` (app macOS) | `mobile/macos/Runner/GoogleService-Info.plist` |

- Os três já estão no `mobile/.gitignore` (`google-services.json`, `GoogleService-Info.plist`,
  `lib/firebase_options.dart`). Confira antes de qualquer commit:
  `git check-ignore -v mobile/android/app/google-services.json mobile/ios/Runner/GoogleService-Info.plist`.
- **Não** arraste o plist para o Xcode (isso o referencia no `project.pbxproj` versionado e
  quebra o build de quem não tem o arquivo). A fase "Firebase (opcional)" do alvo Runner já o
  copia para o app quando ele existe.
- No Android, o plugin `com.google.gms.google-services` só é aplicado quando o JSON existe
  (`android/app/build.gradle.kts`).
- Não é preciso `flutterfire configure` nem `firebase_options.dart`: o app inicializa pela
  configuração nativa.

### 3. Capacidades Apple (Xcode, uma vez)

Em `ios/Runner.xcworkspace` e `macos/Runner.xcworkspace`, alvo Runner → Signing &
Capabilities: **Push Notifications** e **Background Modes → Remote notifications**. Isso cria
o arquivo de entitlements (pode versionar: não tem segredo). O perfil de provisionamento
precisa ter push habilitado.

### 4. Build com push

```bash
cd mobile
flutter run --dart-define=API_BASE_URL=http://localhost:8000 --dart-define=PUSH_FCM=true
flutter build appbundle --release --dart-define=API_BASE_URL=https://<domínio> --dart-define=PUSH_FCM=true
flutter build ipa --release --dart-define=API_BASE_URL=https://<domínio> --dart-define=PUSH_FCM=true
```

No CI, os arquivos vêm de segredos do GitHub (em base64; ver `distribuicao.md`):
`FIREBASE_ANDROID_JSON_BASE64`, `FIREBASE_IOS_PLIST_BASE64`, `FIREBASE_MACOS_PLIST_BASE64`. Sem
eles, o job compila com `PUSH_FCM=false`.

### 5. Servidor

Ver `docs/runbook.md`, seção "App móvel da equipe" → "Ligar o push (FCM)": conta de serviço em
`deploy/secrets/fcm.json`, `PUSH_PROVIDER=fcm`, reiniciar, `make check-piloto`.

## Permissão

Pedida **logo depois do login** (nunca na abertura do app nem na tela de login): é quando a
pessoa entende para que serve. Recusada, o app funciona sem push e nada vai ao servidor. No
Android 13+, a permissão `POST_NOTIFICATIONS` vem do plugin.

## Token

- Registro: `POST /api/v1/app/devices {platform, token}` (o servidor guarda cifrado).
- Troca (`onTokenRefresh`): o app registra o novo e remove o antigo.
- Sair: `DELETE /api/v1/app/devices {token}` (no corpo, fora de logs de acesso) e
  `deleteToken()` no aparelho.
- Token que o FCM recusa (`UNREGISTERED`, `SENDER_ID_MISMATCH`, `INVALID_ARGUMENT` no campo do
  token): o servidor apaga o aparelho sozinho.
- O firebase_messaging 17 marcou `getToken`/`onTokenRefresh` como obsoletos em favor do
  registro por FID (`register`/`onRegistered`). O app usa o token clássico porque é o alvo
  `message.token` do FCM HTTP v1 no servidor; migrar exige mudar os dois lados juntos (D099).

## Conteúdo (LGPD)

```json
{
  "notification": {"title": "Nova passagem", "body": "Um cliente quer falar com a equipe. Abra o app."},
  "data": {"type": "passagem.criada", "handoff_id": "…", "conversation_id": "…"}
}
```

Nunca nome, telefone, texto da mensagem, valores ou datas do cliente: o Google e a Apple não
precisam ver isso. O servidor recusa montar um push com chave fora de `type` e ids (UUID).
