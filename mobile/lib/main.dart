import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:material_ui/material_ui.dart';

import 'app/app.dart';
import 'app/providers.dart';
import 'core/config.dart';
import 'core/push_fcm.dart';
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
  final config = AppConfig.fromEnvironment();
  // Firebase só com PUSH_FCM=true e configuração no build; sem ela, segue sem push.
  final push = await createPushService(enabled: config.pushEnabled, demoMode: config.demoMode);
  runApp(
    ProviderScope(
      retry: (_, _) => null,
      overrides: [
        configProvider.overrideWithValue(config),
        pushServiceProvider.overrideWithValue(push),
      ],
      child: const AssistenteCertoApp(),
    ),
  );
}
