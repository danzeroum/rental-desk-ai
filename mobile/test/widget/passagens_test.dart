import 'package:assistente_certo/data/models.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

void main() {
  testWidgets('abas mostram contadores e trocam a lista', (tester) async {
    await pumpLoggedIn(tester, gestor);
    expect(find.text('Abertas 2'), findsOneWidget);
    expect(find.textContaining('12 pessoas · 28/12 a 02/01'), findsOneWidget);
    expect(find.textContaining('6 pessoas · 15/01 a 20/01'), findsOneWidget);
    // Valor estimado da opção sai com o aviso do corretor (vem do banco, não da IA).
    expect(find.text(r'R$ 6.000,00 por 5 noites'), findsOneWidget);
    expect(find.text('Valor estimado, sujeito à confirmação do corretor.'), findsOneWidget);

    // Sem desfecho: assumidas e ainda sem Fechou/Perdeu/Pendente.
    await tapText(tester, 'Sem desfecho 2');
    expect(find.textContaining('Visita · CASA12'), findsOneWidget);
    expect(find.textContaining('Carnaval'), findsNothing); // já marcada como Pendente
    expect(find.textContaining('Réveillon'), findsNothing);

    await tapText(tester, 'Todas 7');
    await tester.drag(find.byType(ListView).last, const Offset(0, -3000));
    await tester.pumpAndSettle();
    expect(find.textContaining('janeiro · CASA21'), findsOneWidget);
  });

  testWidgets('corretor vê as abertas e as dele, não as dos colegas', (tester) async {
    await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Todas 5');
    await tester.drag(find.byType(ListView).last, const Offset(0, -3000));
    await tester.pumpAndSettle();
    expect(find.textContaining('Réveillon'), findsNothing); // da Juliana
    expect(find.textContaining('Carnaval'), findsNothing); // da Rita
  });

  testWidgets('assumir abre a conversa e libera a resposta', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    final id = handoffIdOf(env.server, 'conv_marina');
    await tester.tap(
      find.descendant(of: find.byKey(Key('passagem-$id')), matching: find.text('Assumir')),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('campo-mensagem')), findsOneWidget);
    expect(find.textContaining('Carlos Souza assumiu a conversa'), findsOneWidget);
    expect(env.server.handoffs[id]!.status, HandoffStatus.assumed);
  });

  testWidgets('conflito: alguém assumiu antes → aviso com o nome e lista atualizada', (
    tester,
  ) async {
    final env = await pumpLoggedIn(tester, corretor);
    final id = handoffIdOf(env.server, 'conv_marina');
    // Juliana assume pelo celular dela um instante antes.
    env.server.assume(tokenFor(env.server, corretora2), id);
    await tester.tap(
      find.descendant(of: find.byKey(Key('passagem-$id')), matching: find.text('Assumir')),
    );
    await tester.pumpAndSettle();
    expect(find.text('Juliana Lima assumiu esta passagem antes.'), findsOneWidget);
    expect(find.text('Abertas 1'), findsOneWidget);
  });

  testWidgets('tela larga: lista e conversa lado a lado', (tester) async {
    final env = await pumpLoggedIn(tester, gestor, size: desktop);
    expect(find.text('Escolha uma passagem'), findsOneWidget);
    final id = handoffIdOf(env.server, 'conv_joao');
    await tester.tap(
      find.descendant(
        of: find.byKey(Key('passagem-$id')),
        matching: find.textContaining('6 pessoas'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Escolha uma passagem'), findsNothing);
    expect(find.text('Consegue um desconto? Pago à vista.'), findsOneWidget);
    expect(find.byKey(Key('passagem-$id')), findsOneWidget); // a lista continua visível
  });

  testWidgets('nova passagem em tempo real: contador sobe e aviso com Abrir', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    expect(find.text('Abertas 2'), findsOneWidget);
    env.server.simulateNewHandoff('ten_riviera');
    await tester.pumpAndSettle();
    expect(find.text('Abertas 3'), findsOneWidget);
    expect(find.text('Nova passagem para a equipe.'), findsOneWidget);
    await tapText(tester, 'Abrir');
    expect(find.text('Olá! Quero falar com um corretor sobre a CASA12.'), findsOneWidget);
  });

  testWidgets('toque na notificação (push) abre a conversa certa', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Agenda');
    env.push.tap('conv_pedro');
    await tester.pumpAndSettle();
    expect(find.text('Ainda tem o APTO03 para hoje à tarde?'), findsOneWidget);
    // Voltar leva à lista de passagens.
    await tester.tap(find.byTooltip('Voltar'));
    await tester.pumpAndSettle();
    expect(find.text('Abertas 2'), findsOneWidget);
  });

  testWidgets('push de conversa que o corretor não pode ver mostra erro claro', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    env.push.tap('conv_lucas'); // da Juliana
    await tester.pumpAndSettle();
    expect(find.text('Esta conversa está com outra pessoa da equipe.'), findsOneWidget);
  });
}
