/// Erros da API móvel (envelope `{"error": {"code", "message"}}`, D098 proposta).
library;

/// Códigos estruturados que o app trata de forma específica.
abstract final class ErrorCodes {
  static const invalidCredentials = 'INVALID_CREDENTIALS';
  static const accountLocked = 'ACCOUNT_LOCKED';
  static const operatorNotAllowed = 'OPERATOR_NOT_ALLOWED';
  static const noTenant = 'NO_TENANT';
  static const invalidTotp = 'INVALID_TOTP';
  static const totpSetupRequired = 'TOTP_SETUP_REQUIRED';
  static const mfaExpired = 'MFA_EXPIRED';
  static const refreshInvalid = 'REFRESH_INVALID';
  static const refreshReused = 'REFRESH_REUSED';
  static const sessionRevoked = 'SESSION_REVOKED';
  static const unauthenticated = 'UNAUTHENTICATED';
  static const forbidden = 'FORBIDDEN';
  static const notFound = 'NOT_FOUND';
  static const tenantOutOfService = 'TENANT_OUT_OF_SERVICE';
  static const tenantNotActive = 'TENANT_NOT_ACTIVE';
  static const handoffAlreadyAssumed = 'HANDOFF_ALREADY_ASSUMED';
  static const handoffNotAssumed = 'HANDOFF_NOT_ASSUMED';
  static const whatsappWindowExpired = 'WHATSAPP_WINDOW_EXPIRED';
  static const channelSendFailed = 'CHANNEL_SEND_FAILED';
  static const validation = 'VALIDATION_ERROR';
  static const mediaTooLarge = 'MEDIA_TOO_LARGE';
  static const mediaUnsupportedType = 'MEDIA_UNSUPPORTED_TYPE';
  static const mediaPurged = 'MEDIA_PURGED';
  static const conflict = 'CONFLICT';
  static const rateLimited = 'RATE_LIMITED';
  static const network = 'NETWORK_ERROR';
  static const server = 'SERVER_ERROR';
}

class ApiException implements Exception {
  const ApiException(this.code, this.message, {this.status = 0});

  final String code;

  /// Mensagem em português, pronta para a tela (vem do servidor ou do app).
  final String message;
  final int status;

  bool get isAuth =>
      status == 401 ||
      code == ErrorCodes.refreshInvalid ||
      code == ErrorCodes.refreshReused ||
      code == ErrorCodes.sessionRevoked ||
      code == ErrorCodes.unauthenticated;

  bool get isNetwork => code == ErrorCodes.network;

  @override
  String toString() => 'ApiException($status $code)';
}

/// Mensagens padrão quando o servidor não manda uma (ou o erro é do aparelho).
String defaultMessageFor(String code) => switch (code) {
  ErrorCodes.network => 'Sem conexão com o servidor. Confira a internet e tente de novo.',
  ErrorCodes.forbidden => 'Seu perfil não tem acesso a esta ação.',
  ErrorCodes.notFound => 'Não encontramos este item. Ele pode ter sido removido.',
  ErrorCodes.tenantOutOfService =>
    'A imobiliária está fora de serviço. O app está em modo somente leitura.',
  ErrorCodes.sessionRevoked => 'Sua sessão foi encerrada. Entre de novo.',
  ErrorCodes.mediaTooLarge => 'A imagem passa de 5 MB. Escolha uma menor.',
  ErrorCodes.mediaUnsupportedType => 'Envie uma foto JPEG, PNG ou WebP.',
  ErrorCodes.mediaPurged => 'Imagem removida pela política de retenção.',
  ErrorCodes.rateLimited => 'Muitos pedidos seguidos. Aguarde alguns segundos e tente de novo.',
  _ => 'Algo deu errado. Tente de novo em instantes.',
};
