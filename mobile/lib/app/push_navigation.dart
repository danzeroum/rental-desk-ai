/// Toque numa notificação → tela certa, respeitando login e PIN.
///
/// O toque pode chegar com o app encerrado (antes de restaurar a sessão), na tela de login ou
/// com o app bloqueado por PIN. [PushNavigator] guarda o destino e só navega quando há sessão
/// **e** o app está desbloqueado: nenhuma conversa aparece antes do PIN. Ao sair da conta, o
/// destino guardado é descartado (era da pessoa que saiu).
library;

import '../core/push.dart';
import '../core/routing/guards.dart';
import '../features/auth/app_lock.dart';
import '../features/auth/auth_controller.dart';

String pushLocation(PushTap tap) => switch (tap) {
  OpenConversation(:final conversationId) => Paths.passagensCom(conversationId),
  OpenAgenda() => Paths.agenda,
};

class PushNavigator {
  PushNavigator({required this.go});

  /// Navegação de fato (o app passa `router.go`, depois da rota atual se acomodar).
  final void Function(String location) go;

  String? _pending;
  String? get pending => _pending;

  void onTap(PushTap tap, AuthState auth, LockState lock) {
    _pending = pushLocation(tap);
    flush(auth, lock);
  }

  /// Chamado a cada mudança de sessão ou de bloqueio.
  void flush(AuthState auth, LockState lock) {
    final target = _pending;
    if (target == null || auth is! SignedIn || lock.locked) return;
    _pending = null;
    go(target);
  }

  /// Saída da conta (de uma sessão aberta): o destino não vale para quem entrar depois.
  void signedOut() => _pending = null;
}
