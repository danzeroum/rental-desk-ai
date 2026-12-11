/// Configuração do app por `--dart-define` (12-Factor: nada de URL ou segredo no código).
///
/// - `API_BASE_URL`: raiz do backend (ex.: `https://app.assistentecerto.com.br`). Vazio = modo
///   demonstração.
/// - `DEMO_MODE=true`: força o backend de demonstração embutido (dados fictícios em memória).
library;

class AppConfig {
  const AppConfig({required this.apiBaseUrl, required this.demoMode});

  factory AppConfig.fromEnvironment() {
    const url = String.fromEnvironment('API_BASE_URL');
    const demo = bool.fromEnvironment('DEMO_MODE');
    return AppConfig(apiBaseUrl: url, demoMode: demo || url.isEmpty);
  }

  /// Raiz do backend, sem barra no fim. O app só fala com `/api/v1/app/*`.
  final String apiBaseUrl;

  /// Sem backend configurado, o app roda com o backend de demonstração embutido.
  final bool demoMode;

  static const appName = 'Assistente Certo';
  static const privacyPolicyUrl = 'https://buildtovalue.com.br/privacidade';
  static const apiPrefix = '/api/v1/app';
}
