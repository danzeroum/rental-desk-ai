import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

Future<TestEnv> openProperty(WidgetTester tester, String email, String code,
    {TestEnv? env}) async {
  final e = await pumpLoggedIn(tester, email, env: env);
  await tapText(tester, 'Imóveis');
  await tester.enterText(find.byKey(const Key('busca-imovel')), code);
  await tester.pumpAndSettle(const Duration(milliseconds: 500));
  await tester.tap(find.byKey(Key('imovel-$code')));
  await tester.pumpAndSettle();
  return e;
}

Future<void> scrollTo(WidgetTester tester, Finder f) async {
  await tester.scrollUntilVisible(f, 300, scrollable: find.byType(Scrollable).last);
  await tester.pumpAndSettle();
}

Finder day(String label) =>
    find.byWidgetPredicate((w) => w is Semantics && w.properties.label == label);

void main() {
  testWidgets('busca por código, nome ou bairro (sem acento)', (tester) async {
    await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Imóveis');
    expect(find.byKey(const Key('imovel-CASA06')), findsOneWidget);
    await tester.enterText(find.byKey(const Key('busca-imovel')), 'itagua');
    await tester.pumpAndSettle(const Duration(milliseconds: 500));
    expect(find.byKey(const Key('imovel-APTO03')), findsOneWidget);
    expect(find.byKey(const Key('imovel-CASA06')), findsNothing);
    await tester.enterText(find.byKey(const Key('busca-imovel')), 'zzz');
    await tester.pumpAndSettle(const Duration(milliseconds: 500));
    expect(find.text('Nenhum imóvel encontrado'), findsOneWidget);
  });

  testWidgets('filtro de quartos', (tester) async {
    await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Imóveis');
    await tapText(tester, 'Quartos');
    await tapText(tester, '4 ou mais');
    expect(find.text('4+ quartos'), findsOneWidget);
    expect(find.byKey(const Key('imovel-CASA06')), findsOneWidget);
    expect(find.byKey(const Key('imovel-RIVI1087')), findsOneWidget);
    expect(find.byKey(const Key('imovel-APTO03')), findsNothing);
  });

  testWidgets('ficha: dados da planilha com aviso de confirmação', (tester) async {
    await openProperty(tester, corretor, 'CASA06');
    expect(find.textContaining('Casa com piscina na Praia Grande'), findsWidgets);
    expect(find.textContaining(r'R$ 1.200,00'), findsWidgets);
    expect(find.text('Valores sujeitos à confirmação do corretor.'), findsOneWidget);
  });

  testWidgets('calendário: dias bloqueados, navegação de mês e origem do bloqueio',
      (tester) async {
    await openProperty(tester, corretor, 'CASA06');
    await scrollTo(tester, find.byKey(const Key('mes')));
    expect(find.text('dezembro de 2026'), findsOneWidget);
    // Bloqueio da planilha: 21/12 a 25/12 (saída livre).
    expect(day('21, bloqueado'), findsOneWidget);
    expect(day('25, livre'), findsOneWidget);
    expect(day('20, livre'), findsOneWidget);
    expect(find.textContaining('Planilha'), findsWidgets);
    await tester.tap(find.byTooltip('Próximo mês'));
    await tester.pumpAndSettle();
    expect(find.text('janeiro de 2027'), findsOneWidget);
    // Corretor não bloqueia.
    await scrollTo(tester, find.text('Para bloquear datas, fale com o gestor.'));
    expect(find.byKey(const Key('bloquear-datas')), findsNothing);
  });

  testWidgets('gestor bloqueia datas, vê erro de período inválido e remove o bloqueio',
      (tester) async {
    final env = await openProperty(tester, gestor, 'CASA12');
    await scrollTo(tester, find.byKey(const Key('bloquear-datas')));
    await tester.tap(find.byKey(const Key('bloquear-datas')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('bloqueio-entrada')), '20/12/2026');
    await tester.enterText(find.byKey(const Key('bloqueio-saida')), '18/12/2026');
    await tester.tap(find.byKey(const Key('confirmar-bloqueio')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('erro-bloqueio')), findsOneWidget);
    await tester.enterText(find.byKey(const Key('bloqueio-saida')), '23/12/2026');
    await tester.tap(find.byKey(const Key('confirmar-bloqueio')));
    await tester.pumpAndSettle();
    expect(find.text('Datas bloqueadas.'), findsOneWidget);
    final block = env.server.blocks.values.firstWhere((b) => b.code == 'CASA12');
    expect((block.start, block.end), (DateTime.utc(2026, 12, 20), DateTime.utc(2026, 12, 23)));

    await scrollTo(tester, find.byTooltip('Remover bloqueio'));
    await tester.tap(find.byTooltip('Remover bloqueio'));
    await tester.pumpAndSettle();
    await confirmDialog(tester, 'Remover');
    expect(find.text('Bloqueio removido.'), findsOneWidget);
    expect(env.server.blocks.values.where((b) => b.code == 'CASA12'), isEmpty);
  });

  testWidgets('bloqueio sobre datas já ocupadas é recusado com mensagem clara', (tester) async {
    await openProperty(tester, gestor, 'APTO03');
    await scrollTo(tester, find.byKey(const Key('bloquear-datas')));
    await tester.tap(find.byKey(const Key('bloquear-datas')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('bloqueio-entrada')), '15/12/2026');
    await tester.enterText(find.byKey(const Key('bloqueio-saida')), '16/12/2026');
    await tester.tap(find.byKey(const Key('confirmar-bloqueio')));
    await tester.pumpAndSettle();
    expect(find.textContaining('bloque'), findsWidgets);
    expect(find.text('Datas bloqueadas.'), findsNothing);
  });

  testWidgets('datas sem conferência há mais de 24 h: aviso e gestor confirma', (tester) async {
    final env = TestEnv();
    env.clock.advance(const Duration(hours: 22)); // seed conferiu há 3 h → agora 25 h
    await openProperty(tester, gestor, 'CASA06', env: env);
    await scrollTo(tester, find.text('Datas conferidas'));
    expect(find.textContaining('Datas não conferidas há mais de 24 h'), findsOneWidget);
    await tapText(tester, 'Datas conferidas');
    expect(find.text('Datas marcadas como conferidas.'), findsOneWidget);
    expect(find.textContaining('Datas não conferidas'), findsNothing);
  });

  testWidgets('enviar ficha a partir do imóvel para uma conversa assumida', (tester) async {
    final env = await openProperty(tester, corretor, 'CASA21');
    env.server.conversations['conv_pedro']!.failSends = false;
    await tester.tap(find.byKey(const Key('enviar-ficha')));
    await tester.pumpAndSettle();
    expect(find.text('Enviar para qual conversa?'), findsOneWidget);
    await tester.tap(find.byKey(Key('destino-${handoffIdOf(env.server, 'conv_pedro')}')));
    await tester.pumpAndSettle();
    expect(find.text('Ficha enviada para Pedro.'), findsOneWidget);
    expect(env.server.conversations['conv_pedro']!.messages.last.text, contains('CASA21'));
  });
}
