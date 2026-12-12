/// Cliente HTTP contra um servidor falso (adaptador do Dio): envelope de erro, renovação do
/// access token com uma única chamada de refresh, fim da sessão e stream SSE.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:assistente_certo/core/config.dart';
import 'package:assistente_certo/core/errors.dart';
import 'package:assistente_certo/core/storage/secure_store.dart';
import 'package:assistente_certo/data/http_app_api.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

typedef Handler = FutureOr<ResponseBody> Function(RequestOptions o);

class FakeAdapter implements HttpClientAdapter {
  FakeAdapter(this.handler);
  final Handler handler;
  final requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions o,
    Stream<Uint8List>? body,
    Future<void>? cancel,
  ) async {
    requests.add(o);
    return handler(o);
  }

  @override
  void close({bool force = false}) {}
}

ResponseBody json(int status, Object? body) => ResponseBody.fromString(
  jsonEncode(body),
  status,
  headers: {
    Headers.contentTypeHeader: ['application/json'],
  },
);

ResponseBody error(int status, String code, String message) => json(status, {
  'error': {'code': code, 'message': message},
});

Map<String, dynamic> meJson({String role = 'gestor'}) => {
  'user': {'id': 'u1', 'name': 'Rita', 'email': 'rita@x.com'},
  'tenant': {
    'id': 't1',
    'name': 'Riviera',
    'status': 'active',
    'read_only': false,
    'assistant_paused': false,
  },
  'role': role,
  'duty_status': 'online',
};

Map<String, dynamic> tokens(String access, String refresh) => {
  'access_token': access,
  'refresh_token': refresh,
  'expires_in': 900,
  'session': meJson(),
};

({HttpAppApi api, FakeAdapter adapter, MemorySecureStore store, List<int> ended}) build(Handler h) {
  final store = MemorySecureStore();
  final dio = Dio();
  final adapter = FakeAdapter(h);
  dio.httpClientAdapter = adapter;
  final ended = <int>[];
  final api = HttpAppApi(
    config: const AppConfig(apiBaseUrl: 'https://api.exemplo.test', demoMode: false),
    tokens: TokenStore(store),
    dio: dio,
    onSessionEnded: () => ended.add(1),
  );
  return (api: api, adapter: adapter, store: store, ended: ended);
}

