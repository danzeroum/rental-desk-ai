/// Injeção de dependências do app (Riverpod). Testes trocam [configProvider],
/// [secureStoreProvider], [demoServerProvider] e [clockProvider] por versões controladas.
library;

import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/photo_picker.dart';
import '../core/config.dart';
import '../core/push.dart';
import '../core/storage/secure_store.dart';
import '../data/app_api.dart';
import '../data/demo/demo_app_api.dart';
import '../data/demo/demo_server.dart';
import '../data/http_app_api.dart';

final configProvider = Provider<AppConfig>((_) => AppConfig.fromEnvironment());

final secureStoreProvider = Provider<SecureStore>((_) => DeviceSecureStore());

final clockProvider = Provider<DateTime Function()>((_) => DateTime.now);

/// Só existe no modo demonstração: o "servidor" em memória.
final demoServerProvider = Provider<DemoServer>(
  (ref) => DemoServer(clock: ref.watch(clockProvider)),
);

/// Atraso artificial da demonstração (zero nos testes).
final demoLatencyProvider = Provider<Duration>((_) => const Duration(milliseconds: 250));

/// Trocado em `main.dart` pelo resultado de `createPushService` (FCM ou sem push).
/// Seletor de fotos do chat (D101); os testes trocam por um falso.
final photoPickerProvider = Provider<PhotoPicker>((_) => DevicePhotoPicker());

final pushServiceProvider = Provider<PushService>((_) => const NoPushService());

/// Avisos de "sessão encerrada pelo servidor" (refresh recusado, acesso revogado).
class SessionBus {
  final _controller = StreamController<void>.broadcast();
  Stream<void> get ended => _controller.stream;
  void end() => _controller.add(null);
}

final sessionBusProvider = Provider<SessionBus>((_) => SessionBus());

final tokenStoreProvider = Provider<TokenStore>(
  (ref) => TokenStore(ref.watch(secureStoreProvider)),
);

final apiProvider = Provider<AppApi>((ref) {
  final config = ref.watch(configProvider);
  final tokens = ref.watch(tokenStoreProvider);
  final bus = ref.watch(sessionBusProvider);
  if (config.demoMode) {
    return DemoAppApi(
      server: ref.watch(demoServerProvider),
      tokens: tokens,
      latency: ref.watch(demoLatencyProvider),
      autoGuestReplies: ref.watch(demoLatencyProvider) > Duration.zero,
      onSessionEnded: bus.end,
    );
  }
  return HttpAppApi(config: config, tokens: tokens, onSessionEnded: bus.end);
});
