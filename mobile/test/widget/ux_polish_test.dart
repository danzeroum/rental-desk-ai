/// Polimento de UX (PR #52): resiliência, produtividade, ergonomia, escudo de privacidade e
/// painel da demonstração.
library;

import 'package:assistente_certo/app/providers.dart';
import 'package:assistente_certo/core/config.dart';
import 'package:assistente_certo/core/routing/guards.dart';
import 'package:assistente_certo/core/widgets/common.dart';
import 'package:assistente_certo/data/demo/demo_app_api.dart';
import 'package:assistente_certo/app/router.dart';
import 'package:assistente_certo/features/auth/auth_controller.dart';
import 'package:assistente_certo/features/inbox/inbox_controllers.dart';
import 'package:assistente_certo/features/inbox/message_bubble.dart';
import 'package:assistente_certo/features/inbox/quick_replies.dart';
import 'package:assistente_certo/features/mais/demo_panel_screen.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:assistente_certo/app/app.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

Future<TestEnv> openAs(
  WidgetTester tester,
  String email,
  String conversationId, {
  TestEnv? env,
  Size size = phone,
}) async {
  final e = await pumpLoggedIn(tester, email, env: env, size: size);
  e.push.tap(conversationId);
  await tester.pumpAndSettle();
  return e;
}

/// Carlos já assumiu a conversa do Pedro (Telegram, sem janela de 24 h).
Future<TestEnv> pedro(WidgetTester tester, {Size size = phone}) async {
  final env = TestEnv();
  env.server.conversations['conv_pedro']!.failSends = false;
  return openAs(tester, corretor, 'conv_pedro', env: env, size: size);
}