void main() {
  test('login em passos guarda o refresh só no armazenamento seguro', () async {
    final t = build(
      (o) => switch (o.path) {
        '/auth/login' => json(200, {'mfa_token': 'm1'}),
        '/auth/totp' => json(200, tokens('a1', 'r1')),
        _ => json(404, null),
      },
    );
    final step = await t.api.login(email: 'rita@x.com', password: 'x');
    expect(step, isA<MfaRequired>());
    final pair = await t.api.verifyTotp(mfaToken: 'm1', code: '123456');
    expect(pair, isA<TokenPair>());
    expect(await t.store.read(StoreKeys.refreshToken), 'r1');
    expect(t.api.tokens.access, 'a1');
    expect(
      t.adapter.requests.first.uri.toString(),
      'https://api.exemplo.test/api/v1/app/auth/login',
    );
    expect(t.adapter.requests.first.headers['Authorization'], isNull);
  });

  test('erro do servidor vira ApiException com código e mensagem em português', () async {
    final t = build((o) => error(401, 'INVALID_CREDENTIALS', 'E-mail ou senha incorretos.'));
    expect(
      () => t.api.login(email: 'a', password: 'b'),
      throwsA(
        isA<ApiException>()
            .having((e) => e.code, 'code', 'INVALID_CREDENTIALS')
            .having((e) => e.message, 'message', 'E-mail ou senha incorretos.'),
      ),
    );
  });

  test('sem envelope: código pelo status; sem resposta: erro de rede', () async {
    final t = build((o) => json(403, null));
    t.api.tokens.access = 'a';
    await expectLater(
      t.api.team(),
      throwsA(isA<ApiException>().having((e) => e.code, 'c', ErrorCodes.forbidden)),
    );
    final n = build((o) => throw DioException.connectionError(requestOptions: o, reason: 'x'));
    n.api.tokens.access = 'a';
    await expectLater(
      n.api.me(),
      throwsA(isA<ApiException>().having((e) => e.isNetwork, 'rede', isTrue)),
    );
  });

  test('401 → um refresh e repete a chamada com o novo token', () async {
    var refreshes = 0;
    final t = build((o) {
      if (o.path == '/auth/refresh') {
        refreshes++;
        return json(200, tokens('a2', 'r2'));
      }
      if (o.headers['Authorization'] == 'Bearer a2') return json(200, meJson());
      return error(401, 'UNAUTHENTICATED', 'expirou');
    });
    await t.store.write(StoreKeys.refreshToken, 'r1');
    t.api.tokens.access = 'a1';
    final me = await t.api.me();
    expect(me.user.name, 'Rita');
    expect(refreshes, 1);
    expect(await t.store.read(StoreKeys.refreshToken), 'r2');
  });

  test('várias chamadas com 401 ao mesmo tempo fazem um único refresh', () async {
    var refreshes = 0;
    final t = build((o) async {
      if (o.path == '/auth/refresh') {
        refreshes++;
        await Future<void>.delayed(const Duration(milliseconds: 20));
        return json(200, tokens('a2', 'r2'));
      }
      if (o.headers['Authorization'] == 'Bearer a2') return json(200, meJson());
      return error(401, 'UNAUTHENTICATED', 'expirou');
    });
    await t.store.write(StoreKeys.refreshToken, 'r1');
    t.api.tokens.access = 'a1';
    await Future.wait([t.api.me(), t.api.me(), t.api.me()]);
    expect(refreshes, 1);
  });

  test('refresh recusado (reuso/revogação) apaga os tokens e encerra a sessão', () async {
    final t = build(
      (o) => o.path == '/auth/refresh'
          ? error(401, 'REFRESH_REUSED', 'Por segurança, encerramos sua sessão.')
          : error(401, 'UNAUTHENTICATED', 'expirou'),
    );
    await t.store.write(StoreKeys.refreshToken, 'r1');
    t.api.tokens.access = 'a1';
    await expectLater(t.api.me(), throwsA(isA<ApiException>()));
    expect(await t.store.read(StoreKeys.refreshToken), isNull);
    expect(t.api.tokens.access, isNull);
    expect(t.ended, [1]);
  });

  test('logout apaga os tokens mesmo sem rede', () async {
    final t = build((o) => throw DioException.connectionError(requestOptions: o, reason: 'x'));
    await t.store.write(StoreKeys.refreshToken, 'r1');
    t.api.tokens.access = 'a1';
    await t.api.logout();
    expect(await t.store.read(StoreKeys.refreshToken), isNull);
  });

  test('rotas e parâmetros do contrato', () async {
    final t = build(
      (o) => switch (o.path) {
        '/passagens' => json(200, {
          'items': [],
          'counts': {'abertas': 1, 'sem_desfecho': 2, 'todas': 3},
        }),
        '/visitas' => json(200, []),
        '/imoveis' => json(200, {'items': [], 'neighborhoods': []}),
        _ => json(200, {}),
      },
    );
    t.api.tokens.access = 'a';
    final page = await t.api.handoffs(HandoffFilter.semDesfecho);
    expect(page.counts.todas, 3);
    await t.api.visits(VisitPeriod.semana, mineOnly: false);
    await t.api.searchProperties(const CatalogQuery(text: 'rivi', maxPriceCents: 100000));
    final q = t.adapter.requests.map((r) => r.uri.queryParameters).toList();
    expect(q[0], {'filtro': 'sem_desfecho'});
    expect(q[1], {'periodo': 'semana', 'escopo': 'todas'});
    expect(q[2], {'q': 'rivi', 'valor_max_centavos': '100000'});
    expect(t.adapter.requests.every((r) => r.headers['Authorization'] == 'Bearer a'), isTrue);
  });

  test('aparelho: registra com plataforma e sai com o token no corpo, não na URL', () async {
    final t = build((o) => ResponseBody.fromString('', 204));
    t.api.tokens.access = 'a';
    const token = 'fcm:APA91b-token/com+caracteres=';
    await t.api.registerDevice(platform: 'ios', token: token);
    await t.api.unregisterDevice(token);
    final (post, delete) = (t.adapter.requests[0], t.adapter.requests[1]);
    expect([post.method, post.path], ['POST', '/devices']);
    expect(post.data, {'platform': 'ios', 'token': token});
    expect([delete.method, delete.path], ['DELETE', '/devices']);
    expect(delete.data, {'token': token});
    expect(delete.uri.toString(), 'https://api.exemplo.test/api/v1/app/devices');
  });

  test('envio de mensagem manda client_id (idempotência)', () async {
    final t = build(
      (o) => json(201, {
        'id': 'm1',
        'sender_type': 'agent',
        'text': (o.data as Map)['text'],
        'created_at': '2026-12-11T15:00:00Z',
        'delivery_status': 'sent',
      }),
    );
    t.api.tokens.access = 'a';
    final m = await t.api.sendText('c1', 'Olá', clientId: 'abc');
    expect(m.delivery, DeliveryStatus.sent);
    expect(t.adapter.requests.single.data, {'text': 'Olá', 'client_id': 'abc'});
  });

  test('stream SSE vira eventos tipados', () async {
    final t = build((o) {
      expect(o.path, '/stream');
      final body = Stream<Uint8List>.fromIterable([
        utf8.encode(': ping\n\n'),
        utf8.encode('event: passagem.criada\ndata: {"handoff_id":"h1","conversation_id":"c1"}\n\n'),
      ]);
      return ResponseBody(
        body,
        200,
        headers: {
          Headers.contentTypeHeader: ['text/event-stream'],
        },
      );
    });
    t.api.tokens.access = 'a';
    final events = await t.api.events().take(2).toList();
    // Primeiro o aviso local de que a ligação abriu (faixa de conexão), depois o do servidor.
    expect(events.first.type, AppEvent.linkUp);
    final first = events.last;
    expect(first.type, AppEvent.handoffCreated);
    expect(first.handoffId, 'h1');
    expect(first.conversationId, 'c1');
  });

  test('stream que cai avisa a queda e volta sozinho', () async {
    var calls = 0;
    final t = build((o) {
      calls++;
      if (calls == 1) return error(502, 'SERVER_ERROR', 'fora');
      return ResponseBody(
        Stream<Uint8List>.fromIterable([utf8.encode(': ping\n\n')]),
        200,
        headers: {
          Headers.contentTypeHeader: ['text/event-stream'],
        },
      );
    });
    t.api.tokens.access = 'a';
    final events = await t.api
        .events()
        .take(2)
        .toList()
        .timeout(const Duration(seconds: 10));
    expect(events.map((e) => e.type), [AppEvent.linkDown, AppEvent.linkUp]);
  });
}
