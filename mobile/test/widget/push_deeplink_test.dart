/// Toque em notificação no app de verdade (D099): abre a conversa ou a agenda, mas nunca
/// antes do login nem com o app bloqueado por PIN.
library;

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

const pedroText = 'Ainda tem o APTO03 para hoje à tarde?';

Future<void> unlock(WidgetTester tester, String pin) async {
  await tester.enterText(find.byKey(const Key('pin')), pin);
  await tester.tap(find.byKey(const Key('desbloquear')));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('app bloqueado: a conversa só abre depois do PIN', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await enablePin(tester, '2468');
    await background(tester, env, const Duration(minutes: 5));
    expect(find.text('App bloqueado'), findsOneWidget);

    env.push.tap('conv_pedro');
    await tester.pumpAndSettle();
    expect(find.text('App bloqueado'), findsOneWidget);
    expect(find.text(pedroText), findsNothing);

    await unlock(tester, '2468');
    expect(find.text('App bloqueado'), findsNothing);
    expect(find.text(pedroText), findsOneWidget);
  });

  testWidgets('app aberto pelo toque antes do login: abre a conversa depois de entrar', (
    tester,
  ) async {
    final env = await pumpApp(tester);
    env.push.tap('conv_pedro');
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('email')), findsOneWidget);
    await loginAs(tester, corretor);
    expect(find.text(pedroText), findsOneWidget);
  });

  testWidgets('visita confirmada abre a agenda', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    env.push.tapAgenda();
    await tester.pumpAndSettle();
    expect(find.text('Agenda de visitas'), findsOneWidget);
  });

  testWidgets('sair na tela do PIN descarta o destino do toque', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await enablePin(tester, '2468');
    await background(tester, env, const Duration(minutes: 5));
    env.push.tap('conv_pedro');
    await tester.pumpAndSettle();
    await tester.tap(find.text('Sair e entrar com senha'));
    await tester.pumpAndSettle();
    await loginAs(tester, corretor);
    // O PIN é do aparelho e continua ligado: pede de novo depois do login.
    expect(find.text('App bloqueado'), findsOneWidget);
    await unlock(tester, '2468');
    expect(find.text(pedroText), findsNothing);
    expect(find.text('Passagens'), findsWidgets);
  });

  testWidgets('sair da conta apaga o aparelho no servidor e o token local', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    expect(env.server.devices.keys, ['fake-device-token']);
    await tapText(tester, 'Mais');
    await tester.tap(find.byKey(const Key('sair')));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Sair'));
    await tester.pumpAndSettle();
    expect(env.server.devices, isEmpty);
    expect(env.push.forgotten, isTrue);
  });
}
