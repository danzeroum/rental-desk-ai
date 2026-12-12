/// D101: imagem no chat e endereço da visita. As regras do servidor de demonstração são as do
/// backend (magic bytes, 5 MB, papel, estado da imobiliária, janela, `client_id`, retenção) e o
/// cliente HTTP manda multipart e lê os bytes pelo endpoint autenticado, sem cache.
library;

import 'dart:typed_data';

import 'package:assistente_certo/core/errors.dart';
import 'package:assistente_certo/core/media.dart';
import 'package:assistente_certo/core/storage/secure_store.dart';
import 'package:assistente_certo/data/demo/demo_seed.dart';
import 'package:assistente_certo/data/demo/demo_server.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers.dart';
import 'http_app_api_test.dart' show build, error, json, tokens;

TypeMatcher<ApiException> apiError(String code, [int? status]) => isA<ApiException>()
    .having((e) => e.code, 'code', code)
    .having((e) => e.status, 'status', status ?? anything);

final jpeg = Uint8List.fromList([0xFF, 0xD8, 0xFF, 0xE0, ...List.filled(32, 7)]);

void main() {
  group('magic bytes no aparelho', () {
    test('JPEG, PNG e WebP pelo começo do arquivo; o resto é recusado', () {
      expect(sniffImage(jpeg), 'image/jpeg');
      expect(sniffImage(tinyPng), 'image/png');
      final webp = Uint8List.fromList([...'RIFF'.codeUnits, 0, 0, 0, 0, ...'WEBPVP8 '.codeUnits]);
      expect(sniffImage(webp), 'image/webp');
      final html = Uint8List.fromList('<html><script>alert(1)</script>'.codeUnits);
      expect(sniffImage(html), isNull);
      expect(imageProblem(html), contains('JPEG, PNG ou WebP'));
      expect(imageProblem(Uint8List(0)), contains('vazia'));
      final big = Uint8List(maxImageBytes + 1)..setAll(0, [0xFF, 0xD8, 0xFF]);
      expect(imageProblem(big), contains('5 MB'));
      final exact = Uint8List(maxImageBytes)..setAll(0, [0xFF, 0xD8, 0xFF]);
      expect(imageProblem(exact), isNull);
    });
  });

  group('servidor de demonstração', () {
    late TestClock clock;
    late DemoServer s;

    setUp(() {
      clock = TestClock();
      s = DemoServer(clock: clock.call);
    });

    String assumed(String email, String conversationId) {
      final token = tokenFor(s, email);
      s.assume(token, handoffIdOf(s, conversationId));
      return token;
    }

    test('envia, lê de volta e o mesmo client_id não duplica', () {
      final c = assumed(corretor, 'conv_marina');
      final m = s.sendImage(c, 'conv_marina', tinyPng, 'img-1', caption: 'Fachada');
      expect(m.kind, 'image');
      expect(m.text, 'Fachada');
      expect(m.image!.mimeType, 'image/png');
      expect(m.image!.url, '/api/v1/app/midias/${m.image!.id}');
      expect(s.imageBytes(c, m.image!.id), tinyPng);
      final again = s.sendImage(c, 'conv_marina', tinyPng, 'img-1', caption: 'Fachada');
      expect(again.id, m.id);
      expect(s.images, hasLength(1));
      expect(s.audit.last['kind'], 'image');
    });

    test('arquivo falso → 415; acima de 5 MB → 413; legenda longa → 422', () {
      final c = assumed(corretor, 'conv_marina');
      final fake = Uint8List.fromList('<script>alert(1)</script>'.codeUnits);
      expect(
        () => s.sendImage(c, 'conv_marina', fake, 'a'),
        throwsA(apiError(ErrorCodes.mediaUnsupportedType, 415)),
      );
      final big = Uint8List(maxImageBytes + 1)..setAll(0, [0xFF, 0xD8, 0xFF]);
      expect(
        () => s.sendImage(c, 'conv_marina', big, 'b'),
        throwsA(apiError(ErrorCodes.mediaTooLarge, 413)),
      );
      expect(
        () => s.sendImage(c, 'conv_marina', jpeg, 'c', caption: 'x' * (maxCaptionLength + 1)),
        throwsA(apiError(ErrorCodes.validation, 422)),
      );
      expect(s.images, isEmpty);
    });

    test('mesmas regras do texto: assumir, janela de 24 h, sombra e fora de serviço', () {
      final g = tokenFor(s, gestor);
      expect(
        () => s.sendImage(g, 'conv_marina', jpeg, '1'),
        throwsA(apiError(ErrorCodes.handoffNotAssumed, 409)),
      );
      final c = tokenFor(s, corretor);
      expect(
        () => s.sendImage(c, 'conv_paula', jpeg, '2'), // janela de 24 h já fechou
        throwsA(apiError(ErrorCodes.whatsappWindowExpired, 422)),
      );
      s.tenants[tenantRiviera]!.status = TenantStatus.shadow;
      expect(
        () => s.sendImage(c, 'conv_pedro', jpeg, '3'),
        throwsA(apiError(ErrorCodes.tenantNotActive, 409)),
      );
      final b = tokenFor(s, suspensa);
      expect(
        () => s.sendImage(b, 'conv_mare', jpeg, '4'),
        throwsA(apiError(ErrorCodes.tenantOutOfService, 403)),
      );
      expect(s.images, isEmpty);
    });

    test('outro corretor não envia nem lê; outra imobiliária recebe 404', () {
      final c = assumed(corretor, 'conv_marina');
      final id = s.sendImage(c, 'conv_marina', jpeg, 'x').image!.id;
      final other = tokenFor(s, corretora2);
      expect(() => s.sendImage(other, 'conv_marina', jpeg, 'y'), throwsA(isA<ApiException>()));
      expect(() => s.imageBytes(other, id), throwsA(apiError(ErrorCodes.forbidden, 403)));
      expect(s.imageBytes(tokenFor(s, gestor), id), jpeg);
      final mare = tokenFor(s, suspensa);
      expect(() => s.imageBytes(mare, id), throwsA(apiError(ErrorCodes.notFound, 404)));
    });

    test('fora de serviço: a imagem já enviada continua legível', () {
      final c = assumed(corretor, 'conv_marina');
      final id = s.sendImage(c, 'conv_marina', jpeg, 'x').image!.id;
      s.setTenantStatus(tenantRiviera, TenantStatus.suspended);
      expect(s.imageBytes(tokenFor(s, corretor), id), jpeg);
    });

    test('retenção de 90 dias: bytes somem, mensagem vira "expirada" e leitura dá 410', () {
      final c = assumed(corretor, 'conv_marina');
      final m = s.sendImage(c, 'conv_marina', jpeg, 'x');
      clock.advance(imageRetention - const Duration(minutes: 1));
      expect(s.purgeExpiredImages(), 0);
      clock.advance(const Duration(minutes: 2));
      expect(s.purgeExpiredImages(), 1);
      expect(s.purgeExpiredImages(), 0);
      final g = tokenFor(s, gestor);
      expect(() => s.imageBytes(g, m.image!.id), throwsA(apiError(ErrorCodes.mediaPurged, 410)));
      final page = s.messages(g, 'conv_marina');
      final kept = page.items.firstWhere((i) => i.id == m.id);
      expect(kept.image!.expired, isTrue);
      expect(s.audit.last['event'], 'media_purged');
    });

    test('visita: endereço e CEP só para a equipe; mapa usa o endereço', () {
      final visits = s.listVisits(tokenFor(s, corretor), VisitPeriod.semana, mineOnly: true);
      final apto = visits.firstWhere((v) => v.propertyCode == 'APTO03');
      expect(apto.address, 'Rua Guarani, 120, ap. 32');
      expect(apto.postalCode, '11680-000');
      expect(apto.mapsQuery, 'Rua Guarani, 120, ap. 32, Itaguá, 11680-000');
      final juliana = s.listVisits(tokenFor(s, corretora2), VisitPeriod.semana, mineOnly: true);
      final semEndereco = juliana.firstWhere((v) => v.propertyCode == 'APTO09');
      expect(semEndereco.address, isNull);
      expect(semEndereco.mapsQuery, '${semEndereco.propertyTitle}, ${semEndereco.neighborhood}');
    });
  });

  group('cliente HTTP', () {
    test('envio é multipart com arquivo, client_id e legenda', () async {
      final t = build(
        (o) => json(200, {
          'id': 'm1',
          'sender_type': 'agent',
          'text': 'Fachada',
          'created_at': '2026-12-11T15:00:00Z',
          'kind': 'image',
          'image': {
            'id': 'i1',
            'mime_type': 'image/png',
            'size_bytes': tinyPng.length,
            'url': '/api/v1/app/midias/i1',
            'expired': false,
          },
        }),
      );
      t.api.tokens.access = 'a';
      final m = await t.api.sendImage('c1', tinyPng, clientId: 'k1', caption: ' Fachada ');
      expect(m.image!.id, 'i1');
      final request = t.adapter.requests.single;
      expect(request.path, '/conversas/c1/mensagens/imagem');
      expect(request.headers['Authorization'], 'Bearer a');
      final form = request.data as FormData;
      expect(Map.fromEntries(form.fields), {'client_id': 'k1', 'caption': 'Fachada'});
      final file = form.files.single;
      expect(file.key, 'file');
      expect(file.value.filename, 'imagem.png');
      expect(file.value.contentType.toString(), 'image/png');
    });

    test('lê os bytes pelo id com Bearer e sem cache; erros de mídia viram códigos', () async {
      final t = build((o) {
        if (o.path == '/midias/i1') {
          return ResponseBody.fromBytes(
            tinyPng,
            200,
            headers: {
              Headers.contentTypeHeader: ['image/png'],
            },
          );
        }
        if (o.path == '/midias/velha') return error(410, 'MEDIA_PURGED', 'Imagem removida.');
        return json(413, null);
      });
      t.api.tokens.access = 'a';
      expect(await t.api.imageBytes('i1'), tinyPng);
      final read = t.adapter.requests.first;
      expect(read.headers['Authorization'], 'Bearer a');
      expect(read.headers['Cache-Control'], 'no-store');
      expect(read.responseType, ResponseType.bytes);
      await expectLater(t.api.imageBytes('velha'), throwsA(apiError(ErrorCodes.mediaPurged, 410)));
      await expectLater(
        t.api.sendImage('c1', jpeg, clientId: 'k'),
        throwsA(apiError(ErrorCodes.mediaTooLarge, 413)),
      );
    });

    test('401 no envio: renova o token e sobe o arquivo de novo (FormData nova)', () async {
      var uploads = 0;
      final t = build((o) {
        if (o.path == '/auth/refresh') return json(200, tokens('a2', 'r2'));
        uploads++;
        if (uploads == 1) return error(401, 'UNAUTHENTICATED', 'Entre de novo.');
        return json(200, {
          'id': 'm1',
          'sender_type': 'agent',
          'text': '',
          'created_at': '2026-12-11T15:00:00Z',
          'kind': 'image',
        });
      });
      t.api.tokens.access = 'a1';
      await t.store.write(StoreKeys.refreshToken, 'r1');
      final m = await t.api.sendImage('c1', jpeg, clientId: 'k');
      expect(m.kind, 'image');
      // Sem a cópia, o Dio recusa a segunda subida ("FormData has already been finalized").
      expect(uploads, 2);
      final retried = t.adapter.requests.last;
      expect(retried.headers['Authorization'], 'Bearer a2');
    });
  });
}
