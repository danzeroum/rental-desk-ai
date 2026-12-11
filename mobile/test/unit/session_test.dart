/// Sessão (login em passos, restauração, fim forçado) e bloqueio por PIN, sobre o servidor de
/// demonstração — sem interface.
library;

import 'package:assistente_certo/app/providers.dart';
import 'package:assistente_certo/app/realtime.dart';
import 'package:assistente_certo/core/errors.dart';
import 'package:assistente_certo/core/storage/secure_store.dart';
import 'package:assistente_certo/data/demo/demo_seed.dart';
import 'package:assistente_certo/data/demo/demo_server.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:assistente_certo/features/auth/app_lock.dart';
import 'package:assistente_certo/features/auth/auth_controller.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers.dart';

Future<void> login(ProviderContainer c, String email, {String? tenant}) async {
  final auth = c.read(authControllerProvider.notifier);
  await auth.login(email, demoPassword);
  await auth.verifyTotp(demoTotpCode);
  if (tenant != null) await auth.chooseTenant(tenant);
}

void main() {
  late TestEnv env;
  late ProviderContainer c;

  setUp(() {
    env = TestEnv();
    c = env.container();
    addTearDown(c.dispose);
  });

  test('sem refresh guardado: abre deslogado', () async {
    await c.read(authControllerProvider.notifier).restore();
    expect(c.read(authControllerProvider), isA<SignedOut>());
  });

  test('passos: senha → código → logado; registra o aparelho para push', () async {
    final auth = c.read(authControllerProvider.notifier);
    await auth.login(gestor, demoPassword);
    expect(c.read(authControllerProvider), isA<NeedsTotp>());
    await auth.verifyTotp(demoTotpCode);
    final s = c.read(authControllerProvider);
    expect(s, isA<SignedIn>());
    expect((s as SignedIn).me.role, Role.gestor);
    await Future<void>.delayed(Duration.zero);
    expect(env.server.devices.keys, contains('fake-device-token'));
    expect(await env.store.read(StoreKeys.pushToken), 'fake-device-token');
  });

  test('conta com duas imobiliárias passa pela escolha', () async {
    final auth = c.read(authControllerProvider.notifier);
    await auth.login(duasImobiliarias, demoPassword);
    await auth.verifyTotp(demoTotpCode);
    expect(c.read(authControllerProvider), isA<ChoosingTenant>());
    await auth.chooseTenant(tenantMare);
    expect(c.read(meProvider)!.tenant.name, 'Imobiliária Maré Alta');
    expect(c.read(meProvider)!.readOnly, isTrue);
  });

  test('código errado mantém no passo do código; desafio vencido volta ao login', () async {
    final auth = c.read(authControllerProvider.notifier);
    await auth.login(gestor, demoPassword);
    await expectLater(auth.verifyTotp('000000'), throwsA(isA<ApiException>()));
    expect(c.read(authControllerProvider), isA<NeedsTotp>());
    env.clock.advance(const Duration(minutes: 6));
    await expectLater(auth.verifyTotp(demoTotpCode), throwsA(isA<ApiException>()));
    expect(c.read(authControllerProvider), isA<SignedOut>());
  });

  test('restaura a sessão pelo refresh guardado (app reaberto)', () async {
    await login(c, corretor);
    final c2 = ProviderContainer(overrides: env.overrides, retry: (_, _) => null);
    addTearDown(c2.dispose);
    await c2.read(authControllerProvider.notifier).restore();
    expect((c2.read(authControllerProvider) as SignedIn).me.user.email, corretor);
  });

  test('access vencido renova sozinho (o usuário nem percebe)', () async {
    await login(c, corretor);
    env.clock.advance(const Duration(minutes: 20));
    final page = await c.read(apiProvider).handoffs(HandoffFilter.abertas);
    expect(page.items, isNotEmpty);
  });

  test('revogado pelo gestor: próxima chamada encerra a sessão no aparelho', () async {
    await login(c, corretor);
    final gestora = env.client();
    final mfa = await gestora.login(email: gestor, password: demoPassword) as MfaRequired;
    await gestora.verifyTotp(mfaToken: mfa.mfaToken, code: demoTotpCode);
    await gestora.revokeSessions('usr_carlos');
    await expectLater(c.read(apiProvider).me(), throwsA(isA<ApiException>()));
    await Future<void>.delayed(Duration.zero);
    final s = c.read(authControllerProvider);
    expect(s, isA<SignedOut>());
    expect((s as SignedOut).message, contains('encerrada'));
    expect(await env.store.read(StoreKeys.refreshToken), isNull);
  });

  test('revogação chega pelo tempo real e derruba a sessão na hora', () async {
    c.read(realtimeProvider);
    await login(c, corretor);
    final g = env.server;
    final mfa = g.login(gestor, demoPassword) as MfaRequired;
    final pair = g.verifyTotp(mfa.mfaToken, demoTotpCode) as TokenPair;
    g.removeMember(pair.accessToken, 'usr_carlos');
    await Future<void>.delayed(Duration.zero);
    await Future<void>.delayed(Duration.zero);
    expect(c.read(authControllerProvider), isA<SignedOut>());
  });

  test('suspensão chega pelo tempo real e vira somente leitura', () async {
    c.read(realtimeProvider);
    await login(c, gestor);
    expect(c.read(meProvider)!.readOnly, isFalse);
    env.server.setTenantStatus(tenantRiviera, TenantStatus.suspended);
    await Future<void>.delayed(const Duration(milliseconds: 10));
    expect(c.read(meProvider)!.readOnly, isTrue);
  });

  test('sair revoga no servidor, apaga tokens e o aparelho de push', () async {
    await login(c, gestor);
    await Future<void>.delayed(Duration.zero);
    await c.read(authControllerProvider.notifier).logout();
    expect(c.read(authControllerProvider), isA<SignedOut>());
    expect(await env.store.read(StoreKeys.refreshToken), isNull);
    expect(env.server.devices, isEmpty);
  });

  group('PIN do app', () {
    test('liga, bloqueia ao voltar depois de 1 min e desbloqueia com o PIN certo', () async {
      await login(c, gestor);
      final lock = c.read(appLockProvider.notifier);
      await lock.enable('2468');
      expect(await env.store.read(StoreKeys.pinHash), isNot('2468'));
      lock.wentToBackground(env.clock.now);
      lock.cameToForeground(env.clock.now.add(const Duration(seconds: 59)));
      expect(c.read(appLockProvider).locked, isFalse);
      lock.wentToBackground(env.clock.now);
      lock.cameToForeground(env.clock.now.add(lockAfter));
      expect(c.read(appLockProvider).locked, isTrue);
      expect(await lock.unlock('1111'), isFalse);
      expect(c.read(appLockProvider).attemptsLeft, maxPinAttempts - 1);
      expect(await lock.unlock('2468'), isTrue);
      expect(c.read(appLockProvider).locked, isFalse);
    });

    test('cinco erros encerram a sessão e apagam o PIN', () async {
      await login(c, gestor);
      final lock = c.read(appLockProvider.notifier);
      await lock.enable('2468');
      for (var i = 0; i < maxPinAttempts; i++) {
        await lock.unlock('0000');
      }
      expect(c.read(authControllerProvider), isA<SignedOut>());
      expect(c.read(appLockProvider).enabled, isFalse);
      expect(await env.store.read(StoreKeys.pinHash), isNull);
    });

    test('PIN fora do formato é recusado', () async {
      expect(() => c.read(appLockProvider.notifier).enable('12'), throwsArgumentError);
    });

    test('app reaberto com PIN começa bloqueado', () async {
      await c.read(appLockProvider.notifier).enable('2468');
      final c2 = ProviderContainer(overrides: env.overrides, retry: (_, _) => null);
      addTearDown(c2.dispose);
      await c2.read(appLockProvider.notifier).load();
      expect(c2.read(appLockProvider).locked, isTrue);
    });
  });
}
