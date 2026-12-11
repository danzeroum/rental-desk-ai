/// Notificações push (FCM, que entrega também pelo APNs no iPhone e no Mac).
///
/// Interface + implementação vazia: as credenciais do Firebase (`google-services.json`,
/// `GoogleService-Info.plist`) e a chave APNs são **pendência humana** (ver
/// `mobile/docs/push-notificacoes.md`). Com elas, `FirebasePushService` implementa esta
/// interface sem mudar o resto do app.
///
/// LGPD: o push passa pelos servidores do Google/Apple, então o servidor manda só
/// `{"type": "passagem.criada", "handoff_id", "conversation_id"}` e um texto genérico
/// ("Nova passagem para a equipe") — nunca nome, telefone ou trecho da mensagem.
library;

import 'dart:async';

abstract interface class PushService {
  /// Pede permissão (iOS/macOS) e devolve o token do aparelho; `null` sem push.
  Future<String?> register();

  /// Conversa aberta ao tocar numa notificação (deep link).
  Stream<String> get openedConversations;

  String get platform;
}

class NoPushService implements PushService {
  @override
  Future<String?> register() async => null;

  @override
  Stream<String> get openedConversations => const Stream.empty();

  @override
  String get platform => 'android';
}

/// Para testes e para a demonstração: "toque" simulado numa notificação.
class FakePushService implements PushService {
  FakePushService({this.token = 'fake-device-token', this.platform = 'android'});

  final String? token;
  @override
  final String platform;
  final _opened = StreamController<String>.broadcast();

  void tap(String conversationId) => _opened.add(conversationId);

  @override
  Future<String?> register() async => token;

  @override
  Stream<String> get openedConversations => _opened.stream;
}
