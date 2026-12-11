/// Sessão do app: login em passos (senha → TOTP → imobiliária), restauração pelo refresh
/// token guardado, saída e encerramento forçado pelo servidor.
library;

import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/providers.dart';
import '../../core/errors.dart';
import '../../core/security/pii.dart';
import '../../core/storage/secure_store.dart';
import '../../data/models.dart';

sealed class AuthState {
  const AuthState();
}

class AuthLoading extends AuthState {
  const AuthLoading();
}

class SignedOut extends AuthState {
  const SignedOut({this.message});

  /// Ex.: "Sua sessão foi encerrada" (revogada pelo gestor).
  final String? message;
}

class NeedsTotp extends AuthState {
  const NeedsTotp(this.mfaToken);
  final String mfaToken;
}

class ChoosingTenant extends AuthState {
  const ChoosingTenant(this.choiceToken, this.tenants);
  final String choiceToken;
  final List<TenantChoice> tenants;
}

class SignedIn extends AuthState {
  const SignedIn(this.me);
  final Me me;
}

class AuthController extends Notifier<AuthState> {
  StreamSubscription<void>? _ended;

  @override
  AuthState build() {
    _ended = ref.watch(sessionBusProvider).ended.listen((_) => _forceSignOut());
    ref.onDispose(() => _ended?.cancel());
    return const AuthLoading();
  }

  /// Na abertura do app: há refresh token guardado? Tenta voltar à sessão.
  Future<void> restore() async {
    final store = ref.read(secureStoreProvider);
    if (await store.read(StoreKeys.refreshToken) == null) {
      state = const SignedOut();
      return;
    }
    try {
      final me = await ref.read(apiProvider).restoreSession();
      await _signedIn(me);
    } on ApiException catch (e) {
      if (e.isNetwork) {
        state = SignedOut(message: e.message);
      } else {
        await ref.read(tokenStoreProvider).clear();
        state = const SignedOut();
      }
    }
  }

  Future<void> login(String email, String password) async {
    final step = await ref.read(apiProvider).login(email: email, password: password);
    await _apply(step);
  }

  Future<void> verifyTotp(String code) async {
    final current = state;
    if (current is! NeedsTotp) return;
    try {
      await _apply(await ref.read(apiProvider).verifyTotp(mfaToken: current.mfaToken, code: code));
    } on ApiException catch (e) {
      if (e.code == ErrorCodes.mfaExpired) state = SignedOut(message: e.message);
      rethrow;
    }
  }

  Future<void> chooseTenant(String tenantId) async {
    final current = state;
    if (current is! ChoosingTenant) return;
    final pair = await ref
        .read(apiProvider)
        .chooseTenant(choiceToken: current.choiceToken, tenantId: tenantId);
    await _signedIn(pair.me);
  }

  Future<void> _apply(LoginStep step) async {
    switch (step) {
      case MfaRequired(:final mfaToken):
        state = NeedsTotp(mfaToken);
      case TenantChoiceRequired(:final choiceToken, :final tenants):
        state = ChoosingTenant(choiceToken, tenants);
      case TokenPair(:final me):
        await _signedIn(me);
    }
  }

  Future<void> _signedIn(Me me) async {
    state = SignedIn(me);
    AppLog.event('login_ok', {'papel': me.role.name});
    unawaited(_registerPush());
  }

  Future<void> _registerPush() async {
    final push = ref.read(pushServiceProvider);
    try {
      final token = await push.register();
      if (token == null) return;
      await ref.read(apiProvider).registerDevice(platform: push.platform, token: token);
      await ref.read(secureStoreProvider).write(StoreKeys.pushToken, token);
    } on Object catch (e, st) {
      AppLog.error('push_registro', e, st);
    }
  }

  void cancelLogin() => state = const SignedOut();

  /// Atualiza a sessão (papel, situação da imobiliária, plantão).
  Future<void> refreshMe() async {
    if (state is! SignedIn) return;
    try {
      state = SignedIn(await ref.read(apiProvider).me());
    } on ApiException catch (e, st) {
      AppLog.error('me', e, st);
    }
  }

  void updateMe(Me me) {
    if (state is SignedIn) state = SignedIn(me);
  }

  Future<void> logout() async {
    final store = ref.read(secureStoreProvider);
    final push = await store.read(StoreKeys.pushToken);
    final api = ref.read(apiProvider);
    if (push != null) {
      try {
        await api.unregisterDevice(push);
      } on ApiException {
        // segue: o servidor também apaga tokens de push na revogação.
      }
      await store.delete(StoreKeys.pushToken);
    }
    await api.logout();
    state = const SignedOut();
  }

  void _forceSignOut() {
    if (state is SignedOut) return;
    state = const SignedOut(message: 'Sua sessão foi encerrada. Entre de novo para continuar.');
  }
}

final authControllerProvider = NotifierProvider<AuthController, AuthState>(AuthController.new);

/// Sessão atual (só usar em telas atrás do login).
final meProvider = Provider<Me?>((ref) {
  final s = ref.watch(authControllerProvider);
  return s is SignedIn ? s.me : null;
});
