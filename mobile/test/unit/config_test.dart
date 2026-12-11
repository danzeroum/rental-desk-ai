import 'package:assistente_certo/core/config.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('API_BASE_URL', () {
    test('vazio ou DEMO_MODE: demonstração embutida', () {
      expect(AppConfig.parse('', demo: false, debug: false).demoMode, isTrue);
      expect(AppConfig.parse('https://x.com.br', demo: true, debug: false).demoMode, isTrue);
    });

    test('https vale em release; barra no fim é removida', () {
      final c = AppConfig.parse('https://app.exemplo.com.br/', demo: false, debug: false);
      expect(c.demoMode, isFalse);
      expect(c.apiBaseUrl, 'https://app.exemplo.com.br');
    });

    test('http só em debug e só para o computador ou o emulador Android', () {
      for (final url in [
        'http://localhost:8000',
        'http://127.0.0.1:8000',
        'http://10.0.2.2:8000',
      ]) {
        expect(baseUrlProblem(url, debug: true), isNull, reason: url);
        expect(baseUrlProblem(url, debug: false), isNotNull, reason: url);
      }
      expect(baseUrlProblem('http://192.168.0.10:8000', debug: true), isNotNull);
      expect(baseUrlProblem('http://app.exemplo.com.br', debug: true), isNotNull);
    });

    test('release com http falha ao subir (erro de build, não fallback silencioso)', () {
      expect(
        () => AppConfig.parse('http://localhost:8000', demo: false, debug: false),
        throwsArgumentError,
      );
    });

    test('recusa caminho, credencial, consulta e outros esquemas', () {
      expect(baseUrlProblem('https://x.com.br/api/v1/app', debug: true), isNotNull);
      expect(baseUrlProblem('https://u:s@x.com.br', debug: true), isNotNull);
      expect(baseUrlProblem('https://x.com.br?a=1', debug: true), isNotNull);
      expect(baseUrlProblem('ftp://x.com.br', debug: true), isNotNull);
      expect(baseUrlProblem('x.com.br', debug: true), isNotNull);
    });
  });
}
