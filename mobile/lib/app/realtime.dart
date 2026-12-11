/// Tempo real: assina o stream da API enquanto há sessão e repassa os eventos às telas.
///
/// - `sessao.revogada` → encerra a sessão no aparelho na hora (revogação pelo gestor).
/// - `tenant.status_alterado` → relê `/auth/me` (suspensão = modo somente leitura).
/// - O resto (passagens, mensagens, visitas) faz cada tela buscar de novo o que mudou.
library;

import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/security/pii.dart';
import '../data/models.dart';
import '../features/auth/auth_controller.dart';
import 'providers.dart';

class RealtimeHub {
  final _out = StreamController<AppEvent>.broadcast();
  StreamSubscription<AppEvent>? _sub;

  Stream<AppEvent> get stream => _out.stream;

  void _attach(Stream<AppEvent> source, void Function(AppEvent) onSystem) {
    _detach();
    _sub = source.listen(
      (e) {
        onSystem(e);
        _out.add(e);
      },
      onError: (Object e, StackTrace st) => AppLog.error('stream', e, st),
    );
  }

  void _detach() {
    _sub?.cancel();
    _sub = null;
  }

  /// Para testes e para a demonstração: injeta um evento como se viesse do servidor.
  void emit(AppEvent e) => _out.add(e);

  void dispose() {
    _detach();
    _out.close();
  }
}

final realtimeProvider = Provider<RealtimeHub>((ref) {
  final hub = RealtimeHub();
  void onSystem(AppEvent e) {
    switch (e.type) {
      case AppEvent.sessionRevoked:
        ref.read(sessionBusProvider).end();
      case AppEvent.tenantStatus:
        unawaited(ref.read(authControllerProvider.notifier).refreshMe());
    }
  }

  ref.listen<AuthState>(authControllerProvider, (prev, next) {
    if (next is SignedIn) {
      final changed = prev is! SignedIn || prev.me.tenant.id != next.me.tenant.id;
      if (changed) hub._attach(ref.read(apiProvider).events(), onSystem);
    } else {
      hub._detach();
    }
  }, fireImmediately: true);
  ref.onDispose(hub.dispose);
  return hub;
});
