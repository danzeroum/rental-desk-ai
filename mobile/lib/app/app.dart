/// Raiz do app: tema Farol (claro/escuro do sistema), rotas, início da sessão e bloqueio por
/// PIN ao voltar do segundo plano.
library;

import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../core/config.dart';
import '../core/push.dart';
import '../core/theme/farol.dart';
import '../features/auth/app_lock.dart';
import '../features/auth/auth_controller.dart';
import 'providers.dart';
import 'push_navigation.dart';
import 'realtime.dart';
import 'router.dart';

class AssistenteCertoApp extends ConsumerStatefulWidget {
  const AssistenteCertoApp({super.key});

  @override
  ConsumerState<AssistenteCertoApp> createState() => _AssistenteCertoAppState();
}

class _AssistenteCertoAppState extends ConsumerState<AssistenteCertoApp> {
  late final AppLifecycleListener _lifecycle;

  /// Escudo de privacidade: fora do primeiro plano (seletor de apps, captura do sistema,
  /// notificação por cima), a tela vira uma capa opaca, sem nenhuma conversa à mostra.
  bool _shielded = false;
  late final PushNavigator _pushNav;
  StreamSubscription<PushTap>? _taps;

  @override
  void initState() {
    super.initState();
    ref.read(realtimeProvider); // assina o stream assim que houver sessão
    _listenPushTaps();
    Future.microtask(() async {
      await ref.read(appLockProvider.notifier).load();
      await ref.read(authControllerProvider.notifier).restore();
    });
    _lifecycle = AppLifecycleListener(
      onHide: () => ref.read(appLockProvider.notifier).wentToBackground(ref.read(clockProvider)()),
      onShow: () => ref.read(appLockProvider.notifier).cameToForeground(ref.read(clockProvider)()),
      onStateChange: (state) {
        final shield = state != AppLifecycleState.resumed;
        if (shield != _shielded && mounted) setState(() => _shielded = shield);
      },
    );
  }

  /// Toque em notificação: espera login e PIN; depois abre a tela (ver `push_navigation.dart`).
  void _listenPushTaps() {
    // Depois da rota atual se acomodar (o login também redireciona ao mudar de estado).
    _pushNav = PushNavigator(
      go: (location) => Future(() {
        if (mounted) ref.read(routerProvider).go(location);
      }),
    );
    _taps = ref
        .read(pushServiceProvider)
        .taps
        .listen(
          (tap) => _pushNav.onTap(tap, ref.read(authControllerProvider), ref.read(appLockProvider)),
        );
    ref
      ..listenManual(authControllerProvider, (previous, next) {
        if (previous is SignedIn && next is SignedOut) _pushNav.signedOut();
        _pushNav.flush(next, ref.read(appLockProvider));
      })
      ..listenManual(
        appLockProvider,
        (_, next) => _pushNav.flush(ref.read(authControllerProvider), next),
      );
  }

  @override
  void dispose() {
    _taps?.cancel();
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
      // Por cima de tudo (inclusive do PIN): o PIN continua decidindo a rota ao voltar.
      builder: (context, child) => Stack(
        children: [
          ?child,
          if (_shielded) const Positioned.fill(child: PrivacyShield()),
        ],
      ),
    );
  }
}

/// Capa opaca com a marca. Não mostra nome de cliente, conversa nem contador.
class PrivacyShield extends StatelessWidget {
  const PrivacyShield({super.key});

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    return Semantics(
      key: const Key('escudo-privacidade'),
      label: '${AppConfig.appName}: conteúdo oculto',
      container: true,
      child: ExcludeSemantics(
        child: ColoredBox(
          color: t.lateralFundo,
          child: Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(Icons.lock_outline, size: 48, color: t.lateralTexto),
                const SizedBox(height: Esp.e3),
                Text(
                  AppConfig.appName,
                  style: TextStyle(
                    color: t.lateralTexto,
                    fontSize: 20,
                    fontWeight: FontWeight.w700,
                    decoration: TextDecoration.none,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
