/// Push (D099): leitura do `data`, cliente FCM atrás do [MessagingPort], fallback sem
/// Firebase, destino do toque com login e PIN e o ciclo do token na sessão.
library;

import 'dart:async';

import 'package:assistente_certo/app/providers.dart';
import 'package:assistente_certo/app/push_navigation.dart';
import 'package:assistente_certo/core/push.dart';
import 'package:assistente_certo/core/push_fcm.dart';
import 'package:assistente_certo/core/routing/guards.dart';
import 'package:assistente_certo/core/storage/secure_store.dart';
import 'package:assistente_certo/data/demo/demo_server.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:assistente_certo/features/auth/app_lock.dart';
import 'package:assistente_certo/features/auth/auth_controller.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers.dart';

const conv = '6f1c2b0e-8a4d-4f5e-9b1a-2c3d4e5f6a7b';

class FakePort implements MessagingPort {
  FakePort({this.allowed = true, this.token = 'fcm-1', this.initial});

  bool allowed;
  String? token;
  Map<String, Object?>? initial;
  int permissionAsks = 0, tokenReads = 0, deletes = 0;
  final opened = StreamController<Map<String, Object?>>.broadcast();
  final refresh = StreamController<String>.broadcast();

  @override
  Future<bool> requestPermission() async {
    permissionAsks++;
    return allowed;
  }

  @override
  Future<String?> getToken() async {
    tokenReads++;
    return token;
  }

  @override
  Stream<String> get onTokenRefresh => refresh.stream;

  @override
  Stream<Map<String, Object?>> get onOpened => opened.stream;

  @override
  Future<Map<String, Object?>?> initialOpened() async => initial;

  @override
  Future<void> deleteToken() async => deletes++;
}

Me me() => Me.fromJson({
  'user': {'id': 'u1', 'name': 'Rita', 'email': 'rita@x.com'},
  'tenant': {
    'id': 't1',
    'name': 'Riviera',
    'status': 'active',
    'read_only': false,
    'assistant_paused': false,
  },
  'role': 'corretor',
  'duty_status': 'online',
});