/// Rola até o item (listas longas são montadas sob demanda) e toca.
Future<void> tapKey(WidgetTester tester, String key) async {
  final finder = find.byKey(Key(key));
  await tester.scrollUntilVisible(finder, 120, scrollable: find.byType(Scrollable).last);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

String tenantOf(TestEnv env, String conversationId) =>
    env.server.conversations[conversationId]!.tenantId;

int messagesIn(TestEnv env, String conversationId) =>
    env.server.conversations[conversationId]!.messages.length;

void main() {
  group('bloco 1 · resiliência', () {
    testWidgets('queda do tempo real mostra a faixa; Tentar agora reconecta e relê', (
      tester,
    ) async {
      final env = await pumpLoggedIn(tester, gestor);
      expect(find.byKey(const Key('faixa-conexao')), findsNothing);
      env.server.simulateLinkDrop(tenantOf(env, 'conv_marina'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('faixa-conexao')), findsOneWidget);
      expect(find.text('Sem conexão em tempo real. Tentando de novo…'), findsOneWidget);

      // Enquanto estava fora, chegou uma passagem: ao reconectar, a lista relê sozinha.
      env.server.simulateNewHandoff(tenantOf(env, 'conv_marina'));
      await tester.tap(find.text('Tentar agora'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('faixa-conexao')), findsNothing);
      expect(find.text('Abertas 3'), findsOneWidget);
    });

    testWidgets('esqueleto de carregamento é anunciado só como "Carregando"', (tester) async {
      await tester.pumpWidget(const MaterialApp(home: Scaffold(body: SkeletonList())));
      final handle = tester.ensureSemantics();
      expect(find.bySemanticsLabel('Carregando'), findsOneWidget);
      handle.dispose();
    });

    testWidgets('rascunho volta com a conversa e some ao sair da conta (só em memória)', (
      tester,
    ) async {
      final env = await pedro(tester);
      await tester.enterText(find.byKey(const Key('campo-mensagem')), 'Rascunho do Pedro');
      await tester.tap(find.byTooltip('Voltar'));
      await tester.pumpAndSettle();
      env.push.tap('conv_pedro');
      await tester.pumpAndSettle();
      expect(find.text('Rascunho do Pedro'), findsOneWidget);
      expect(containerOf(tester).read(draftsProvider), {'conv_pedro': 'Rascunho do Pedro'});
      // Nada foi para o armazenamento do aparelho.
      expect(env.store.values.values.any((v) => v.contains('Rascunho')), isFalse);

      await tester.tap(find.byTooltip('Voltar'));
      await tester.pumpAndSettle();
      await tapText(tester, 'Mais');
      await tester.tap(find.byKey(const Key('sair')));
      await tester.pumpAndSettle();
      await confirmDialog(tester, 'Sair');
      expect(containerOf(tester).read(draftsProvider), isEmpty);
    });

    testWidgets('a mesma notificação reabre a conversa depois de voltar à lista', (tester) async {
      final env = await pedro(tester);
      await tester.tap(find.byTooltip('Voltar'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('campo-mensagem')), findsNothing);
      env.push.tap('conv_pedro');
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('campo-mensagem')), findsOneWidget);
    });

    testWidgets('enviar limpa o rascunho', (tester) async {
      await pedro(tester);
      await tester.enterText(find.byKey(const Key('campo-mensagem')), 'Já vou te responder');
      await tester.tap(find.byKey(const Key('enviar')));
      await tester.pumpAndSettle();
      expect(containerOf(tester).read(draftsProvider), isEmpty);
    });

    testWidgets('lista vazia por filtro tem estado próprio e Limpar filtros', (tester) async {
      await pumpLoggedIn(tester, gestor);
      await tester.enterText(find.byKey(const Key('busca-passagens')), 'nada-com-isso');
      await tester.pumpAndSettle();
      expect(find.text('Nenhuma passagem com esse filtro'), findsOneWidget);
      await tester.tap(find.byKey(const Key('limpar-filtros')));
      await tester.pumpAndSettle();
      expect(find.text('Nenhuma passagem com esse filtro'), findsNothing);
      expect(find.textContaining('Marina'), findsWidgets);
    });
  });

  group('bloco 2 · produtividade', () {
    testWidgets('busca local ignora acento e maiúscula; chips de canal e Só minhas', (
      tester,
    ) async {
      await pumpLoggedIn(tester, corretor);
      await tapText(tester, 'Todas 5');
      await tester.enterText(find.byKey(const Key('busca-passagens')), 'joao');
      await tester.pumpAndSettle();
      expect(find.textContaining('João'), findsWidgets);
      expect(find.textContaining('Marina'), findsNothing);

      await tester.enterText(find.byKey(const Key('busca-passagens')), '');
      await tester.tap(find.byKey(const Key('filtro-canal-telegram')));
      await tester.pumpAndSettle();
      expect(find.textContaining('Marina'), findsNothing); // WhatsApp
      expect(find.textContaining('Pedro'), findsWidgets); // Telegram

      await tester.tap(find.byKey(const Key('filtro-canal-telegram')));
      await tester.tap(find.byKey(const Key('filtro-minhas')));
      await tester.pumpAndSettle();
      expect(find.textContaining('Marina'), findsNothing); // aberta, de ninguém
      expect(find.textContaining('Paula'), findsWidgets); // assumida pelo Carlos
    });

    testWidgets('SLA: bolinha por tempo de espera, com nível para leitor de tela', (tester) async {
      final handle = tester.ensureSemantics();
      final env = await pumpLoggedIn(tester, gestor);
      // Marina espera há 12 min (atenção); João há 45 min (urgente). O nível é dito em voz.
      expect(find.byKey(const Key('sla-atencao')), findsOneWidget);
      expect(find.byKey(const Key('sla-urgente')), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('^Prioridade: urgente')), findsOneWidget);
      env.server.simulateNewHandoff(tenantOf(env, 'conv_marina'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('sla-normal')), findsOneWidget);
      handle.dispose();
    });

    testWidgets('resposta rápida preenche o campo e não envia', (tester) async {
      final env = await pedro(tester);
      final before = messagesIn(env, 'conv_pedro');
      await tester.tap(find.byKey(const Key('respostas-rapidas')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('resposta-rapida-1')));
      await tester.pumpAndSettle();
      final field = tester.widget<TextField>(find.byKey(const Key('campo-mensagem')));
      expect(field.controller!.text, quickReplies[1].text);
      expect(messagesIn(env, 'conv_pedro'), before);
    });

    testWidgets('"/" no campo vazio abre as respostas rápidas', (tester) async {
      await pedro(tester);
      await tester.enterText(find.byKey(const Key('campo-mensagem')), '/');
      await tester.pumpAndSettle();
      expect(find.text('Respostas rápidas'), findsOneWidget);
      await tester.tap(find.byKey(const Key('resposta-rapida-0')));
      await tester.pumpAndSettle();
      final field = tester.widget<TextField>(find.byKey(const Key('campo-mensagem')));
      expect(field.controller!.text, quickReplies[0].text);
    });

    test('respostas rápidas não trazem número, valor nem data (regra 1)', () {
      for (final r in quickReplies) {
        expect(RegExp(r'\d|R\$').hasMatch(r.text), isFalse, reason: r.text);
      }
    });

    testWidgets('sem campo livre (janela fechada) não há respostas rápidas', (tester) async {
      await openAs(tester, corretor, 'conv_paula');
      expect(find.byKey(const Key('enviar-template')), findsOneWidget);
      expect(find.byKey(const Key('respostas-rapidas')), findsNothing);
    });

    testWidgets('imóvel de interesse aparece no topo da ficha', (tester) async {
      await openAs(tester, gestor, 'conv_marina');
      await tester.tap(find.byKey(const Key('assumir')));
      await tester.pumpAndSettle();
      await clearSnack(tester);
      await tester.tap(find.byTooltip('Enviar ficha de imóvel'));
      await tester.pumpAndSettle();
      expect(find.text('Do interesse do cliente'), findsOneWidget);
      expect(find.byKey(const ValueKey('interesse-CASA06')), findsOneWidget);
    });

    testWidgets('imagem em tela cheia fecha no Esc', (tester) async {
      final env = await pedro(tester);
      final m = env.server.simulateGuestImage('conv_pedro', demoGuestPhoto);
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(Key('imagem-${m.image!.id}')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('visualizador-imagem')), findsOneWidget);
      expect(find.byType(InteractiveViewer), findsOneWidget);
      await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('visualizador-imagem')), findsNothing);
    });

    testWidgets('Ir para o fim aparece ao rolar para cima e volta ao fim', (tester) async {
      final env = await pedro(tester);
      for (var i = 0; i < 40; i++) {
        env.server.simulateGuestMessage('conv_pedro', 'Mensagem de teste');
      }
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('ir-para-o-fim')), findsNothing);
      await tester.drag(find.byType(ListView).last, const Offset(0, 1500));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('ir-para-o-fim')), findsOneWidget);
      await tester.tap(find.byKey(const Key('ir-para-o-fim')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('ir-para-o-fim')), findsNothing);
    });

    testWidgets('separadores de data seguem na linha do tempo', (tester) async {
      await pedro(tester);
      expect(find.byType(DayDivider), findsWidgets);
    });
  });

  group('bloco 3 · ergonomia', () {
    testWidgets('teclado físico: Enter envia; Shift+Enter não envia', (tester) async {
      final env = await pedro(tester);
      final before = messagesIn(env, 'conv_pedro');
      await tester.tap(find.byKey(const Key('campo-mensagem')));
      await tester.enterText(find.byKey(const Key('campo-mensagem')), 'Linha um');
      await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
      await tester.pumpAndSettle();
      expect(messagesIn(env, 'conv_pedro'), before);

      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(messagesIn(env, 'conv_pedro'), before + 1);
      expect(env.server.conversations['conv_pedro']!.messages.last.text, 'Linha um');
    });

    testWidgets('dossiê do atendimento: terceiro painel a partir de 1200 px, recolhível', (
      tester,
    ) async {
      final env = await pumpLoggedIn(tester, gestor, size: desktop);
      await goTo(tester, Paths.passagensCom('conv_marina'));
      expect(find.byKey(const Key('dossie')), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('dossie')),
          matching: find.text(
            'CASA06 · '
            '${env.server.properties.firstWhere((p) => p.code == 'CASA06').title}',
          ),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('dossie')),
          matching: find.text('Valor estimado, sujeito à confirmação do corretor.'),
        ),
        findsOneWidget,
      );
      await tester.tap(find.byKey(const Key('alternar-dossie')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('dossie')), findsNothing);
      await tester.tap(find.byKey(const Key('alternar-dossie')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('dossie')), findsOneWidget);
    });

    testWidgets('abaixo de 1200 px não há dossiê', (tester) async {
      await pumpLoggedIn(tester, gestor, size: const Size(1024, 800));
      await goTo(tester, Paths.passagensCom('conv_marina'));
      expect(find.byKey(const Key('dossie')), findsNothing);
      expect(find.byKey(const Key('alternar-dossie')), findsNothing);
    });

    testWidgets('Ctrl+K abre a paleta; Enter abre o primeiro resultado; Esc fecha', (tester) async {
      await pumpLoggedIn(tester, gestor, size: desktop);
      Future<void> ctrlK() async {
        await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
        await tester.sendKeyEvent(LogicalKeyboardKey.keyK);
        await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
        await tester.pumpAndSettle();
      }

      await ctrlK();
      expect(find.byKey(const Key('paleta')), findsOneWidget);
      await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('paleta')), findsNothing);

      await ctrlK();
      await tester.enterText(find.byKey(const Key('busca-paleta')), 'agenda');
      await tester.testTextInput.receiveAction(TextInputAction.go);
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('paleta')), findsNothing);
      expect(
        containerOf(tester).read(routerProvider).routerDelegate.currentConfiguration.uri.path,
        Paths.agenda,
      );

      await ctrlK();
      await tester.enterText(find.byKey(const Key('busca-paleta')), 'marina');
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('paleta-conversa:conv_marina')));
      await tester.pumpAndSettle();
      expect(
        containerOf(tester).read(routerProvider).routerDelegate.currentConfiguration.uri.toString(),
        Paths.passagensCom('conv_marina'),
      );
    });
  });

  group('bloco 4 · escudo de privacidade e acessibilidade', () {
    testWidgets('fora do primeiro plano a tela vira capa opaca; ao voltar, some', (tester) async {
      await pumpLoggedIn(tester, gestor);
      for (final s in [AppLifecycleState.inactive, AppLifecycleState.hidden]) {
        tester.binding.handleAppLifecycleStateChanged(s);
        await tester.pump();
        expect(find.byKey(const Key('escudo-privacidade')), findsOneWidget, reason: '$s');
      }
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      expect(find.byType(PrivacyShield), findsOneWidget);
      for (final s in [AppLifecycleState.hidden, AppLifecycleState.inactive]) {
        tester.binding.handleAppLifecycleStateChanged(s);
      }
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(find.byType(PrivacyShield), findsNothing);
    });

    testWidgets('com PIN: o escudo sai e o PIN continua pedindo ao voltar (DM-008)', (
      tester,
    ) async {
      final env = await pumpLoggedIn(tester, corretor);
      await enablePin(tester, '1234');
      await background(tester, env, const Duration(minutes: 2));
      expect(find.byType(PrivacyShield), findsNothing);
      expect(find.byKey(const Key('pin')), findsOneWidget);
    });

    for (final (name, size) in [('celular 360×640', const Size(360, 640)), ('Mac', desktop)]) {
      testWidgets('texto a 1,35× sem estouro: Passagens e Conversa ($name)', (tester) async {
        tester.platformDispatcher.textScaleFactorTestValue = 1.35;
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        final env = TestEnv();
        env.server.conversations['conv_pedro']!.failSends = false;
        await openAs(tester, corretor, 'conv_pedro', env: env, size: size);
        expect(tester.takeException(), isNull);
        await tester.enterText(find.byKey(const Key('campo-mensagem')), 'Teste');
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        if (size == desktop) return;
        await tester.tap(find.byTooltip('Voltar'));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.byKey(const Key('busca-passagens')), findsOneWidget);
      });
    }

    testWidgets('Passagens: alvos de 48 dp e botões com nome', (tester) async {
      final handle = tester.ensureSemantics();
      await pumpLoggedIn(tester, corretor);
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
      handle.dispose();
    });

    testWidgets('conversa: alvos de 48 dp e botões com nome', (tester) async {
      final handle = tester.ensureSemantics();
      await pedro(tester);
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
      handle.dispose();
    });
  });

  group('bloco 5 · painel da demonstração', () {
    testWidgets('no modo demonstração: trocar de pessoa e disparar cenários', (tester) async {
      final env = await pumpLoggedIn(tester, gestor);
      await tapText(tester, 'Mais');
      await tester.ensureVisible(find.byKey(const Key('ir-demo')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('ir-demo')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('painel-demo')), findsOneWidget);

      await tapKey(tester, 'simular-passagem');
      expect(find.descendant(of: find.byType(Badge), matching: find.text('3')), findsOneWidget);
      await clearSnack(tester);

      await tapKey(tester, 'simular-queda');
      expect(find.byKey(const Key('faixa-conexao')), findsOneWidget);
      await tester.tap(find.text('Tentar agora'));
      await tester.pumpAndSettle();
      await clearSnack(tester);

      await tapKey(tester, 'simular-suspensao');
      expect(find.byKey(const Key('faixa-fora-de-servico')), findsOneWidget);
      await tapKey(tester, 'simular-suspensao');
      expect(find.byKey(const Key('faixa-fora-de-servico')), findsNothing);

      final before = messagesIn(env, 'conv_rafael');
      await tapKey(tester, 'simular-mensagem');
      expect(messagesIn(env, 'conv_rafael'), before + 1); // a que a Rita atende
      await clearSnack(tester);
      await tapKey(tester, 'simular-foto');
      expect(env.server.conversations['conv_rafael']!.messages.last.kind, 'image');
      await clearSnack(tester);

      await tapKey(tester, 'persona-carlos');
      expect(containerOf(tester).read(meProvider)?.user.name, 'Carlos Souza');
      expect(find.text('Passagens'), findsWidgets);
    });

    testWidgets('em produção (com API_BASE_URL) o painel não aparece nem abre', (tester) async {
      final env = TestEnv();
      await setSize(tester, phone);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            secureStoreProvider.overrideWithValue(env.store),
            clockProvider.overrideWithValue(env.clock.call),
            demoServerProvider.overrideWithValue(env.server),
            pushServiceProvider.overrideWithValue(env.push),
            photoPickerProvider.overrideWithValue(env.picker),
            configProvider.overrideWithValue(
              const AppConfig(apiBaseUrl: 'https://app.exemplo.test', demoMode: false),
            ),
            // Mesmo servidor em memória por trás, para entrar sem rede; o app se vê em produção.
            apiProvider.overrideWith(
              (ref) => DemoAppApi(
                server: env.server,
                tokens: ref.watch(tokenStoreProvider),
                onSessionEnded: ref.watch(sessionBusProvider).end,
              ),
            ),
          ],
          retry: (_, _) => null,
          child: const AssistenteCertoApp(),
        ),
      );
      await tester.pumpAndSettle();
      await loginAs(tester, gestor);
      await tapText(tester, 'Mais');
      await tester.drag(find.byType(Scrollable).last, const Offset(0, -800));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('ir-demo')), findsNothing);
      expect(find.text('Painel da demonstração'), findsNothing);

      await goTo(tester, Paths.demo);
      expect(find.byKey(const Key('painel-demo')), findsNothing);
      expect(
        containerOf(tester).read(routerProvider).routerDelegate.currentConfiguration.uri.path,
        isNot(Paths.demo),
      );
    });
  });
}
