import 'package:assistente_certo/data/demo/demo_seed.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

void main() {
  group('login', () {
    testWidgets('campos vazios e senha errada mostram mensagem clara', (tester) async {
      await pumpApp(tester);
      await tester.tap(find.byKey(const Key('entrar')));
      await tester.pumpAndSettle();
      expect(find.text('Informe e-mail e senha.'), findsOneWidget);
      await tester.enterText(find.byKey(const Key('email')), gestor);
      await tester.enterText(find.byKey(const Key('senha')), 'errada');
      await tester.tap(find.byKey(const Key('entrar')));
      await tester.pumpAndSettle();
      expect(find.text('E-mail ou senha incorretos.'), findsOneWidget);
    });

    testWidgets('operador do suporte é orientado a usar o painel web', (tester) async {
      await pumpApp(tester);
      await tester.enterText(find.byKey(const Key('email')), operador);
      await tester.enterText(find.byKey(const Key('senha')), 'demo1234');
      await tester.tap(find.byKey(const Key('entrar')));
      await tester.pumpAndSettle();
      expect(find.textContaining('O suporte usa o painel web'), findsOneWidget);
    });

    testWidgets('código: formato, código errado e voltar', (tester) async {
      await pumpApp(tester);
      await tester.tap(find.byKey(const Key('demo-gestor')));
      await tester.tap(find.byKey(const Key('entrar')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const Key('codigo')), '123');
      await tester.tap(find.byKey(const Key('confirmar-codigo')));
      await tester.pumpAndSettle();
      expect(find.text('Digite os 6 números do autenticador.'), findsOneWidget);
      await tester.enterText(find.byKey(const Key('codigo')), '000000');
      await tester.tap(find.byKey(const Key('confirmar-codigo')));
      await tester.pumpAndSettle();
      expect(find.text('Código do autenticador incorreto.'), findsOneWidget);
      await tapText(tester, 'Voltar');
      expect(find.byKey(const Key('email')), findsOneWidget);
    });

    testWidgets('duas imobiliárias: escolhe a suspensa e cai no modo somente leitura', (
      tester,
    ) async {
      await pumpLoggedIn(tester, duasImobiliarias, tenantName: 'Imobiliária Maré Alta');
      expect(find.byKey(const Key('faixa-fora-de-servico')), findsOneWidget);
      expect(find.text('Assumir'), findsNothing);
    });

    testWidgets('sessão continua ao reabrir o app e termina ao sair', (tester) async {
      final env = await pumpLoggedIn(tester, corretor);
      await pumpApp(tester, env: env); // "reabre" com o mesmo armazenamento
      expect(find.text('Passagens'), findsWidgets);
      await tapText(tester, 'Mais');
      await tester.tap(find.byKey(const Key('sair')));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Sair'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('email')), findsOneWidget);
    });
  });

  group('casca adaptativa', () {
    testWidgets('celular: barra inferior com contador de passagens abertas', (tester) async {
      await pumpLoggedIn(tester, gestor);
      expect(find.byType(NavigationBar), findsOneWidget);
      expect(find.byType(NavigationRail), findsNothing);
      expect(find.descendant(of: find.byType(Badge), matching: find.text('2')), findsOneWidget);
    });

    testWidgets('tela larga (Mac/iPad): trilho lateral com o nome da imobiliária', (tester) async {
      await pumpLoggedIn(tester, gestor, size: desktop);
      expect(find.byType(NavigationRail), findsOneWidget);
      expect(find.byType(NavigationBar), findsNothing);
      expect(find.text('Imobiliária Demo Riviera'), findsOneWidget);
    });

    testWidgets('navega pelas cinco áreas', (tester) async {
      await pumpLoggedIn(tester, gestor);
      for (final (tab, title) in [
        ('Agenda', 'Agenda de visitas'),
        ('Imóveis', 'Imóveis'),
        ('Resultados', 'Resultados'),
        ('Mais', 'Mais'),
        ('Passagens', 'Passagens'),
      ]) {
        await tester.tap(find.descendant(of: find.byType(NavigationBar), matching: find.text(tab)));
        await tester.pumpAndSettle();
        expect(
          find.descendant(of: find.byType(AppBar), matching: find.text(title)),
          findsOneWidget,
        );
      }
    });

    testWidgets('gestor vê Gestão em Mais; corretor não', (tester) async {
      await pumpLoggedIn(tester, gestor);
      await tapText(tester, 'Mais');
      expect(find.byKey(const Key('ir-equipe')), findsOneWidget);
      expect(find.byKey(const Key('ir-assistente')), findsOneWidget);
      expect(find.byKey(const Key('ir-canais')), findsOneWidget);
    });

    testWidgets('corretor: sem Gestão e redirecionado se abrir a rota direto', (tester) async {
      await pumpLoggedIn(tester, corretor);
      await tapText(tester, 'Mais');
      expect(find.byKey(const Key('ir-equipe')), findsNothing);
      await goTo(tester, '/mais/equipe');
      expect(find.text('Equipe e plantão'), findsNothing);
      expect(find.byKey(const Key('minha-disponibilidade')), findsOneWidget);
    });

    testWidgets('canal com problema: faixa de aviso para todos', (tester) async {
      final env = TestEnv();
      env.server.tenants[tenantRiviera]!.channels[Channel.whatsapp] = const ChannelHealth(
        channel: Channel.whatsapp,
        enabled: true,
        level: ChannelHealthLevel.error,
        detail: 'Token expirado',
      );
      await pumpLoggedIn(tester, corretor, env: env);
      expect(find.byKey(const Key('faixa-canal')), findsOneWidget);
      expect(find.textContaining('WhatsApp com problema'), findsOneWidget);
    });

    testWidgets('suspensão em tempo real liga a faixa de somente leitura', (tester) async {
      final env = await pumpLoggedIn(tester, gestor);
      expect(find.byKey(const Key('faixa-fora-de-servico')), findsNothing);
      env.server.setTenantStatus(tenantRiviera, TenantStatus.suspended);
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('faixa-fora-de-servico')), findsOneWidget);
      expect(find.text('Assumir'), findsNothing);
    });

    testWidgets('acesso removido: volta ao login com aviso', (tester) async {
      final env = await pumpLoggedIn(tester, corretor);
      env.server.removeMember(tokenFor(env.server, gestor), 'usr_carlos');
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('email')), findsOneWidget);
      expect(find.textContaining('sessão foi encerrada'), findsOneWidget);
    });
  });
}
