import 'package:assistente_certo/data/models.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

Future<TestEnv> openConversation(
  WidgetTester tester,
  String email,
  String conversationId, {
  Size size = phone,
}) async {
  final env = await pumpLoggedIn(tester, email, size: size);
  env.push.tap(conversationId);
  await tester.pumpAndSettle();
  return env;
}

Future<void> menu(WidgetTester tester, String item) async {
  await tester.tap(find.byKey(const Key('menu-conversa')));
  await tester.pumpAndSettle();
  await tapText(tester, item);
}

void main() {
  testWidgets('passagem aberta: resumo, histórico da IA e botão de assumir', (tester) async {
    await openConversation(tester, corretor, 'conv_marina');
    expect(find.text('Marina'), findsWidgets);
    expect(find.textContaining('CASA06: R\$ 6.000,00 por 5 noites'), findsOneWidget);
    expect(find.text('Assistente IA'), findsWidgets);
    expect(find.byKey(const Key('campo-mensagem')), findsNothing);
    await tester.tap(find.byKey(const Key('assumir')));
    await tester.pumpAndSettle();
    expect(find.text('Você assumiu a conversa.'), findsOneWidget);
    expect(find.byKey(const Key('campo-mensagem')), findsOneWidget);
    expect(find.textContaining('Janela do WhatsApp aberta'), findsOneWidget);
  });

  testWidgets('enviar texto: aparece na conversa e grava auditoria', (tester) async {
    final env = await openConversation(tester, corretor, 'conv_marina');
    await tester.tap(find.byKey(const Key('assumir')));
    await tester.pumpAndSettle();
    await clearSnack(tester);
    final audits = env.server.audit.length;
    await tester.enterText(find.byKey(const Key('campo-mensagem')), 'Oi Marina, aqui é o Carlos!');
    await tester.tap(find.byKey(const Key('enviar')));
    await tester.pumpAndSettle();
    expect(find.text('Oi Marina, aqui é o Carlos!'), findsOneWidget);
    expect(env.server.audit.length, greaterThan(audits));
    final conv = env.server.conversations['conv_marina']!;
    expect(conv.messages.last.text, 'Oi Marina, aqui é o Carlos!');
    expect(conv.messages.last.sender, SenderType.agent);
  });

  testWidgets('mensagem nova do cliente chega em tempo real', (tester) async {
    final env = await openConversation(tester, corretor, 'conv_pedro');
    env.server.simulateGuestMessage('conv_pedro', 'Posso levar meu cachorro?');
    await tester.pumpAndSettle();
    expect(find.text('Posso levar meu cachorro?'), findsOneWidget);
    // Já está na conversa: sem aviso redundante.
    expect(find.text('Nova mensagem de cliente.'), findsNothing);
  });

  testWidgets('mensagem de cliente em outra tela mostra aviso com Abrir', (tester) async {
    final env = await pumpLoggedIn(tester, corretor);
    await tapText(tester, 'Agenda');
    env.server.simulateGuestMessage('conv_pedro', 'Ainda está de pé?');
    await tester.pumpAndSettle();
    expect(find.text('Nova mensagem de cliente.'), findsOneWidget);
    await tapText(tester, 'Abrir');
    expect(find.text('Ainda está de pé?'), findsOneWidget);
  });

  testWidgets('janela de 24 h vencida: só template aprovado', (tester) async {
    final env = await openConversation(tester, corretor, 'conv_paula');
    expect(find.textContaining('Janela de 24 h do WhatsApp fechada'), findsOneWidget);
    expect(find.byKey(const Key('campo-mensagem')), findsNothing);
    await tester.tap(find.byKey(const Key('enviar-template')));
    await tester.pumpAndSettle();
    expect(find.text('Mensagens aprovadas'), findsOneWidget);
    await tester.tap(find.byKey(const Key('tpl-retomada_atendimento')));
    await tester.pumpAndSettle();
    expect(find.text('Template enviado.'), findsOneWidget);
    expect(
      env.server.conversations['conv_paula']!.messages.last.text,
      startsWith('Olá! Aqui é da Imobiliária Demo Riviera.'), // mesmo texto do servidor
    );
  });

  testWidgets('falha de entrega do canal aparece na bolha', (tester) async {
    await openConversation(tester, corretor, 'conv_pedro');
    await tester.enterText(find.byKey(const Key('campo-mensagem')), 'Ainda tem sim!');
    await tester.tap(find.byKey(const Key('enviar')));
    await tester.pumpAndSettle();
    expect(find.textContaining('O cliente bloqueou o bot do Telegram.'), findsOneWidget);
  });

  testWidgets('erro ao enviar: mensagem fica na caixa de saída com tentar de novo e descartar', (
    tester,
  ) async {
    final env = await openConversation(tester, corretor, 'conv_pedro');
    env.server.conversations['conv_pedro']!.failSends = false;
    env.server.setTenantStatus('ten_riviera', TenantStatus.shadow);
    await tester.enterText(find.byKey(const Key('campo-mensagem')), 'Primeira tentativa');
    await tester.tap(find.byKey(const Key('enviar')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('erro-envio')), findsOneWidget);
    expect(find.text('Primeira tentativa'), findsOneWidget);

    env.server.setTenantStatus('ten_riviera', TenantStatus.active);
    await tapText(tester, 'Tentar de novo');
    expect(find.byKey(const Key('erro-envio')), findsNothing);
    expect(find.text('Primeira tentativa'), findsOneWidget);
    expect(env.server.conversations['conv_pedro']!.messages.last.text, 'Primeira tentativa');
  });

  testWidgets('descartar remove a mensagem que falhou', (tester) async {
    final env = await openConversation(tester, corretor, 'conv_pedro');
    env.server.setTenantStatus('ten_riviera', TenantStatus.shadow);
    await tester.enterText(find.byKey(const Key('campo-mensagem')), 'Vai falhar');
    await tester.tap(find.byKey(const Key('enviar')));
    await tester.pumpAndSettle();
    await tapText(tester, 'Descartar');
    expect(find.text('Vai falhar'), findsNothing);
  });

  testWidgets('registrar desfecho Fechou encerra a passagem', (tester) async {
    final env = await openConversation(tester, corretor, 'conv_pedro');
    await menu(tester, 'Registrar desfecho');
    await tapText(tester, 'Fechou');
    await tester.tap(find.byKey(const Key('salvar-desfecho')));
    await tester.pumpAndSettle();
    expect(find.text('Desfecho registrado: Fechou.'), findsOneWidget);
    final h = env.server.handoffs[handoffIdOf(env.server, 'conv_pedro')]!;
    expect(h.outcome, Outcome.won);
    expect(h.status, HandoffStatus.closed);
  });

  testWidgets('devolver para a IA tira o silêncio do assistente', (tester) async {
    final env = await openConversation(tester, corretor, 'conv_pedro');
    await menu(tester, 'Devolver para a IA');
    expect(find.text('Devolver para a IA?'), findsOneWidget);
    await confirmDialog(tester, 'Devolver');
    expect(find.text('Conversa devolvida ao assistente.'), findsOneWidget);
    expect(env.server.conversations['conv_pedro']!.mutedUntil, isNull);
  });

  testWidgets('gestor reatribui a conversa para outra pessoa', (tester) async {
    final env = await openConversation(tester, gestor, 'conv_pedro');
    await menu(tester, 'Reatribuir');
    expect(find.text('Passar para'), findsOneWidget);
    await tester.tap(find.byKey(const Key('reatribuir-usr_juliana')));
    await tester.pumpAndSettle();
    expect(find.text('Conversa reatribuída.'), findsOneWidget);
    expect(env.server.handoffs[handoffIdOf(env.server, 'conv_pedro')]!.assumedBy, 'usr_juliana');
  });

  testWidgets('corretor não vê a opção de reatribuir', (tester) async {
    await openConversation(tester, corretor, 'conv_pedro');
    await tester.tap(find.byKey(const Key('menu-conversa')));
    await tester.pumpAndSettle();
    expect(find.text('Registrar desfecho'), findsOneWidget);
    expect(find.text('Reatribuir'), findsNothing);
  });

  testWidgets('enviar ficha: escolhe o imóvel e a ficha sai pelo template', (tester) async {
    final env = await openConversation(tester, corretor, 'conv_pedro');
    env.server.conversations['conv_pedro']!.failSends = false;
    await tester.tap(find.byTooltip('Enviar ficha de imóvel'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('busca-ficha')), 'apto');
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('ficha-APTO03')));
    await tester.pumpAndSettle();
    expect(find.text('Ficha APTO03 enviada.'), findsOneWidget);
    final last = env.server.conversations['conv_pedro']!.messages.last.text;
    expect(last, contains('APTO03'));
    expect(last, contains('Valores sujeitos à confirmação do corretor.'));
  });

  testWidgets('gestor pode responder conversa assumida por um corretor', (tester) async {
    await openConversation(tester, gestor, 'conv_pedro');
    expect(find.byKey(const Key('campo-mensagem')), findsOneWidget);
    // Contato do cliente: visível ao gestor.
    expect(find.textContaining('Telegram (sem telefone)'), findsOneWidget);
  });

  testWidgets('passagem encerrada: mostra o motivo e não deixa responder', (tester) async {
    await openConversation(tester, gestor, 'conv_lucas');
    expect(find.byKey(const Key('campo-mensagem')), findsNothing);
    expect(find.text('Passagem encerrada.'), findsOneWidget);
  });

  testWidgets('mensagem enviada pelo app do WhatsApp aparece identificada', (tester) async {
    await openConversation(tester, gestor, 'conv_lucas');
    expect(find.textContaining('pelo app do WhatsApp'), findsOneWidget);
  });

  testWidgets('imobiliária suspensa: conversa só para leitura', (tester) async {
    final env = await pumpLoggedIn(tester, duasImobiliarias, tenantName: 'Imobiliária Maré Alta');
    env.push.tap('conv_mare');
    await tester.pumpAndSettle();
    expect(
      find.text('Imobiliária fora de serviço: conversa somente para leitura.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('assumir')), findsNothing);
    expect(find.byKey(const Key('campo-mensagem')), findsNothing);
  });

  testWidgets('cliente que escreveu PARAR mostra o aviso', (tester) async {
    final env = TestEnv();
    env.server.conversations['conv_pedro']!.optedOut = true;
    await pumpLoggedIn(tester, corretor, env: env);
    env.push.tap('conv_pedro');
    await tester.pumpAndSettle();
    expect(find.textContaining('O cliente escreveu PARAR'), findsOneWidget);
  });
}
