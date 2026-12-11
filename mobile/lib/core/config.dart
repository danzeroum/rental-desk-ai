/// Configuração do app por `--dart-define` (12-Factor: nada de URL ou segredo no código).
///
/// - `API_BASE_URL`: raiz do backend (ex.: `https://app.assistentecerto.com.br`). Vazio = modo
///   demonstração. Só `https`; `http` vale **apenas em debug** e só para o próprio computador
///   (`localhost`, `127.0.0.1`) ou o emulador Android (`10.0.2.2`), para rodar contra o backend
///   local: `flutter run --dart-define=API_BASE_URL=http://localhost:8000`.
/// - `DEMO_MODE=true`: força o backend de demonstração embutido (dados fictícios em memória).
library;

import 'package:flutter/foundation.dart';

class AppConfig {
  const AppConfig({required this.apiBaseUrl, required this.demoMode});

  factory AppConfig.fromEnvironment() {
    const url = String.fromEnvironment('API_BASE_URL');
    const demo = bool.fromEnvironment('DEMO_MODE');
    return AppConfig.parse(url, demo: demo, debug: kDebugMode);
  }

  /// Valida a URL do build. Configuração insegura é erro de build: o app não sobe com ela.
  factory AppConfig.parse(String raw, {required bool demo, required bool debug}) {
    final url = raw.trim();
    if (demo || url.isEmpty) return const AppConfig(apiBaseUrl: '', demoMode: true);
    final problem = baseUrlProblem(url, debug: debug);
    if (problem != null) throw ArgumentError.value(url, 'API_BASE_URL', problem);
    return AppConfig(apiBaseUrl: url.replaceFirst(RegExp(r'/+$'), ''), demoMode: false);
  }

  /// Raiz do backend, sem barra no fim. O app só fala com `/api/v1/app/*`.
  final String apiBaseUrl;

  /// Sem backend configurado, o app roda com o backend de demonstração embutido.
  final bool demoMode;

  static const appName = 'Assistente Certo';
  static const privacyPolicyUrl = 'https://buildtovalue.com.br/privacidade';
  static const apiPrefix = '/api/v1/app';

  /// Hosts aceitos com `http` em debug: o computador e o emulador Android.
  static const localHosts = {'localhost', '127.0.0.1', '10.0.2.2'};
}

/// Por que a URL não serve (`null` = serve).
String? baseUrlProblem(String url, {required bool debug}) {
  final uri = Uri.tryParse(url);
  if (uri == null || uri.host.isEmpty) return 'URL inválida.';
  if (uri.hasQuery || uri.hasFragment || uri.userInfo.isNotEmpty) {
    return 'Use só esquema, host e porta (sem usuário, ? ou #).';
  }
  if (uri.path.isNotEmpty && uri.path != '/') {
    return 'Informe a raiz do servidor; o app acrescenta ${AppConfig.apiPrefix}.';
  }
  if (uri.scheme == 'https') return null;
  if (uri.scheme != 'http') return 'Use https.';
  if (!debug) return 'Build de release só fala com https.';
  if (!AppConfig.localHosts.contains(uri.host)) {
    return 'http só em debug e para localhost ou 10.0.2.2 (emulador Android).';
  }
  return null;
}
