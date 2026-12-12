/// D101: imagem na conversa. Escolher, ver a prévia, enviar com legenda; erro com tentar de
/// novo e descartar; fora de serviço sem anexo; imagem expirada pela retenção.
library;

import 'dart:typed_data';

import 'package:assistente_certo/core/media.dart';
import 'package:assistente_certo/core/photo_picker.dart';
import 'package:assistente_certo/data/demo/demo_server.dart' show imageRetention;
import 'package:assistente_certo/data/models.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'package:assistente_certo/features/inbox/message_bubble.dart';

import '../helpers.dart';

Future<TestEnv> openAs(
  WidgetTester tester,
  String email,
  String conversationId, {
  TestEnv? env,
}) async {
  final e = await pumpLoggedIn(tester, email, env: env);
  e.push.tap(conversationId);
  await tester.pumpAndSettle();
  return e;
}

/// Carlos já assumiu a conversa do Pedro (Telegram, sem janela de 24 h).
Future<TestEnv> pedro(WidgetTester tester) async {
  final env = TestEnv();
  env.server.conversations['conv_pedro']!.failSends = false;
  return openAs(tester, corretor, 'conv_pedro', env: env);
}

Future<void> attach(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('anexar')));
  await tester.pumpAndSettle();
}

ChatMessage lastSent(TestEnv env) => env.server.conversations['conv_pedro']!.messages.last;

void main() {
  testWidgets('escolhe, vê a prévia, envia com legenda e a imagem aparece na conversa', (
    tester,
  ) async {
    final env = await pedro(tester);
    env.picker.next = tinyPng;
    await attach(tester);
    expect(env.picker.sources, [PhotoSource.gallery]); // sem câmera: direto para os arquivos
    expect(find.byKey(const Key('previa-imagem')), findsOneWidget);
    expect(
      find.text('Localização e dados da câmera são removidos antes do envio.'),
      findsOneWidget,
    );
    await tester.enterText(find.byKey(const Key('legenda')), 'Vista da varanda');
    await tester.tap(find.byKey(const Key('enviar-imagem')));
    await tester.pumpAndSettle();

    final sent = lastSent(env);
    expect(sent.kind, 'image');
    expect(sent.text, 'Vista da varanda');
    expect(find.byKey(Key('imagem-${sent.image!.id}')), findsOneWidget);
    expect(find.text('Vista da varanda'), findsOneWidget);
    expect(find.byKey(const Key('erro-envio')), findsNothing);
  });

  testWidgets('no celular pergunta galeria ou câmera; cancelar a prévia não envia', (tester) async {
    final env = await pedro(tester);
    final before = env.server.conversations['conv_pedro']!.messages.length;
    env.picker
      ..hasCamera = true
      ..next = tinyPng;
    await attach(tester);
    await tester.tap(find.byKey(const Key('foto-camera')));
    await tester.pumpAndSettle();
    expect(env.picker.sources, [PhotoSource.camera]);
    await tapText(tester, 'Cancelar');
    expect(env.server.conversations['conv_pedro']!.messages, hasLength(before));
    expect(env.server.images, isEmpty);
  });

  testWidgets('arquivo que não é imagem é recusado antes de subir', (tester) async {
    final env = await pedro(tester);
    env.picker.next = Uint8List.fromList('<html><script>alert(1)</script>'.codeUnits);
    await attach(tester);
    expect(find.text('Envie uma foto JPEG, PNG ou WebP.'), findsOneWidget);
    expect(find.byKey(const Key('previa-imagem')), findsNothing);
    expect(env.server.images, isEmpty);
  });

  testWidgets('falha no envio: imagem fica na saída; tentar de novo envia, descartar some', (
    tester,
  ) async {
    final env = await pedro(tester);
    env.server.setTenantStatus('ten_riviera', TenantStatus.shadow);
    env.picker.next = tinyPng;
    await attach(tester);
    await tester.tap(find.byKey(const Key('enviar-imagem')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('erro-envio')), findsOneWidget);
    expect(
      find.descendant(of: find.byType(OutgoingBubble), matching: find.byType(Image)),
      findsOneWidget,
    );
    expect(env.server.images, isEmpty);

    env.server.setTenantStatus('ten_riviera', TenantStatus.active);
    await tapText(tester, 'Tentar de novo');
    expect(find.byKey(const Key('erro-envio')), findsNothing);
    expect(lastSent(env).kind, 'image');
    expect(env.server.images, hasLength(1));

    env.server.setTenantStatus('ten_riviera', TenantStatus.shadow);
    await attach(tester);
    await tester.tap(find.byKey(const Key('enviar-imagem')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('erro-envio')), findsOneWidget);
    await tapText(tester, 'Descartar');
    expect(find.byKey(const Key('erro-envio')), findsNothing);
    expect(env.server.images, hasLength(1));
  });

  testWidgets('imobiliária fora de serviço: sem botão de anexar', (tester) async {
    final env = TestEnv();
    env.server.setTenantStatus('ten_riviera', TenantStatus.suspended);
    await openAs(tester, corretor, 'conv_pedro', env: env);
    expect(
      find.text('Imobiliária fora de serviço: conversa somente para leitura.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('anexar')), findsNothing);
    expect(find.byKey(const Key('campo-mensagem')), findsNothing);
  });

  testWidgets('imagem expirada pela retenção vira aviso, sem tentar baixar', (tester) async {
    final env = TestEnv();
    final server = env.server;
    server.conversations['conv_pedro']!.failSends = false;
    final token = tokenFor(server, corretor);
    final expired = server.sendImage(token, 'conv_pedro', tinyPng, 'velha').image!.id;
    final gone = server.sendImage(token, 'conv_pedro', tinyPng, 'sumiu').image!.id;
    env.clock.advance(imageRetention + const Duration(minutes: 1));
    server.purgeExpiredImages();
    // A segunda ainda não aparece como expirada na lista, mas o servidor responde 410.
    final message = server.conversations['conv_pedro']!.messages.lastIndexWhere(
      (m) => m.image?.id == gone,
    );
    final m = server.conversations['conv_pedro']!.messages[message];
    server.conversations['conv_pedro']!.messages[message] = ChatMessage.fromJson({
      ...m.toJson(),
      'image': {...m.image!.toJson(), 'expired': false},
    });

    await openAs(tester, corretor, 'conv_pedro', env: env);
    expect(find.byKey(const Key('imagem-expirada')), findsNWidgets(2));
    expect(find.text(purgedImageNotice), findsNWidgets(2));
    expect(find.byKey(Key('imagem-$expired')), findsNothing);
    expect(find.byKey(Key('imagem-$gone')), findsNothing);
  });
}
