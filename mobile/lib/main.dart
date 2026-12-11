import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:material_ui/material_ui.dart';

import 'app/app.dart';
import 'core/security/pii.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await initializeDateFormatting('pt_BR');
  // Erros não tratados: só o tipo vai para o log (sem PII), nunca a mensagem ou o texto.
  FlutterError.onError = (details) {
    AppLog.error('flutter', details.exception, details.stack);
    if (kDebugMode) FlutterError.presentError(details);
  };
  PlatformDispatcher.instance.onError = (error, stack) {
    AppLog.error('plataforma', error, stack);
    return true;
  };
  runApp(ProviderScope(retry: (_, _) => null, child: const AssistenteCertoApp()));
}
