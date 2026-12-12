import 'package:assistente_certo/core/storage/secure_store.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

void main() {
  testWidgets('minha disponibilidade: pausa e volta', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Mais');
    expect(find.text('Minha disponibilidade: Disponível'), findsOneWidget);
    await tester.tap(find.byKey(const Key('minha-disponibilidade')));
    await tester.pumpAndSettle();
    expect(find.text('Minha disponibilidade: Em pausa'), findsOneWidget);
    expect(env.server.members.firstWhere((m) => m.userId == 'usr_carlos').duty, DutyStatus.pausa);
  });

  testWidgets('corretor não vê atalhos de gestão; os cenários ficam só no painel da demo', (
    tester,
  ) async {
    await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Mais');
    expect(find.byKey(const Key('ir-equipe')), findsNothing);
    expect(find.byKey(const Key('simular-passagem')), findsNothing);
    expect(find.text('Corretor · Imobiliária Demo Riviera'), findsOneWidget);
    // Modo demonstração: a entrada do painel aparece para qualquer pessoa (DM-009); em
    // produção ela não existe (ux_polish_test).
    await tester.ensureVisible(find.byKey(const Key('ir-demo')));
    expect(find.byKey(const Key('ir-demo')), findsOneWidget);
  });

  group('PIN', () {
    testWidgets('validação: formato e repetição', (tester) async {
      await pumpLoggedIn(tester, corretor);
      await tapText(tester, 'Mais');
      await tester.tap(find.byKey(const Key('ir-seguranca')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('pin-ativo')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const Key('novo-pin')), '12');
      await tester.enterText(find.byKey(const Key('repetir-pin')), '12');
      await tester.tap(find.byKey(const Key('salvar-pin')));
      await tester.pumpAndSettle();
      expect(find.text('O PIN precisa ter de 4 a 6 números.'), findsOneWidget);
      await tester.enterText(find.byKey(const Key('novo-pin')), '2468');
      await tester.enterText(find.byKey(const Key('repetir-pin')), '2469');
      await tester.tap(find.byKey(const Key('salvar-pin')));
      await tester.pumpAndSettle();
      expect(find.text('Os dois PINs não são iguais.'), findsOneWidget);
    });

    testWidgets('PIN guardado só como hash, pede ao voltar depois de 1 minuto', (tester) async {
      final env = await pumpLoggedIn(tester, corretor);
      await enablePin(tester, '2468');
      expect(find.text('PIN ligado.'), findsOneWidget);
      expect(await env.store.read(StoreKeys.pinHash), isNot(contains('2468')));

      await background(tester, env, const Duration(seconds: 30));
      expect(find.byKey(const Key('pin')), findsNothing); // pouco tempo: não bloqueia

      await background(tester, env, const Duration(minutes: 2));
      expect(find.text('App bloqueado'), findsOneWidget);
      await tester.enterText(find.byKey(const Key('pin')), '1111');
      await tester.tap(find.byKey(const Key('desbloquear')));
      await tester.pumpAndSettle();
      expect(find.text('PIN incorreto. Restam 4 tentativas.'), findsOneWidget);
      await tester.enterText(find.byKey(const Key('pin')), '2468');
      await tester.tap(find.byKey(const Key('desbloquear')));
      await tester.pumpAndSettle();
      expect(find.text('App bloqueado'), findsNothing);
      expect(find.text('Segurança do app'), findsWidgets); // volta onde estava
    });

    testWidgets('reabrir o app com PIN ligado pede o PIN', (tester) async {
      final env = await pumpLoggedIn(tester, corretor);
      await enablePin(tester, '2468');
      await pumpApp(tester, env: env);
      expect(find.text('App bloqueado'), findsOneWidget);
    });

    testWidgets('cinco erros encerram a sessão e apagam o PIN', (tester) async {
      final env = await pumpLoggedIn(tester, corretor);
      await enablePin(tester, '2468');
      await background(tester, env, const Duration(minutes: 5));
      for (var i = 0; i < 5; i++) {
        await tester.enterText(find.byKey(const Key('pin')), '0000');
        await tester.tap(find.byKey(const Key('desbloquear')));
        await tester.pumpAndSettle();
      }
      expect(find.byKey(const Key('email')), findsOneWidget);
      expect(await env.store.read(StoreKeys.pinHash), isNull);
      expect(await env.store.read(StoreKeys.refreshToken), isNull);
    });

    testWidgets('desligar o PIN', (tester) async {
      final env = await pumpLoggedIn(tester, corretor);
      await enablePin(tester, '2468');
      await clearSnack(tester);
      await tester.tap(find.byKey(const Key('pin-ativo')));
      await tester.pumpAndSettle();
      expect(find.text('PIN desligado.'), findsOneWidget);
      await background(tester, env, const Duration(minutes: 5));
      expect(find.text('App bloqueado'), findsNothing);
    });
  });
}
