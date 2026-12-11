/// Notificações push (FCM, que entrega também pelo APNs no iPhone e no Mac).
///
/// [PushService] é a interface; o app usa uma de três implementações:
/// - [NoPushService]: demonstração, testes e build sem Firebase (sem `PUSH_FCM=true` ou sem
///   `google-services.json` / `GoogleService-Info.plist`). Nunca toca no Firebase.
/// - `FcmPushService` (`push_fcm.dart`): Firebase Cloud Messaging de verdade.
/// - [FakePushService]: testes ("toque" simulado, troca de token).
///
/// LGPD: o push passa pelos servidores do Google/Apple, então o servidor manda só
/// `{type, conversation_id | handoff_id | visit_id}` e um texto genérico ("Nova passagem") —
/// nunca nome, telefone ou trecho da mensagem. O app busca o resto pela API depois de aberto.
library;

import 'dart:async';

/// Destino do toque numa notificação.
sealed class PushTap {
  const PushTap();
}

final class OpenConversation extends PushTap {
  const OpenConversation(this.conversationId);
  final String conversationId;

  @override
  bool operator ==(Object other) =>
      other is OpenConversation && other.conversationId == conversationId;

  @override
  int get hashCode => conversationId.hashCode;
}

final class OpenAgenda extends PushTap {
  const OpenAgenda();

  @override
  bool operator ==(Object other) => other is OpenAgenda;

  @override
  int get hashCode => 0;
}

/// Ids do servidor (UUID) ou da demonstração (`conv_pedro`): nada que mude a rota.
final _safeId = RegExp(r'^[A-Za-z0-9_-]{1,64}$');

/// Lê o `data` de uma notificação. Tipo desconhecido ou id estranho: `null` (o app só abre).
PushTap? pushTapFromData(Map<String, Object?> data) {
  final conversation = data['conversation_id'];
  switch (data['type']) {
    case 'passagem.criada' || 'mensagem.nova':
      if (conversation is String && _safeId.hasMatch(conversation)) {
        return OpenConversation(conversation);
      }
      return null;
    case 'visita.atualizada':
      return const OpenAgenda();
    default:
      return null;
  }
}

abstract interface class PushService {
  /// Pede permissão (no momento certo: logo depois do login) e devolve o token do aparelho;
  /// `null` sem push ou sem permissão.
  Future<String?> register();

  /// Token novo emitido pelo FCM (reinstalação, restauração, rotação): reenviar ao servidor.
  Stream<String> get tokenRefreshes;

  /// Toques em notificações (app aberto, em segundo plano ou encerrado).
  Stream<PushTap> get taps;

  /// Saída: apaga o token local do FCM (o próximo login gera outro).
  Future<void> forget();

  String get platform;
}

class NoPushService implements PushService {
  const NoPushService({this.platform = 'android'});

  @override
  final String platform;

  @override
  Future<String?> register() async => null;

  @override
  Stream<String> get tokenRefreshes => const Stream.empty();

  @override
  Stream<PushTap> get taps => const Stream.empty();

  @override
  Future<void> forget() async {}
}

/// Para testes e para a demonstração: "toque" simulado e troca de token.
class FakePushService implements PushService {
  FakePushService({this.token = 'fake-device-token', this.platform = 'android'});

  String? token;
  @override
  final String platform;
  int registerCalls = 0;
  bool forgotten = false;
  final _taps = StreamController<PushTap>.broadcast();
  final _refreshes = StreamController<String>.broadcast();

  void tap(String conversationId) => _taps.add(OpenConversation(conversationId));

  void tapAgenda() => _taps.add(const OpenAgenda());

  void refreshToken(String newToken) {
    token = newToken;
    _refreshes.add(newToken);
  }

  @override
  Future<String?> register() async {
    registerCalls++;
    forgotten = false;
    return token;
  }

  @override
  Stream<String> get tokenRefreshes => _refreshes.stream;

  @override
  Stream<PushTap> get taps => _taps.stream;

  @override
  Future<void> forget() async => forgotten = true;
}
