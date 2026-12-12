/// Push real pelo Firebase Cloud Messaging, ligado só quando o build pede e há configuração.
///
/// [createPushService] decide na abertura do app:
/// - sem `--dart-define=PUSH_FCM=true`, em modo demonstração, na web ou em plataforma sem FCM:
///   [NoPushService], sem tocar no Firebase;
/// - com a flag, inicializa o Firebase pela configuração nativa (`google-services.json` no
///   Android, `GoogleService-Info.plist` no iPhone/Mac). Se o arquivo não estiver no build, a
///   inicialização falha e o app segue com [NoPushService] (o erro vai para o log, sem PII).
///
/// O Firebase fica atrás de [MessagingPort]: [FcmPushService] (permissão, token, troca de
/// token, toques) é testado sem o plugin.
library;

import 'dart:async';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import 'push.dart';
import 'security/pii.dart';

/// O pedaço do Firebase Messaging que o app usa.
abstract interface class MessagingPort {
  /// `true` se a pessoa autorizou (ou autorizou em silêncio, no iOS).
  Future<bool> requestPermission();
  Future<String?> getToken();
  Stream<String> get onTokenRefresh;

  /// `data` da notificação tocada com o app aberto ou em segundo plano.
  Stream<Map<String, Object?>> get onOpened;

  /// `data` da notificação que abriu o app encerrado (uma vez).
  Future<Map<String, Object?>?> initialOpened();
  Future<void> deleteToken();
}

class FcmPushService implements PushService {
  FcmPushService(this._port, {required this.platform});

  final MessagingPort _port;
  bool _initialTaken = false;

  @override
  final String platform;

  @override
  Future<String?> register() async {
    if (!await _port.requestPermission()) {
      AppLog.event('push_sem_permissao');
      return null;
    }
    return _port.getToken();
  }

  @override
  Stream<String> get tokenRefreshes => _port.onTokenRefresh;

  /// A notificação que abriu o app encerrado vem primeiro (uma vez); depois, as tocadas com o
  /// app em segundo plano.
  @override
  Stream<PushTap> get taps {
    StreamSubscription<Map<String, Object?>>? opened;
    var cancelled = false;
    late final StreamController<PushTap> out;

    void deliver(Map<String, Object?>? data) {
      final tap = data == null ? null : pushTapFromData(data);
      if (tap != null && !cancelled) out.add(tap);
    }

    out = StreamController<PushTap>(
      onListen: () async {
        if (!_initialTaken) {
          _initialTaken = true;
          deliver(await _port.initialOpened());
        }
        if (!cancelled) opened = _port.onOpened.listen(deliver);
      },
      onCancel: () {
        cancelled = true;
        return opened?.cancel();
      },
    );
    return out.stream;
  }

  @override
  Future<void> forget() => _port.deleteToken();
}

/// Usa o token de registro clássico (`getToken`/`onTokenRefresh`), que é o alvo `message.token`
/// do FCM HTTP v1 no servidor (`app/adapters/push.py`). O firebase_messaging 17 marcou essa API
/// como obsoleta em favor do registro por FID (`register`/`onRegistered`), que muda o alvo do
/// envio no servidor: a troca fica registrada em D099 e é feita nos dois lados de uma vez.
class FirebaseMessagingPort implements MessagingPort {
  FirebaseMessagingPort(this._messaging);

  final FirebaseMessaging _messaging;

  @override
  Future<bool> requestPermission() async {
    final settings = await _messaging.requestPermission();
    return switch (settings.authorizationStatus) {
      AuthorizationStatus.authorized || AuthorizationStatus.provisional => true,
      _ => false,
    };
  }

  @override
  // ignore: deprecated_member_use
  Future<String?> getToken() => _messaging.getToken();

  @override
  // ignore: deprecated_member_use
  Stream<String> get onTokenRefresh => _messaging.onTokenRefresh;

  @override
  Stream<Map<String, Object?>> get onOpened =>
      FirebaseMessaging.onMessageOpenedApp.map((m) => Map<String, Object?>.of(m.data));

  @override
  Future<Map<String, Object?>?> initialOpened() async {
    final message = await _messaging.getInitialMessage();
    return message == null ? null : Map<String, Object?>.of(message.data);
  }

  @override
  // ignore: deprecated_member_use
  Future<void> deleteToken() => _messaging.deleteToken();
}

/// Plataformas com FCM no app (o servidor aceita `android`, `ios` e `macos`).
String? pushPlatform(TargetPlatform platform, {bool web = kIsWeb}) {
  if (web) return null;
  return switch (platform) {
    TargetPlatform.android => 'android',
    TargetPlatform.iOS => 'ios',
    TargetPlatform.macOS => 'macos',
    _ => null,
  };
}

/// Escolhe o push na abertura do app. Nunca lança: sem Firebase, segue sem push.
Future<PushService> createPushService({
  required bool enabled,
  required bool demoMode,
  TargetPlatform? platform,
  bool web = kIsWeb,
  Future<MessagingPort> Function()? connect,
}) async {
  final target = pushPlatform(platform ?? defaultTargetPlatform, web: web);
  if (!enabled || demoMode || target == null) return NoPushService(platform: target ?? 'android');
  try {
    final port = await (connect ?? _connectFirebase)();
    return FcmPushService(port, platform: target);
  } on Object catch (e, st) {
    // Sem google-services.json / GoogleService-Info.plist no build: o app funciona sem push.
    AppLog.error('push_firebase_indisponivel', e, st);
    return NoPushService(platform: target);
  }
}

Future<MessagingPort> _connectFirebase() async {
  await Firebase.initializeApp();
  final messaging = FirebaseMessaging.instance;
  // App aberto: o tempo real (SSE) já mostra o aviso na tela; sem banner duplicado no iPhone.
  await messaging.setForegroundNotificationPresentationOptions();
  return FirebaseMessagingPort(messaging);
}
