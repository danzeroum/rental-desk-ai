import 'package:assistente_certo/core/errors.dart';
import 'package:assistente_certo/core/routing/guards.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

String? kpi(String label) =>
    (find.byKey(ValueKey('kpi-$label')).evaluate().single.widget as Text).data;

void main() {
  group('resultados', () {
    testWidgets('gestor vê a imobiliária toda e o ranking da equipe', (tester) async {
      await pumpLoggedIn(tester, gestor);
      await tapText(tester, 'Resultados');
      expect(find.byKey(const ValueKey('kpi-Contatos')), findsOneWidget);
      expect(find.byKey(const ValueKey('kpi-Abertas agora')), findsOneWidget);
      await tapText(tester, '30 dias');
      expect(find.byKey(const ValueKey('ranking-usr_juliana')), findsOneWidget);
      expect(find.byKey(const ValueKey('ranking-usr_carlos')), findsOneWidget);
      expect(kpi('Fechou'), '1');
    });

    testWidgets('corretor vê só os próprios números', (tester) async {
      await pumpLoggedIn(tester, corretor);
      await tapText(tester, 'Resultados');
      await tapText(tester, '30 dias');
      expect(find.textContaining('Seus números'), findsOneWidget);
      expect(find.byKey(const ValueKey('kpi-Contatos')), findsNothing);
      expect(find.byKey(const ValueKey('ranking-usr_juliana')), findsNothing);
      expect(find.text('Os resultados da imobiliária toda ficam com o gestor.'), findsOneWidget);
      // Carlos: 1 perdida (Bia), nenhuma fechada.
      expect(kpi('Perdeu'), '1');
    });
  });

  group('equipe', () {
    testWidgets('corretor não acessa a gestão (nem por link direto)', (tester) async {
      await pumpLoggedIn(tester, corretor);
      await tapText(tester, 'Mais');
      expect(find.byKey(const Key('ir-equipe')), findsNothing);
      await goTo(tester, Paths.equipe);
      expect(find.text('Equipe e plantão'), findsNothing);
    });

    testWidgets('convidar com validação de e-mail', (tester) async {
      final env = await pumpLoggedIn(tester, gestor);
      await goTo(tester, Paths.equipe);
      await tester.tap(find.byKey(const Key('convidar')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const Key('convite-nome')), 'Marcos Dias');
      await tester.enterText(find.byKey(const Key('convite-email')), 'marcos-sem-arroba');
      await tester.tap(find.byKey(const Key('enviar-convite')));
      await tester.pumpAndSettle();
      expect(find.text('Convidar para a equipe'), findsOneWidget); // continua aberto
      await tester.enterText(find.byKey(const Key('convite-email')), 'marcos@exemplo.com.br');
      await tester.tap(find.byKey(const Key('enviar-convite')));
      await tester.pumpAndSettle();
      expect(find.text('Convite enviado para marcos@exemplo.com.br.'), findsOneWidget);
      expect(find.text('Marcos Dias'), findsOneWidget);
      expect(env.server.users.values.where((u) => u.name == 'Marcos Dias'), hasLength(1));
    });

    testWidgets('plantão: tira a Juliana da pausa', (tester) async {
      final env = await pumpLoggedIn(tester, gestor);
      await goTo(tester, Paths.equipe);
      await tester.tap(find.byKey(const ValueKey('plantao-usr_juliana')));
      await tester.pumpAndSettle();
      final m = env.server.members.firstWhere(
        (m) => m.userId == 'usr_juliana' && m.tenantId == 'ten_riviera',
      );
      expect(m.duty, DutyStatus.online);
    });

    testWidgets('encerrar sessões derruba o app do corretor em outro aparelho', (tester) async {
      final env = await pumpLoggedIn(tester, gestor);
      var ended = false;
      final other = env.client(onSessionEnded: () => ended = true);
      final mfa = await other.login(email: corretor, password: 'demo1234') as MfaRequired;
      await other.verifyTotp(mfaToken: mfa.mfaToken, code: '123456');
      await goTo(tester, Paths.equipe);
      await tester.tap(find.byKey(const ValueKey('acoes-usr_carlos')));
      await tester.pumpAndSettle();
      await tapText(tester, 'Encerrar sessões');
      await confirmDialog(tester, 'Encerrar sessões');
      expect(find.text('Sessões de Carlos Souza encerradas.'), findsOneWidget);
      await expectLater(other.me(), throwsA(isA<ApiException>()));
      expect(ended, isTrue);
    });

    testWidgets('remover da equipe', (tester) async {
      final env = await pumpLoggedIn(tester, gestor);
      await goTo(tester, Paths.equipe);
      await tester.tap(find.byKey(const ValueKey('acoes-usr_juliana')));
      await tester.pumpAndSettle();
      await tapText(tester, 'Remover da equipe');
      await confirmDialog(tester, 'Remover');
      expect(find.byKey(const ValueKey('membro-usr_juliana')), findsNothing);
      expect(env.server.members.where((m) => m.userId == 'usr_juliana'), isEmpty);
    });
  });

  group('assistente e horário', () {
    testWidgets('pausar o assistente mostra a faixa em todas as telas e religar tira', (
      tester,
    ) async {
      await pumpLoggedIn(tester, gestor);
      await goTo(tester, Paths.assistente);
      expect(find.text('Clara está atendendo'), findsOneWidget);
      await tester.tap(find.byKey(const Key('pausar-assistente')));
      await tester.pumpAndSettle();
      await confirmDialog(tester, 'Pausar');
      expect(find.text('Clara está pausado'), findsOneWidget);
      await goTo(tester, Paths.passagens);
      expect(find.byKey(const Key('faixa-pausado')), findsOneWidget);
      await goTo(tester, Paths.assistente);
      await tester.tap(find.byKey(const Key('pausar-assistente')));
      await tester.pumpAndSettle();
      await confirmDialog(tester, 'Religar');
      await goTo(tester, Paths.passagens);
      expect(find.byKey(const Key('faixa-pausado')), findsNothing);
    });

    testWidgets('horário dos corretores: valida e salva', (tester) async {
      final env = await pumpLoggedIn(tester, gestor);
      await goTo(tester, Paths.assistente);
      await tester.scrollUntilVisible(
        find.byKey(const ValueKey('inicio-1')),
        200,
        scrollable: find.byType(Scrollable).last,
      );
      await tester.enterText(find.byKey(const ValueKey('inicio-1')), '25:00');
      await tester.scrollUntilVisible(
        find.byKey(const Key('salvar-horario')),
        300,
        scrollable: find.byType(Scrollable).last,
      );
      await tester.tap(find.byKey(const Key('salvar-horario')));
      await tester.pumpAndSettle();
      expect(find.text('Horário salvo.'), findsNothing);
      expect(find.text('Horário inválido: use HH:MM e o fim depois do início.'), findsOneWidget);
      await clearSnack(tester);
      await tester.scrollUntilVisible(
        find.byKey(const ValueKey('inicio-1')),
        -200,
        scrollable: find.byType(Scrollable).last,
      );
      await tester.enterText(find.byKey(const ValueKey('inicio-1')), '08:30');
      await tester.scrollUntilVisible(
        find.byKey(const Key('salvar-horario')),
        300,
        scrollable: find.byType(Scrollable).last,
      );
      await tester.tap(find.byKey(const Key('salvar-horario')));
      await tester.pumpAndSettle();
      expect(find.text('Horário salvo.'), findsOneWidget);
      expect(env.server.tenants['ten_riviera']!.hours[1]!.first.$1, '08:30');
    });
  });

  testWidgets('canais: saúde de cada canal com alerta do chat do site', (tester) async {
    await pumpLoggedIn(tester, gestor);
    await goTo(tester, Paths.canais);
    expect(find.byKey(const ValueKey('canal-whatsapp')), findsOneWidget);
    expect(find.byKey(const ValueKey('canal-telegram')), findsOneWidget);
    expect(find.byKey(const ValueKey('canal-web')), findsOneWidget);
    expect(find.text('Para conectar um número ou bot, use o painel web (Canais).'), findsOneWidget);
  });
}
