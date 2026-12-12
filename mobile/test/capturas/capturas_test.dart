/// Gera as capturas de tela de `docs/capturas/` (não roda na suíte normal).
///
///     CAPTURAS=1 flutter test test/capturas
library;

import 'dart:io';
import 'dart:ui' as ui;

import 'package:assistente_certo/app/app.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

final _skip = !Platform.environment.containsKey('CAPTURAS');

Future<void> _size(WidgetTester tester, Size logical) async {
  tester.view.physicalSize = logical * 2;
  tester.view.devicePixelRatio = 2;
  addTearDown(tester.view.reset);
}

Future<void> _shot(WidgetTester tester, String name) async {
  await tester.pumpAndSettle();
  final element = find.byType(AssistenteCertoApp).evaluate().single;
  await tester.runAsync(() async {
    final image = await captureImage(element);
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    final file = File('docs/capturas/$name.png')..createSync(recursive: true);
    file.writeAsBytesSync(bytes!.buffer.asUint8List());
    image.dispose();
  });
}

Future<TestEnv> _app(WidgetTester tester, Size size, [String? email]) async {
  final env = await pumpApp(tester, size: size);
  await _size(tester, size);
  await tester.pumpAndSettle();
  if (email != null) await loginAs(tester, email);
  return env;
}

void main() {
  testWidgets('01 login', (tester) async {
    await _app(tester, phone);
    await _shot(tester, '01-login');
  }, skip: _skip);

  testWidgets('02 passagens', (tester) async {
    await _app(tester, phone, gestor);
    await _shot(tester, '02-passagens');
  }, skip: _skip);

  testWidgets('03 conversa', (tester) async {
    final env = await _app(tester, phone, corretor);
    final id = handoffIdOf(env.server, 'conv_marina');
    await tester.tap(
      find.descendant(of: find.byKey(Key('passagem-$id')), matching: find.text('Assumir')),
    );
    await tester.pumpAndSettle();
    await clearSnack(tester);
    await tester.enterText(
      find.byKey(const Key('campo-mensagem')),
      'Oi Marina! Aqui é o Carlos. A CASA06 está livre nessas datas, vou te mandar a ficha.',
    );
    await tester.tap(find.byKey(const Key('enviar')));
    await tester.pumpAndSettle();
    env.server.simulateGuestMessage('conv_marina', 'Perfeito, obrigada!');
    await tester.pumpAndSettle();
    await clearSnack(tester);
    await _shot(tester, '03-conversa');
  }, skip: _skip);

  testWidgets('04 agenda', (tester) async {
    await _app(tester, phone, gestor);
    await tapText(tester, 'Agenda');
    await tapText(tester, 'Todas');
    await _shot(tester, '04-agenda');
  }, skip: _skip);

  testWidgets('05 imovel', (tester) async {
    await _app(tester, phone, gestor);
    await tapText(tester, 'Imóveis');
    await tester.tap(find.byKey(const Key('imovel-CASA06')));
    await tester.pumpAndSettle();
    await tester.drag(find.byType(Scrollable).last, const Offset(0, -420));
    await _shot(tester, '05-imovel-datas');
  }, skip: _skip);

  testWidgets('06 resultados', (tester) async {
    await _app(tester, phone, gestor);
    await tapText(tester, 'Resultados');
    await tapText(tester, '30 dias');
    await _shot(tester, '06-resultados');
  }, skip: _skip);

  testWidgets('07 mac', (tester) async {
    final env = await _app(tester, desktop, gestor);
    await goTo(tester, '/passagens?c=conv_pedro');
    expect(env.server.conversations, isNotEmpty);
    await _shot(tester, '07-mac-passagens');
  }, skip: _skip);

  testWidgets('08 somente leitura', (tester) async {
    await _app(tester, phone);
    await loginAs(tester, duasImobiliarias, tenantName: 'Imobiliária Maré Alta');
    await _shot(tester, '08-fora-de-servico');
  }, skip: _skip);

  testWidgets('09 equipe', (tester) async {
    await _app(tester, phone, gestor);
    await goTo(tester, '/mais/equipe');
    await _shot(tester, '09-equipe');
  }, skip: _skip);

  testWidgets('10 dossie', (tester) async {
    await _app(tester, const Size(1440, 900), gestor);
    await goTo(tester, '/passagens?c=conv_marina');
    await _shot(tester, '10-mac-dossie');
  }, skip: _skip);

  testWidgets('11 paleta', (tester) async {
    await _app(tester, desktop, gestor);
    await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyK);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('busca-paleta')), 'pra');
    await _shot(tester, '11-mac-paleta');
  }, skip: _skip);

  testWidgets('12 conexao e filtros', (tester) async {
    final env = await _app(tester, phone, corretor);
    await tapText(tester, 'Todas 5');
    await tester.tap(find.byKey(const Key('filtro-minhas')));
    env.server.simulateLinkDrop(env.server.conversations['conv_marina']!.tenantId);
    await _shot(tester, '12-conexao-e-filtros');
  }, skip: _skip);

  testWidgets('13 respostas rapidas', (tester) async {
    final env = await _app(tester, phone, corretor);
    env.push.tap('conv_pedro');
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('respostas-rapidas')));
    await _shot(tester, '13-respostas-rapidas');
  }, skip: _skip);

  testWidgets('14 painel demo', (tester) async {
    await _app(tester, phone, gestor);
    await goTo(tester, '/mais/demo');
    await _shot(tester, '14-painel-demo');
  }, skip: _skip);

  testWidgets('15 escudo', (tester) async {
    await _app(tester, phone, gestor);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    await _shot(tester, '15-escudo-privacidade');
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
  }, skip: _skip);
}
