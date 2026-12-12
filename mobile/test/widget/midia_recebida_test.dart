/// D102: imagem que o cliente mandou. Aparece na conversa (só em memória, pelo endpoint
/// autenticado); baixando, não recebida e arquivo que o sistema não abre viram aviso.
library;

import 'dart:typed_data';

import 'package:assistente_certo/core/media.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';
import 'conversa_imagem_test.dart' show pedro;

void main() {
  testWidgets('a foto do cliente chega pelo tempo real e aparece na conversa', (tester) async {
    final env = await pedro(tester);
    final m = env.server.simulateGuestImage('conv_pedro', tinyPng, caption: 'Minha garagem');
    await tester.pumpAndSettle();
    expect(m.imageStatus, 'received');
    expect(find.byKey(Key('imagem-${m.image!.id}')), findsOneWidget);
    expect(find.text('Minha garagem'), findsOneWidget);
    expect(find.byKey(const Key('aviso-midia')), findsNothing);
  });

  testWidgets('imagem inválida e vídeo viram aviso, sem nada para abrir', (tester) async {
    final env = await pedro(tester);
    env.server.simulateGuestImage('conv_pedro', Uint8List.fromList('%PDF-1.7'.codeUnits));
    env.server.simulateGuestImage('conv_pedro', null);
    await tester.pumpAndSettle();
    expect(find.text(notReceivedImageNotice), findsOneWidget);
    expect(find.text(unsupportedMediaNotice), findsOneWidget);
    expect(find.byKey(const Key('aviso-midia')), findsNWidgets(2));
  });

  test('aviso segue as regras do servidor', () {
    expect(mediaNotice(kind: 'image', imageStatus: 'received'), isNull);
    expect(mediaNotice(kind: 'image', imageStatus: 'pending'), pendingImageNotice);
    expect(mediaNotice(kind: 'image', imageStatus: 'not_received'), notReceivedImageNotice);
    expect(mediaNotice(kind: 'image'), isNull); // servidor antigo: sem `image_status`
    expect(mediaNotice(kind: 'media'), unsupportedMediaNotice);
    expect(mediaNotice(kind: 'text'), isNull);
  });

  test('ChatMessage lê e devolve image_status (e servidor antigo sem o campo)', () {
    final json = {
      'id': 'm1',
      'sender_type': 'lead',
      'text': '',
      'created_at': '2026-12-12T12:00:00Z',
      'kind': 'image',
      'image': null,
      'image_status': 'pending',
    };
    final m = ChatMessage.fromJson(json);
    expect(m.imageStatus, 'pending');
    expect(ChatMessage.fromJson(m.toJson()).imageStatus, 'pending');
    expect(ChatMessage.fromJson({...json}..remove('image_status')).imageStatus, isNull);
  });
}