void main() {
  group('data da notificação', () {
    test('passagem e mensagem abrem a conversa; visita abre a agenda', () {
      expect(
        pushTapFromData({'type': 'passagem.criada', 'conversation_id': conv, 'handoff_id': 'h'}),
        const OpenConversation(conv),
      );
      expect(
        pushTapFromData({'type': 'mensagem.nova', 'conversation_id': 'conv_pedro'}),
        const OpenConversation('conv_pedro'),
      );
      expect(pushTapFromData({'type': 'visita.atualizada', 'visit_id': 'v'}), const OpenAgenda());
    });

    test('tipo desconhecido ou id que mexeria na rota: só abre o app', () {
      expect(pushTapFromData({'type': 'outro', 'conversation_id': conv}), isNull);
      expect(pushTapFromData({'type': 'mensagem.nova'}), isNull);
      for (final bad in ['../mais/equipe', 'a?b=1', 'x/y', '', 'a' * 65]) {
        expect(pushTapFromData({'type': 'mensagem.nova', 'conversation_id': bad}), isNull);
      }
    });
  });

  group('FcmPushService', () {
    test('sem permissão não pede token', () async {
      final port = FakePort(allowed: false);
      final push = FcmPushService(port, platform: 'ios');
      expect(await push.register(), isNull);
      expect(port.permissionAsks, 1);
      expect(port.tokenReads, 0);
    });

    test('com permissão devolve o token; troca de token passa adiante', () async {
      final port = FakePort();
      final push = FcmPushService(port, platform: 'android');
      expect(await push.register(), 'fcm-1');
      final refreshed = push.tokenRefreshes.first;
      port.refresh.add('fcm-2');
      expect(await refreshed, 'fcm-2');
      await push.forget();
      expect(port.deletes, 1);
    });

    test('toque com o app encerrado vem primeiro; depois os de segundo plano', () async {
      final port = FakePort(initial: {'type': 'passagem.criada', 'conversation_id': conv});
      final push = FcmPushService(port, platform: 'android');
      final taps = <PushTap>[];
      final sub = push.taps.listen(taps.add);
      await pumpEventQueue();
      port.opened
        ..add({'type': 'lixo'})
        ..add({'type': 'visita.atualizada', 'visit_id': 'v1'});
      await pumpEventQueue();
      expect(taps, [const OpenConversation(conv), const OpenAgenda()]);
      await sub.cancel();
      // A mensagem inicial é entregue uma vez só.
      final again = <PushTap>[];
      final sub2 = push.taps.listen(again.add);
      await pumpEventQueue();
      expect(again, isEmpty);
      await sub2.cancel();
    });
  });

  group('createPushService (fallback sem Firebase)', () {
    test('sem a flag, em demonstração ou fora de celular/Mac: sem push e sem Firebase', () async {
      var connects = 0;
      Future<MessagingPort> connect() async {
        connects++;
        return FakePort();
      }

      for (final (enabled, demo, platform) in [
        (false, false, TargetPlatform.android),
        (true, true, TargetPlatform.android),
        (true, false, TargetPlatform.windows),
      ]) {
        final push = await createPushService(
          enabled: enabled,
          demoMode: demo,
          platform: platform,
          connect: connect,
        );
        expect(push, isA<NoPushService>());
      }
      expect(connects, 0);
    });

    test('Firebase sem configuração no build: segue sem push, sem lançar', () async {
      final push = await createPushService(
        enabled: true,
        demoMode: false,
        platform: TargetPlatform.iOS,
        connect: () async => throw StateError('GoogleService-Info.plist ausente'),
      );
      expect(push, isA<NoPushService>());
      expect(await push.register(), isNull);
      expect(push.platform, 'ios');
    });

    test('com configuração: cliente FCM da plataforma', () async {
      final push = await createPushService(
        enabled: true,
        demoMode: false,
        platform: TargetPlatform.macOS,
        connect: () async => FakePort(),
      );
      expect(push, isA<FcmPushService>());
      expect(push.platform, 'macos');
    });

    test('plataformas com FCM', () {
      expect(pushPlatform(TargetPlatform.android, web: false), 'android');
      expect(pushPlatform(TargetPlatform.iOS, web: false), 'ios');
      expect(pushPlatform(TargetPlatform.macOS, web: false), 'macos');
      expect(pushPlatform(TargetPlatform.windows, web: false), isNull);
      expect(pushPlatform(TargetPlatform.android, web: true), isNull);
    });
  });

  group('PushNavigator (login e PIN)', () {
    final signedIn = SignedIn(me());
    const unlocked = LockState(enabled: true);
    const locked = LockState(enabled: true, locked: true);

    test('com sessão e desbloqueado: vai direto', () {
      final went = <String>[];
      PushNavigator(go: went.add).onTap(const OpenConversation(conv), signedIn, unlocked);
      expect(went, [Paths.passagensCom(conv)]);
    });

    test('bloqueado por PIN: espera o desbloqueio', () {
      final went = <String>[];
      final nav = PushNavigator(go: went.add)
        ..onTap(const OpenConversation(conv), signedIn, locked);
      expect(went, isEmpty);
      expect(nav.pending, Paths.passagensCom(conv));
      nav.flush(signedIn, locked);
      expect(went, isEmpty);
      nav.flush(signedIn, unlocked);
      expect(went, [Paths.passagensCom(conv)]);
      nav.flush(signedIn, unlocked);
      expect(went, hasLength(1)); // uma vez só
    });

    test('app encerrado: espera restaurar a sessão ou o login', () {
      final went = <String>[];
      final nav = PushNavigator(go: went.add)
        ..onTap(const OpenAgenda(), const AuthLoading(), const LockState());
      nav
        ..flush(const SignedOut(), const LockState())
        ..flush(const NeedsTotp('m'), const LockState());
      expect(went, isEmpty);
      nav.flush(signedIn, const LockState());
      expect(went, [Paths.agenda]);
    });

    test('quem saiu da conta não deixa destino para o próximo', () {
      final went = <String>[];
      final nav = PushNavigator(go: went.add)
        ..onTap(const OpenConversation(conv), signedIn, locked)
        ..signedOut();
      nav.flush(signedIn, unlocked);
      expect(went, isEmpty);
    });
  });

  group('token na sessão', () {
    late TestEnv env;

    Future<void> login() async {
      final auth = env.container().read(authControllerProvider.notifier);
      await auth.restore();
      await auth.login(corretor, demoPassword);
      await auth.verifyTotp(demoTotpCode);
    }

    setUp(() => env = TestEnv());

    test('login registra; troca de token reenvia e tira o antigo; sair apaga', () async {
      final c = env.container();
      final auth = c.read(authControllerProvider.notifier);
      await auth.restore();
      await auth.login(corretor, demoPassword);
      await auth.verifyTotp(demoTotpCode);
      await pumpEventQueue();
      expect(env.push.registerCalls, 1);
      expect(env.server.devices.keys, ['fake-device-token']);
      expect(await env.store.read(StoreKeys.pushToken), 'fake-device-token');

      env.push.refreshToken('fcm-novo');
      await pumpEventQueue();
      expect(env.server.devices.keys, ['fcm-novo']);
      expect(await env.store.read(StoreKeys.pushToken), 'fcm-novo');

      await auth.logout();
      expect(env.server.devices, isEmpty);
      expect(await env.store.read(StoreKeys.pushToken), isNull);
      expect(env.push.forgotten, isTrue);

      env.push.refreshToken('fcm-depois-de-sair');
      await pumpEventQueue();
      expect(env.server.devices, isEmpty); // sem sessão, nada é registrado
    });

    test(
      'gestor encerra as sessões: servidor apaga o aparelho; novo login registra de novo',
      () async {
        final c = env.container();
        final auth = c.read(authControllerProvider.notifier);
        await login();
        await pumpEventQueue();
        expect(env.server.devices.keys, ['fake-device-token']);

        final rita = env.server.verifyTotp(
          (env.server.login(gestor, demoPassword) as MfaRequired).mfaToken,
          demoTotpCode,
        ) as TokenPair;
        env.server.revokeSessions(rita.accessToken, 'usr_carlos');
        expect(env.server.devices, isEmpty); // D103: revogar leva junto o push da pessoa
        c.read(sessionBusProvider).end(); // o que o `sessao.revogada` faz no app
        await pumpEventQueue();
        expect(c.read(authControllerProvider), isA<SignedOut>());

        await auth.login(corretor, demoPassword);
        await auth.verifyTotp(demoTotpCode);
        await pumpEventQueue();
        expect(env.server.devices.keys, ['fake-device-token']); // sem bloqueio residual
        expect(env.server.devices['fake-device-token']?.$1, 'usr_carlos');
      },
    );

    test('sem permissão (token nulo): nada vai ao servidor', () async {
      env.push.token = null;
      await login();
      await pumpEventQueue();
      expect(env.server.devices, isEmpty);
      expect(await env.store.read(StoreKeys.pushToken), isNull);
    });
  });
}
