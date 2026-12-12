import 'package:assistente_certo/data/models.dart';
import 'package:assistente_certo/features/agenda/agenda_screen.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

String visitOf(TestEnv env, String broker, String code) =>
    env.server.visits.values.firstWhere((v) => v.brokerId == broker && v.propertyCode == code).id;

void main() {
  testWidgets('corretor: hoje mostra só a visita dele', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Agenda');
    expect(find.byKey(Key('visita-${visitOf(env, 'usr_carlos', 'APTO03')}')), findsOneWidget);
    expect(find.textContaining('APTO09'), findsNothing); // da Juliana
    expect(find.text('Minhas'), findsNothing); // filtro só do gestor
  });

  testWidgets('endereço exato da planilha aparece para a equipe (D101)', (tester) async {
    await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Agenda');
    expect(find.byKey(const Key('endereco-visita')), findsOneWidget);
    expect(find.text('Rua Guarani, 120, ap. 32 · CEP 11680-000'), findsOneWidget);
  });

  testWidgets('próximos 7 dias inclui as visitas seguintes', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Agenda');
    await tapText(tester, 'Próximos 7 dias');
    expect(find.byKey(Key('visita-${visitOf(env, 'usr_carlos', 'CASA12')}')), findsOneWidget);
  });

  testWidgets('confirmar visita pré-agendada', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Agenda');
    final id = visitOf(env, 'usr_carlos', 'APTO03');
    expect(find.textContaining('Confirme até'), findsOneWidget);
    await tapText(tester, 'Confirmar visita');
    expect(find.text('Visita confirmada.'), findsOneWidget);
    expect(env.server.visits[id]!.status, VisitStatus.confirmed);
    expect(find.text('Confirmar visita'), findsNothing);
  });

  testWidgets('pedir outro horário cancela o pré-agendamento', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Agenda');
    final id = visitOf(env, 'usr_carlos', 'APTO03');
    await tapText(tester, 'Outro horário');
    await confirmDialog(tester, 'Pedir outro horário');
    expect(find.text('Pedido de outro horário enviado.'), findsOneWidget);
    expect(env.server.visits[id]!.status, isNot(VisitStatus.hold));
  });

  testWidgets('gestor alterna entre as minhas e as da equipe', (tester) async {
    final env = await pumpLoggedIn(tester, gestor);
    await tapText(tester, 'Agenda');
    expect(find.text('Nenhuma visita neste período'), findsOneWidget);
    await tapText(tester, 'Todas');
    expect(find.byKey(Key('visita-${visitOf(env, 'usr_juliana', 'APTO09')}')), findsOneWidget);
    expect(find.byKey(Key('visita-${visitOf(env, 'usr_carlos', 'APTO03')}')), findsOneWidget);
    expect(find.textContaining('Juliana Lima'), findsWidgets);
  });

  testWidgets('botão Conversa leva ao chat do cliente', (tester) async {
    await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Agenda');
    await tapText(tester, 'Conversa');
    expect(find.text('Ainda tem o APTO03 para hoje à tarde?'), findsOneWidget);
  });

  testWidgets('nova visita em tempo real atualiza a lista', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Agenda');
    final id = visitOf(env, 'usr_carlos', 'APTO03');
    env.server.confirmVisit(tokenFor(env.server, corretor), id);
    await tester.pumpAndSettle();
    expect(find.text('Confirmar visita'), findsNothing);
  });

  test('link do mapa usa Apple Maps no iPhone/Mac e Google Maps no resto', () {
    expect(mapsUri('Itaguá, Ubatuba', apple: true).host, 'maps.apple.com');
    final g = mapsUri('Itaguá, Ubatuba', apple: false);
    expect(g.host, 'www.google.com');
    expect(g.queryParameters['query'], 'Itaguá, Ubatuba');
  });
}
