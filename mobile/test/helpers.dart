/// Utilitários dos testes: app completo sobre o servidor de demonstração, relógio fixo,
/// armazenamento em memória e push falso. Nada sai para a rede.
library;

import 'dart:convert';
import 'dart:typed_data';

import 'package:assistente_certo/app/app.dart';
import 'package:assistente_certo/app/providers.dart';
import 'package:assistente_certo/app/router.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:assistente_certo/core/config.dart';
import 'package:assistente_certo/core/photo_picker.dart';
import 'package:assistente_certo/core/push.dart';
import 'package:assistente_certo/core/storage/secure_store.dart';
import 'package:assistente_certo/data/demo/demo_app_api.dart';
import 'package:assistente_certo/data/demo/demo_seed.dart';
import 'package:assistente_certo/data/demo/demo_server.dart';
import 'package:assistente_certo/data/http_app_api.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show Override;
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

/// 11/12/2026 12:00 em São Paulo (15:00 UTC), uma sexta-feira.
final fixedNow = DateTime.utc(2026, 12, 11, 15);

/// Relógio que o teste pode adiantar.
class TestClock {
  TestClock([DateTime? start]) : now = start ?? fixedNow;
  DateTime now;
  DateTime call() => now;
  void advance(Duration d) => now = now.add(d);
}

/// PNG 1×1 válido (magic bytes certos) para os testes de imagem.
final tinyPng = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
);

/// Seletor de fotos falso: devolve [next] (ou `null` = desistiu) e conta as chamadas.
class FakePhotoPicker implements PhotoPicker {
  Uint8List? next;
  @override
  bool hasCamera = false;
  final sources = <PhotoSource>[];

  @override
  Future<Uint8List?> pick(PhotoSource source) async {
    sources.add(source);
    return next;
  }
}

const phone = Size(390, 844);
const desktop = Size(1366, 900);

class TestEnv {
  TestEnv({TestClock? clock})
    : clock = clock ?? TestClock(),
      store = MemorySecureStore(),
      push = FakePushService(),
      picker = FakePhotoPicker() {
    server = DemoServer(clock: this.clock.call);
  }

  final TestClock clock;
  final MemorySecureStore store;
  final FakePushService push;
  final FakePhotoPicker picker;
  late final DemoServer server;

  List<Override> get overrides => [
    configProvider.overrideWithValue(const AppConfig(apiBaseUrl: '', demoMode: true)),
    secureStoreProvider.overrideWithValue(store),
    clockProvider.overrideWithValue(clock.call),
    demoServerProvider.overrideWithValue(server),
    demoLatencyProvider.overrideWithValue(Duration.zero),
    pushServiceProvider.overrideWithValue(push),
    photoPickerProvider.overrideWithValue(picker),
  ];

  ProviderContainer container() => ProviderContainer(overrides: overrides, retry: (_, _) => null);

  /// Cliente "de outro aparelho" no mesmo servidor (ex.: corretor sendo revogado).
  DemoAppApi client({void Function()? onSessionEnded}) => DemoAppApi(
    server: server,
    tokens: TokenStore(MemorySecureStore()),
    onSessionEnded: onSessionEnded,
  );
}

Future<void> setSize(WidgetTester tester, Size size) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

Future<TestEnv> pumpApp(WidgetTester tester, {TestEnv? env, Size size = phone}) async {
  final e = env ?? TestEnv();
  await setSize(tester, size);
  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(), // cada chamada é uma abertura nova do app
      overrides: e.overrides,
      retry: (_, _) => null,
      child: const AssistenteCertoApp(),
    ),
  );
  await tester.pumpAndSettle();
  return e;
}

