import 'package:assistente_certo/app/shell.dart';
import 'package:assistente_certo/features/inbox/passagens_screen.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';

/// Os dois pontos de quebra da casca adaptativa, testados na borda exata:
/// < 768 px barra inferior; ≥ 768 px trilho lateral. < 960 px passagens em tela cheia;
/// ≥ 960 px lista e conversa lado a lado.
void main() {
  test('pontos de quebra do contrato de layout', () {
    expect(railBreakpoint, 768);
    expect(splitBreakpoint, 960);
  });

  testWidgets('767 px: barra inferior', (tester) async {
    await pumpLoggedIn(tester, gestor, size: const Size(767, 900));
    expect(find.byType(NavigationBar), findsOneWidget);
    expect(find.byType(NavigationRail), findsNothing);
  });

  testWidgets('768 px: trilho lateral', (tester) async {
    await pumpLoggedIn(tester, gestor, size: const Size(768, 900));
    expect(find.byType(NavigationRail), findsOneWidget);
    expect(find.byType(NavigationBar), findsNothing);
  });

  testWidgets('959 px: passagens sem painel lateral', (tester) async {
    await pumpLoggedIn(tester, gestor, size: const Size(959, 900));
    expect(find.text('Escolha uma passagem'), findsNothing);
  });

  testWidgets('960 px: lista e conversa lado a lado', (tester) async {
    await pumpLoggedIn(tester, gestor, size: const Size(960, 900));
    expect(find.text('Escolha uma passagem'), findsOneWidget);
  });
}
