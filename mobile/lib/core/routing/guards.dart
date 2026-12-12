/// Guardas de rota (puras, testáveis): sessão, bloqueio por PIN e papel.
///
/// O servidor é quem decide (`403` em rota de gestor); a guarda só evita mostrar uma tela que
/// o perfil não pode usar.
library;

import '../../data/models.dart';
import '../../features/auth/app_lock.dart';
import '../../features/auth/auth_controller.dart';

abstract final class Paths {
  static const loading = '/carregando';
  static const login = '/entrar';
  static const totp = '/entrar/codigo';
  static const chooseTenant = '/entrar/imobiliaria';
  static const locked = '/bloqueado';
  static const passagens = '/passagens';
  static const agenda = '/agenda';
  static const imoveis = '/imoveis';
  static const resultados = '/resultados';
  static const mais = '/mais';
  static const equipe = '/mais/equipe';
  static const assistente = '/mais/assistente';
  static const canais = '/mais/canais';
  static const seguranca = '/mais/seguranca';

  /// Painel da demonstração comercial: só com o servidor em memória (sem `API_BASE_URL`).
  static const demo = '/mais/demo';

  static String conversa(String id) => '/conversa/$id';
  static String imovel(String code) => '/imoveis/${Uri.encodeComponent(code)}';
  static String passagensCom(String conversationId) => '$passagens?c=$conversationId';

  static const gestorOnly = [equipe, assistente, canais];
  static const authFlow = [login, totp, chooseTenant];
}

bool _under(String location, String base) => location == base || location.startsWith('$base/');

/// Para onde ir (ou `null` para ficar) dado o estado da sessão.
/// [demoMode]: falso por padrão (produção); só o modo demonstração abre [Paths.demo].
String? resolveRedirect(String location, AuthState auth, LockState lock, {bool demoMode = false}) {
  final path = Uri.parse(location).path;
  switch (auth) {
    case AuthLoading():
      return path == Paths.loading ? null : Paths.loading;
    case SignedOut():
      return path == Paths.login ? null : Paths.login;
    case NeedsTotp():
      return path == Paths.totp ? null : Paths.totp;
    case ChoosingTenant():
      return path == Paths.chooseTenant ? null : Paths.chooseTenant;
    case SignedIn(:final me):
      if (lock.locked) {
        // Guarda onde a pessoa estava para voltar lá depois do PIN.
        if (path == Paths.locked) return null;
        return Uri(path: Paths.locked, queryParameters: {'de': location}).toString();
      }
      if (path == Paths.locked) return _returnTo(Uri.parse(location).queryParameters['de']);
      if (path == Paths.loading || path == '/' || Paths.authFlow.any((p) => _under(path, p))) {
        return Paths.passagens;
      }
      if (me.role != Role.gestor && Paths.gestorOnly.any((p) => _under(path, p))) {
        return Paths.mais;
      }
      if (!demoMode && _under(path, Paths.demo)) return Paths.mais;
      return null;
  }
}

/// Destino depois do desbloqueio: só caminhos internos do app, nunca telas de entrada.
String _returnTo(String? from) {
  if (from == null || !from.startsWith('/') || from.startsWith('//')) return Paths.passagens;
  final path = Uri.parse(from).path;
  if (path == Paths.locked || path == Paths.loading || Paths.authFlow.any((p) => _under(path, p))) {
    return Paths.passagens;
  }
  return from;
}
