/// Escolha de foto para o chat (D101). Interface para os testes rodarem sem câmera nem galeria.
///
/// Os bytes vão direto para a memória; a cópia temporária que o seletor cria no Android/iOS é
/// apagada logo depois da leitura (no macOS o arquivo é o original da pessoa: fica onde está).
library;

import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:image_picker/image_picker.dart';

enum PhotoSource { gallery, camera }

abstract interface class PhotoPicker {
  /// Câmera só no celular; no computador a escolha é sempre do arquivo.
  bool get hasCamera;

  /// `null` quando a pessoa desiste.
  Future<Uint8List?> pick(PhotoSource source);
}

class DevicePhotoPicker implements PhotoPicker {
  DevicePhotoPicker([ImagePicker? picker]) : _picker = picker ?? ImagePicker();
  final ImagePicker _picker;

  static bool get _mobile => !kIsWeb && (Platform.isAndroid || Platform.isIOS);

  @override
  bool get hasCamera => _mobile;

  @override
  Future<Uint8List?> pick(PhotoSource source) async {
    final file = await _picker.pickImage(
      source: source == PhotoSource.camera ? ImageSource.camera : ImageSource.gallery,
      // Reduz fotos enormes no aparelho (cabe nos 5 MB); o servidor reescreve de novo e tira
      // EXIF/GPS de qualquer forma.
      maxWidth: 2560,
      maxHeight: 2560,
      imageQuality: 85,
      requestFullMetadata: false,
    );
    if (file == null) return null;
    final bytes = await file.readAsBytes();
    if (_mobile) {
      try {
        await File(file.path).delete();
      } on FileSystemException {
        // Já apagada pelo sistema: nada a fazer.
      }
    }
    return bytes;
  }
}
