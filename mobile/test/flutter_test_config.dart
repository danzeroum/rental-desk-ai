/// Carrega a Roboto e os ícones Material do próprio SDK do Flutter antes dos testes, para o
/// layout dos testes ser o real (a fonte padrão de teste, Ahem, desenha caixas largas) e as
/// capturas de tela ficarem legíveis. Sem o SDK no caminho esperado, segue com a Ahem.
library;

import 'dart:async';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

Future<void> testExecutable(FutureOr<void> Function() testMain) async {
  TestWidgetsFlutterBinding.ensureInitialized();
  await _loadFonts();
  await testMain();
}

Future<void> _loadFonts() async {
  final exe = Platform.resolvedExecutable;
  final idx = exe.indexOf('${Platform.pathSeparator}bin${Platform.pathSeparator}cache');
  if (idx < 0) return;
  final fonts = Directory('${exe.substring(0, idx)}/bin/cache/artifacts/material_fonts');
  if (!fonts.existsSync()) return;
  Future<void> load(String family, List<String> files) async {
    final loader = FontLoader(family);
    for (final f in files) {
      final file = File('${fonts.path}/$f');
      if (file.existsSync()) {
        loader.addFont(Future.value(ByteData.sublistView(file.readAsBytesSync())));
      }
    }
    await loader.load();
  }

  await load('Roboto', ['Roboto-Regular.ttf', 'Roboto-Medium.ttf', 'Roboto-Bold.ttf']);
  await load('MaterialIcons', ['MaterialIcons-Regular.otf']);
}
