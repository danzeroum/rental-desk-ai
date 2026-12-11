/// Bloqueio opcional do app por PIN (Fase 5: proteção na reabertura).
///
/// O PIN nunca é guardado: só `sha256(sal + PIN)` no armazenamento seguro. Ao voltar do
/// segundo plano depois de [lockAfter], o app pede o PIN. Cinco erros seguidos encerram a
/// sessão (o aparelho pode estar com outra pessoa).
library;

import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/providers.dart';
import '../../core/storage/secure_store.dart';
import 'auth_controller.dart';

const lockAfter = Duration(minutes: 1);
const maxPinAttempts = 5;
final pinFormat = RegExp(r'^\d{4,6}$');

class LockState {
  const LockState({this.enabled = false, this.locked = false, this.attemptsLeft = maxPinAttempts});
  final bool enabled, locked;
  final int attemptsLeft;

  LockState copyWith({bool? enabled, bool? locked, int? attemptsLeft}) => LockState(
        enabled: enabled ?? this.enabled,
        locked: locked ?? this.locked,
        attemptsLeft: attemptsLeft ?? this.attemptsLeft,
      );
}

String hashPin(String salt, String pin) => sha256.convert(utf8.encode('$salt:$pin')).toString();

class AppLockController extends Notifier<LockState> {
  DateTime? _backgroundAt;

  SecureStore get _store => ref.read(secureStoreProvider);

  @override
  LockState build() => const LockState();

  /// Na abertura: se há PIN, começa bloqueado.
  Future<void> load() async {
    final has = await _store.read(StoreKeys.pinHash) != null;
    state = LockState(enabled: has, locked: has);
  }

  Future<void> enable(String pin) async {
    if (!pinFormat.hasMatch(pin)) {
      throw ArgumentError('O PIN precisa ter de 4 a 6 números.');
    }
    final rnd = Random.secure();
    final salt = base64UrlEncode(List.generate(16, (_) => rnd.nextInt(256)));
    await _store.write(StoreKeys.pinSalt, salt);
    await _store.write(StoreKeys.pinHash, hashPin(salt, pin));
    state = const LockState(enabled: true);
  }

  Future<void> disable() async {
    await _store.delete(StoreKeys.pinHash);
    await _store.delete(StoreKeys.pinSalt);
    state = const LockState();
  }

  /// `true` se o PIN confere. Esgotadas as tentativas, encerra a sessão e apaga o PIN.
  Future<bool> unlock(String pin) async {
    final salt = await _store.read(StoreKeys.pinSalt);
    final hash = await _store.read(StoreKeys.pinHash);
    if (salt != null && hash != null && hashPin(salt, pin) == hash) {
      state = state.copyWith(locked: false, attemptsLeft: maxPinAttempts);
      return true;
    }
    final left = state.attemptsLeft - 1;
    if (left <= 0) {
      await disable();
      await ref.read(authControllerProvider.notifier).logout();
      return false;
    }
    state = state.copyWith(attemptsLeft: left);
    return false;
  }

  void wentToBackground(DateTime now) => _backgroundAt = now;

  void cameToForeground(DateTime now) {
    final since = _backgroundAt;
    _backgroundAt = null;
    if (state.enabled && since != null && now.difference(since) >= lockAfter) {
      state = state.copyWith(locked: true);
    }
  }
}

final appLockProvider = NotifierProvider<AppLockController, LockState>(AppLockController.new);
