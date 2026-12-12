/// Rotas do app (GoRouter) com guardas de sessão, PIN e papel (`core/routing/guards.dart`).
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../core/routing/guards.dart';
import '../features/agenda/agenda_screen.dart';
import '../features/auth/app_lock.dart';
import '../features/auth/auth_controller.dart';
import '../features/auth/login_screens.dart';
import '../features/auth/security_screen.dart';
import '../features/catalogo/imoveis_screen.dart';
import '../features/catalogo/imovel_screen.dart';
import '../features/gestao/assistente_screen.dart';
import '../features/gestao/canais_screen.dart';
import '../features/gestao/equipe_screen.dart';
import '../features/gestao/resultados_screen.dart';
import '../features/inbox/conversation_pane.dart';
import '../features/inbox/passagens_screen.dart';
import '../features/mais/demo_panel_screen.dart';
import '../features/mais/mais_screen.dart';
import 'providers.dart';
import 'shell.dart';

final _rootKey = GlobalKey<NavigatorState>(debugLabel: 'raiz');

final routerProvider = Provider<GoRouter>((ref) {
  final refresh = ValueNotifier<int>(0);
  ref
    ..listen(authControllerProvider, (_, _) => refresh.value++)
    ..listen(appLockProvider, (_, _) => refresh.value++)
    ..onDispose(refresh.dispose);

  final demo = ref.read(configProvider).demoMode;
  final router = GoRouter(
    navigatorKey: _rootKey,
    initialLocation: Paths.loading,
    refreshListenable: refresh,
    redirect: (context, state) => resolveRedirect(
      state.uri.toString(),
      ref.read(authControllerProvider),
      ref.read(appLockProvider),
      demoMode: demo,
    ),
    routes: [
      GoRoute(path: Paths.loading, builder: (_, _) => const SplashScreen()),
      GoRoute(path: Paths.login, builder: (_, _) => const LoginScreen()),
      GoRoute(path: Paths.totp, builder: (_, _) => const TotpScreen()),
      GoRoute(path: Paths.chooseTenant, builder: (_, _) => const ChooseTenantScreen()),
      GoRoute(path: Paths.locked, builder: (_, _) => const LockScreen()),
      GoRoute(
        path: '/conversa/:id',
        parentNavigatorKey: _rootKey,
        builder: (_, s) => ConversationScreen(conversationId: s.pathParameters['id']!),
      ),
      StatefulShellRoute.indexedStack(
        builder: (_, _, shell) => AdaptiveShell(shell: shell),
        branches: [
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: Paths.passagens,
                builder: (_, s) =>
                    PassagensScreen(selectedConversationId: s.uri.queryParameters['c']),
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: Paths.agenda, builder: (_, _) => const AgendaScreen())],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: Paths.imoveis,
                builder: (_, _) => const ImoveisScreen(),
                routes: [
                  GoRoute(
                    path: ':code',
                    builder: (_, s) => ImovelScreen(code: s.pathParameters['code']!),
                  ),
                ],
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: Paths.resultados, builder: (_, _) => const ResultadosScreen())],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: Paths.mais,
                builder: (_, _) => const MaisScreen(),
                routes: [
                  GoRoute(path: 'equipe', builder: (_, _) => const EquipeScreen()),
                  GoRoute(path: 'assistente', builder: (_, _) => const AssistenteScreen()),
                  GoRoute(path: 'canais', builder: (_, _) => const CanaisScreen()),
                  GoRoute(path: 'seguranca', builder: (_, _) => const SecurityScreen()),
                  // Em produção (com API_BASE_URL) a rota nem existe.
                  if (demo) GoRoute(path: 'demo', builder: (_, _) => const DemoPanelScreen()),
                ],
              ),
            ],
          ),
        ],
      ),
    ],
  );
  ref.onDispose(router.dispose);
  return router;
});
