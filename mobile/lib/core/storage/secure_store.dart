/// Armazenamento de segredos do aparelho (refresh token, PIN do app).
///
/// Produção: `flutter_secure_storage` (Keychain no iOS/macOS, Keystore no Android). Testes e
/// demonstração: memória. Mensagens e telefones de clientes **nunca** vão para disco (D-LGPD do
/// app): só ficam em memória enquanto a tela está aberta.
library;

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

abstract interface class SecureStore {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
}

class DeviceSecureStore implements SecureStore {
  DeviceSecureStore([FlutterSecureStorage? storage])
    : _storage =
          storage ??
          const FlutterSecureStorage(
            iOptions: IOSOptions(accessibility: KeychainAccessibility.first_unlock_this_device),
            mOptions: MacOsOptions(accessibility: KeychainAccessibility.first_unlock_this_device),
          );

  final FlutterSecureStorage _storage;

  @override
  Future<String?> read(String key) => _storage.read(key: key);

  @override
  Future<void> write(String key, String value) => _storage.write(key: key, value: value);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);
}

class MemorySecureStore implements SecureStore {
  final Map<String, String> values = {};

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async => values[key] = value;

  @override
  Future<void> delete(String key) async => values.remove(key);
}

abstract final class StoreKeys {
  static const refreshToken = 'auth.refresh_token';
  static const pinHash = 'lock.pin_hash';
  static const pinSalt = 'lock.pin_salt';
  static const pushToken = 'push.token';
}