/// Entra pela tela de login (senha → código → imobiliária, se houver escolha).
Future<void> loginAs(WidgetTester tester, String email, {String? tenantName}) async {
  await tester.enterText(find.byKey(const Key('email')), email);
  await tester.enterText(find.byKey(const Key('senha')), demoPassword);
  await tester.tap(find.byKey(const Key('entrar')));
  await tester.pumpAndSettle();
  await tester.enterText(find.byKey(const Key('codigo')), demoTotpCode);
  await tester.tap(find.byKey(const Key('confirmar-codigo')));
  await tester.pumpAndSettle();
  if (tenantName != null) {
    await tester.tap(find.text(tenantName));
    await tester.pumpAndSettle();
  }
}

Future<TestEnv> pumpLoggedIn(
  WidgetTester tester,
  String email, {
  TestEnv? env,
  Size size = phone,
  String? tenantName,
}) async {
  final e = await pumpApp(tester, env: env, size: size);
  await loginAs(tester, email, tenantName: tenantName);
  return e;
}

/// Espera o aviso (SnackBar) de confirmação ou de erro sumir.
Future<void> clearSnack(WidgetTester tester) async {
  await tester.pump(const Duration(seconds: 5));
  await tester.pumpAndSettle();
}

/// Botão principal de um diálogo de confirmação.
Future<void> confirmDialog(WidgetTester tester, String label) async {
  await tester.tap(find.widgetWithText(FilledButton, label));
  await tester.pumpAndSettle();
}

Future<void> tapText(WidgetTester tester, String text) async {
  await tester.tap(find.text(text).first);
  await tester.pumpAndSettle();
}

/// Contas da demonstração, para os testes lerem melhor.
const gestor = DemoAccounts.gestor;
const corretor = DemoAccounts.corretor;
const corretora2 = DemoAccounts.corretora2;
const duasImobiliarias = DemoAccounts.duasImobiliarias;
const suspensa = DemoAccounts.suspensa;
const operador = DemoAccounts.operador;

ProviderContainer containerOf(WidgetTester tester) =>
    ProviderScope.containerOf(tester.element(find.byType(AssistenteCertoApp)));

/// Navega como um deep link (ex.: notificação, atalho).
Future<void> goTo(WidgetTester tester, String location) async {
  containerOf(tester).read(routerProvider).go(location);
  await tester.pumpAndSettle();
}

/// Access token atual de alguém (para agir "de outro aparelho" direto no servidor).
String tokenFor(DemoServer server, String email, {String? tenantId}) {
  final mfa = server.login(email, demoPassword) as MfaRequired;
  final step = server.verifyTotp(mfa.mfaToken, demoTotpCode);
  if (step is TokenPair) return step.accessToken;
  final choice = step as TenantChoiceRequired;
  return server.chooseTenant(choice.choiceToken, tenantId ?? choice.tenants.first.id).accessToken;
}

String handoffIdOf(DemoServer server, String conversationId) =>
    server.handoffs.values.firstWhere((h) => h.conversationId == conversationId).id;

/// Liga o PIN pela tela Mais → Segurança.
Future<void> enablePin(WidgetTester tester, String pin) async {
  await tapText(tester, 'Mais');
  await tester.tap(find.byKey(const Key('ir-seguranca')));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('pin-ativo')));
  await tester.pumpAndSettle();
  await tester.enterText(find.byKey(const Key('novo-pin')), pin);
  await tester.enterText(find.byKey(const Key('repetir-pin')), pin);
  await tester.tap(find.byKey(const Key('salvar-pin')));
  await tester.pumpAndSettle();
}

/// App vai para segundo plano, o tempo passa e ele volta.
Future<void> background(WidgetTester tester, TestEnv env, Duration away) async {
  for (final s in [AppLifecycleState.inactive, AppLifecycleState.hidden]) {
    tester.binding.handleAppLifecycleStateChanged(s);
  }
  env.clock.advance(away);
  for (final s in [AppLifecycleState.inactive, AppLifecycleState.resumed]) {
    tester.binding.handleAppLifecycleStateChanged(s);
  }
  await tester.pumpAndSettle();
}
