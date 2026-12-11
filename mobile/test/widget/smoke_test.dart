import 'package:flutter_test/flutter_test.dart';

import '../helpers.dart';

void main() {
  testWidgets('abre no login e entra como gestora até as Passagens', (tester) async {
    await pumpApp(tester);
    expect(find.text('Entrar'), findsWidgets);
    await loginAs(tester, gestor);
    expect(find.text('Passagens'), findsWidgets);
    expect(find.textContaining('escolheu CASA06'), findsOneWidget);
  });
}
