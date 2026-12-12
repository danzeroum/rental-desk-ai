/// Tempo real: assina o stream da API enquanto há sessão e repassa os eventos às telas.
///
/// - `sessao.revogada` → encerra a sessão no aparelho na hora (revogação pelo gestor).
/// - `tenant.status_alterado` → relê `/auth/me` (suspensão = modo somente leitura).
/// - O resto (passagens, mensagens, visitas) faz cada tela buscar de novo o que mudou.
/// - Ligação: [RealtimeHub.status] diz se o tempo real está no ar; quando volta depois de cair,
///   as telas recebem `conexao.retomada` e releem o que pode ter mudado no intervalo.
library;

import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/security/pii.dart';
import '../data/models.dart';
import '../features/auth/auth_controller.dart';
import 'providers.dart';

enum LinkStatus { online, reconnecting }

class RealtimeHub {
  final _out = StreamController<AppEvent>.broadcast();
  StreamSubscription<AppEvent>? _sub;
  Stream<AppEvent> Function()? _connect;
  void Function(AppEvent)? _onSystem;

  /// Ligação em tempo real (faixa "Tentar agora" na casca). Sem sessão, fica `online`.
  final status = ValueNotifier(LinkStatus.online);

  Stream<AppEvent> get stream => _out.stream;

  /// Telas que estão abertas relêem quando a ligação volta (ou o usuário pede).
  static bool wantsReload(AppEvent e) => e.type == AppEvent.resync;

  void _attach(Stream<AppEvent> Function() connect, void Function(AppEvent) onSystem) {
    _detach();
    _connect = connect;
    _onSystem = onSystem;
    _sub = connect().listen(
      (e) {
        if (e.isLink) return _link(e.type == AppEvent.linkUp);
        onSystem(e);
        _out.add(e);
      },
      onError: (Object e, StackTrace st) {
        AppLog.error('stream', e, st);
        _link(false);
      },
    );
  }

  void _link(bool up) {
    final was = status.value;
    status.value = up ? LinkStatus.online : LinkStatus.reconnecting;
    if (up && was == LinkStatus.reconnecting) _out.add(const AppEvent(AppEvent.resync, {}));
  }

  /// "Tentar agora": reconecta já, sem esperar a próxima tentativa.
  void retryNow() {
    final connect = _connect, onSystem = _onSystem;
    if (connect == null || onSystem == null) return;
    _attach(connect, onSystem);
  }

  void _detach() {
    _sub?.cancel();
    _sub = null;
    _connect = null;
    _onSystem = null;
    status.value = LinkStatus.online;
  }

  /// Para testes e para a demonstração: injeta um evento como se viesse do servidor.
  void emit(AppEvent e) => _out.add(e);

  void dispose() {
    _detach();
    status.dispose();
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
      if (changed) hub._attach(() => ref.read(apiProvider).events(), onSystem);
    } else {
      hub._detach();
    }
  }, fireImmediately: true);
  ref.onDispose(hub.dispose);
  return hub;
});
