/// Raiz do app: tema Farol (claro/escuro do sistema), rotas, início da sessão e bloqueio por
/// PIN ao voltar do segundo plano.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../core/config.dart';
import '../core/theme/farol.dart';
import '../features/auth/app_lock.dart';
import '../features/auth/auth_controller.dart';
import 'providers.dart';
import 'realtime.dart';
import 'router.dart';

class AssistenteCertoApp extends ConsumerStatefulWidget {
  const AssistenteCertoApp({super.key});

  @override
  ConsumerState<AssistenteCertoApp> createState() => _AssistenteCertoAppState();
}

class _AssistenteCertoAppState extends ConsumerState<AssistenteCertoApp> {
  late final AppLifecycleListener _lifecycle;

  @override
  void initState() {
    super.initState();
    ref.read(realtimeProvider); // assina o stream assim que houver sessão
    Future.microtask(() async {
      await ref.read(appLockProvider.notifier).load();
      await ref.read(authControllerProvider.notifier).restore();
    });
    _lifecycle = AppLifecycleListener(
      onHide: () => ref.read(appLockProvider.notifier).wentToBackground(ref.read(clockProvider)()),
      onShow: () => ref.read(appLockProvider.notifier).cameToForeground(ref.read(clockProvider)()),
    );
  }

  @override
  void dispose() {
    _lifecycle.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp.router(
      title: AppConfig.appName,
      debugShowCheckedModeBanner: false,
      theme: farolTheme(Brightness.light),
      darkTheme: farolTheme(Brightness.dark),
      locale: const Locale('pt', 'BR'),
      supportedLocales: const [Locale('pt', 'BR')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      routerConfig: ref.watch(routerProvider),
    );
  }
}
