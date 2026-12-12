# Build, assinatura e distribuição

## CI (`.github/workflows/mobile.yml`)

| Gatilho | O que roda |
|---|---|
| PR ou push que mexe em `mobile/**` | `flutter analyze` + `flutter test` (Linux) |
| idem | APK de depuração (Linux) como artefato |
| tag `mobile-v*` ou disparo manual | APK/AAB de release, IPA sem assinatura e app macOS (`macos-latest`) |

Sem segredos de assinatura, os builds de release saem **sem assinatura** (servem para
conferir que compilam). Com os segredos abaixo, o job assina.

## Segredos do GitHub (nunca no código)

| Segredo | Para |
|---|---|
| `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` | assinar AAB/APK |
| `APP_API_BASE_URL` | URL do servidor real gravada no build (`--dart-define`) |
| `IOS_CERT_P12_BASE64`, `IOS_CERT_PASSWORD`, `IOS_PROVISION_PROFILE_BASE64` | IPA (TestFlight) |
| `MACOS_CERT_P12_BASE64`, `MACOS_CERT_PASSWORD`, `APPLE_NOTARY_*` | app do Mac assinado e notarizado |
| `FIREBASE_ANDROID_JSON_BASE64` | `google-services.json` (push no Android); sem ele, build sem push |
| `FIREBASE_IOS_PLIST_BASE64`, `FIREBASE_MACOS_PLIST_BASE64` | `GoogleService-Info.plist` (push no iPhone e no Mac) |

Para gerar o valor: `base64 -w0 mobile/android/app/google-services.json` (no Mac:
`base64 -i <arquivo>`). Com os segredos, o CI grava os arquivos e compila com `PUSH_FCM=true`.

## Passos humanos

1. **Android:** criar o keystore (`keytool -genkey …`), guardar fora do repositório, cadastrar
   o app na Play Console, publicar no teste interno para o piloto.
2. **iPhone/iPad:** App ID, certificado de distribuição e perfil no Apple Developer; subir o IPA
   ao TestFlight (Transporter ou `xcrun altool`).
3. **Mac:** distribuir pelo TestFlight para Mac ou como DMG notarizado.
4. **Lojas:** política de privacidade, formulários de privacidade (textos prontos abaixo),
   conta de demonstração para a revisão da Apple (usar uma imobiliária de teste, nunca dados
   reais).

## Privacidade nas lojas (textos prontos)

Base: o que o app **envia do aparelho** e o que **guarda nele**, conferido no código
(`lib/core/storage/secure_store.dart`, `lib/data/http_app_api.dart`, `pubspec.yaml`):

- **guardado no aparelho** (armazenamento seguro do sistema): refresh token da sessão, token de
  push e o hash do PIN (com sal). Nenhum dado de cliente (lead) é gravado no aparelho: conversas,
  nomes e telefones ficam só na memória enquanto a tela está aberta;
- **enviado ao servidor**: e-mail corporativo, senha e código TOTP (só no login), token de push
  e as mensagens que o corretor escreve para o cliente (é a função do app);
- **sem** SDK de analytics, publicidade, crash reporting ou localização; nenhum rastreamento; o
  Firebase é usado só para entregar notificações (sem Analytics);
- tudo trafega por HTTPS (o build de release recusa `http`).

> Atenção (revisão jurídica): o briefing listava só e-mail e token de push. As mensagens que o
> corretor digita também saem do aparelho; por isso estão declaradas abaixo. Declarar a menos
> é motivo de remoção nas duas lojas.

### Google Play — Segurança dos dados (Data safety)

| Pergunta | Resposta |
|---|---|
| O app coleta ou compartilha algum dos tipos de dados exigidos? | Sim |
| Todos os dados são criptografados em trânsito? | Sim |
| Você oferece uma forma de solicitar a exclusão dos dados? | Sim — a imobiliária remove a pessoa da equipe no painel (os aparelhos e sessões dela são apagados) e o titular pode pedir a exclusão pelo canal da política de privacidade |
| O app é destinado a crianças? | Não |

| Tipo de dado | Coletado | Compartilhado | Opcional? | Finalidade |
|---|---|---|---|---|
| Informações pessoais → Endereço de e-mail | Sim | Não | Obrigatório | Funcionalidade do app; Gerenciamento da conta |
| Mensagens → Outras mensagens no app | Sim | Não | Obrigatório | Funcionalidade do app (resposta do corretor ao cliente da imobiliária) |
| IDs do dispositivo ou outros IDs (token de push) | Sim | Não | Opcional (só com a permissão de notificações) | Funcionalidade do app (avisos de passagem, mensagem e visita) |
| Localização, contatos, fotos, áudio, arquivos, agenda, saúde, finanças, histórico de navegação, atividade no app para analytics, diagnóstico | Não | Não | — | — |

"Compartilhado" = não: o Firebase Cloud Messaging atua como prestador de serviço que só entrega
a notificação (o conteúdo leva apenas ids e texto genérico), o que o Google classifica como
transferência a prestador de serviço, não compartilhamento.

### Apple — Privacidade do app (App Privacy)

- **Data Used to Track You:** nenhum. **Tracking:** não.
- **Data Linked to You:**

| Categoria → tipo | Finalidade | Vinculado à identidade | Rastreamento |
|---|---|---|---|
| Contact Info → Email Address | App Functionality | Sim | Não |
| User Content → Emails or Text Messages (respostas do corretor ao cliente) | App Functionality | Sim | Não |
| Identifiers → Device ID (token de push) | App Functionality | Sim | Não |

- **Data Not Linked to You:** nenhum.
- Não coletado: Location, Health & Fitness, Financial Info, Contacts, Browsing History, Search
  History, Purchases, Usage Data, Diagnostics, Sensitive Info, Other Data.
- Revisão: informar a conta de demonstração e que o app é de uso interno de imobiliárias
  (login criado pelo gestor no painel; sem cadastro aberto).

## Builds locais

```bash
cd mobile
flutter build apk --release --dart-define=API_BASE_URL=https://app.exemplo.com.br
flutter build ipa --release --dart-define=API_BASE_URL=https://app.exemplo.com.br
flutter build macos --release --dart-define=API_BASE_URL=https://app.exemplo.com.br
```

Sem `API_BASE_URL`, o build sai em modo demonstração (útil para vendas e treinamento).

O build Android pede **JDK 21** (`flutter config --jdk-dir <caminho>` se a máquina tiver
outro). O lint do AGP 9 quebra em JDK 17 ao analisar plugins Kotlin como o `firebase_core`
(`NoSuchMethodError: List.removeLast`). O bytecode do app continua em Java 17.
