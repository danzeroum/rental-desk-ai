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

## Passos humanos

1. **Android:** criar o keystore (`keytool -genkey …`), guardar fora do repositório, cadastrar
   o app na Play Console, publicar no teste interno para o piloto.
2. **iPhone/iPad:** App ID, certificado de distribuição e perfil no Apple Developer; subir o IPA
   ao TestFlight (Transporter ou `xcrun altool`).
3. **Mac:** distribuir pelo TestFlight para Mac ou como DMG notarizado.
4. **Lojas:** política de privacidade, descrição dos dados coletados (e-mail da conta, token de
   push; nenhum dado de cliente fica no aparelho), conta de demonstração para a revisão da
   Apple (usar uma imobiliária de teste, nunca dados reais).

## Builds locais

```bash
cd mobile
flutter build apk --release --dart-define=API_BASE_URL=https://app.exemplo.com.br
flutter build ipa --release --dart-define=API_BASE_URL=https://app.exemplo.com.br
flutter build macos --release --dart-define=API_BASE_URL=https://app.exemplo.com.br
```

Sem `API_BASE_URL`, o build sai em modo demonstração (útil para vendas e treinamento).
