/// Smoke ponta a ponta contra o **backend real** (D098), usando o mesmo `HttpAppApi` do app.
///
/// Fica pulado sem `E2E_API_BASE_URL`. Quem prepara tudo (servidor local + dados) é
/// `scripts/app-smoke.sh` na raiz do repositório:
///
///   login 3 etapas → passagens → assumir → enviar com client_id (repetido = mesma mensagem)
///   → imagem (multipart, sem EXIF, lida de volta com Bearer; arquivo falso → 415)
///   → evento SSE `mensagem.nova` → gestor encerra a sessão → bloqueio imediato (SSE + 401).
library;

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:assistente_certo/core/config.dart';
import 'package:assistente_certo/core/errors.dart';
import 'package:assistente_certo/core/storage/secure_store.dart';
import 'package:assistente_certo/data/http_app_api.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';

final _env = Platform.environment;
final _baseUrl = _env['E2E_API_BASE_URL'] ?? '';
final _skip = _baseUrl.isEmpty ? 'sem E2E_API_BASE_URL (rode scripts/app-smoke.sh)' : null;

/// TOTP (RFC 6238: SHA-1, 30 s, 6 dígitos), igual a `app/core/security.totp_code`.
String totp(String secret, DateTime at) {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  final bits = StringBuffer();
  for (final ch in secret.toUpperCase().replaceAll('=', '').split('')) {
    bits.write(alphabet.indexOf(ch).toRadixString(2).padLeft(5, '0'));
  }
  final s = bits.toString();
  final key = [
    for (var i = 0; i + 8 <= s.length; i += 8) int.parse(s.substring(i, i + 8), radix: 2),
  ];
  final counter = ByteData(8)..setUint64(0, at.millisecondsSinceEpoch ~/ 1000 ~/ 30);
  final digest = Hmac(sha1, key).convert(counter.buffer.asUint8List()).bytes;
  final offset = digest.last & 0x0f;
  final value =
      ((digest[offset] & 0x7f) << 24) |
      (digest[offset + 1] << 16) |
      (digest[offset + 2] << 8) |
      digest[offset + 3];
  return (value % 1000000).toString().padLeft(6, '0');
}

HttpAppApi _client({void Function()? onEnded}) => HttpAppApi(
  config: AppConfig.parse(_baseUrl, demo: false, debug: true),
  tokens: TokenStore(MemorySecureStore()),
  onSessionEnded: onEnded,
);

Future<TokenPair> _signIn(HttpAppApi api, Map<String, dynamic> person, {int step = 0}) async {
  final first = await api.login(
    email: person['email'] as String,
    password: person['password'] as String,
  );
  expect(first, isA<MfaRequired>());
  // Cada código vale uma vez: o segundo login usa o código do passo seguinte (janela ±1).
  final at = DateTime.now().add(Duration(seconds: 30 * step));
  final done = await api.verifyTotp(
    mfaToken: (first as MfaRequired).mfaToken,
    code: totp(person['totp_secret'] as String, at),
  );
  expect(done, isA<TokenPair>());
  return done as TokenPair;
}

void main() {
  setUpAll(() => HttpOverrides.global = null); // o binding de teste bloqueia rede de verdade

  test('TOTP confere com o vetor da RFC 6238', () {
    // Segredo "12345678901234567890" em base32; T = 59 s → 94287082 (8 dígitos) → 287082.
    expect(totp('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ', DateTime.utc(1970, 1, 1, 0, 0, 59)), '287082');
  });

  test(
    'login → passagens → assumir → enviar → SSE → encerrar sessão',
    () async {
      final seed = jsonDecode(File(_env['E2E_SEED']!).readAsStringSync()) as Map<String, dynamic>;
      final handoffId = seed['handoff_id'] as String;
      final corretorSeed = seed['corretor'] as Map<String, dynamic>;
      var ended = false;
      final corretor = _client(onEnded: () => ended = true);
      final gestor = _client();

      final pair = await _signIn(corretor, corretorSeed);
      expect(pair.me.role, Role.corretor);
      await _signIn(gestor, seed['gestor'] as Map<String, dynamic>, step: 1);

      final page = await corretor.handoffs(HandoffFilter.abertas);
      final handoff = page.items.singleWhere((h) => h.id == handoffId);
      expect(handoff.status, HandoffStatus.open);

      final events = <AppEvent>[];
      final sub = corretor.events().listen(events.add);
      await Future<void>.delayed(const Duration(seconds: 1)); // SSE assinado

      final assumed = await corretor.assume(handoffId);
      expect(assumed.assumedByMe, isTrue);

      const clientId = '6f1d0c1e-8a4b-4a52-9c1e-0d5b6c7e8f90';
      final sent = await corretor.sendText(
        assumed.conversationId,
        'Oi! Já te ajudo.',
        clientId: clientId,
      );
      final again = await corretor.sendText(
        assumed.conversationId,
        'Oi! Já te ajudo.',
        clientId: clientId,
      );
      expect(again.id, sent.id); // idempotente: repetir não reenvia

      // D101: imagem pelo mesmo caminho (o servidor reescreve o arquivo sem metadados).
      final png = base64Decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
      );
      const imageClient = '0b9f2e64-3c1d-4f6e-9a7b-2d8c4e5f6a71';
      final picture = await corretor.sendImage(
        assumed.conversationId,
        png,
        clientId: imageClient,
        caption: 'Fachada',
      );
      expect(picture.kind, 'image');
      expect(picture.image!.url, '/api/v1/app/midias/${picture.image!.id}');
      final repeated = await corretor.sendImage(assumed.conversationId, png, clientId: imageClient);
      expect(repeated.id, picture.id);
      final bytes = await corretor.imageBytes(picture.image!.id);
      expect(bytes.sublist(0, 8), png.sublist(0, 8)); // PNG de volta, reescrito no servidor
      await expectLater(
        corretor.sendImage(
          assumed.conversationId,
          Uint8List.fromList(utf8.encode('<html><script>alert(1)</script>')),
          clientId: '7c2d1e0f-4b3a-4c5d-8e6f-1a2b3c4d5e6f',
        ),
        throwsA(isA<ApiException>().having((e) => e.status, 'status', 415)),
      );

      Future<void> waitFor(bool Function() ok) async {
        final deadline = DateTime.now().add(const Duration(seconds: 15));
        while (!ok()) {
          if (DateTime.now().isAfter(deadline)) {
            fail('evento não chegou: ${events.map((e) => e.type)}');
          }
          await Future<void>.delayed(const Duration(milliseconds: 100));
        }
      }

      await waitFor(
        () => events.any((e) => e.type == AppEvent.messageNew && e.data['message_id'] == sent.id),
      );
      expect(events.any((e) => e.type == AppEvent.handoffUpdated), isTrue);

      await gestor.revokeSessions(corretorSeed['id'] as String);
      await waitFor(() => events.any((e) => e.type == AppEvent.sessionRevoked));
      await expectLater(
        corretor.me(),
        throwsA(isA<ApiException>().having((e) => e.status, 'status', 401)),
      );
      expect(ended, isTrue); // o app volta ao login
      await sub.cancel();
    },
    skip: _skip,
    timeout: const Timeout(Duration(minutes: 2)),
  );
}
