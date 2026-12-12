/// Contrato do app com o backend (`/api/v1/app/*`). Duas implementações:
/// [HttpAppApi] (servidor real) e [DemoAppApi] (backend de demonstração em memória, com as
/// mesmas regras de permissão — também usado nos testes).
///
/// Toda falha vira [ApiException] com código estruturado (`core/errors.dart`).
library;

import 'dart:typed_data';

import 'models.dart';

abstract interface class AppApi {
  // --- autenticação (passos do login) ---
  Future<LoginStep> login({required String email, required String password});
  Future<LoginStep> verifyTotp({required String mfaToken, required String code});
  Future<TokenPair> chooseTenant({required String choiceToken, required String tenantId});

  /// Restaura a sessão a partir do refresh token guardado (rotação a cada uso).
  Future<Me> restoreSession();
  Future<Me> me();
  Future<void> logout();

  // --- push ---
  Future<void> registerDevice({required String platform, required String token});
  Future<void> unregisterDevice(String token);

  // --- passagens e conversa ---
  Future<HandoffPage> handoffs(HandoffFilter filter, {String? cursor});
  Future<Handoff> assume(String handoffId);
  Future<Handoff> reassign(String handoffId, String userId);
  Future<Handoff> setOutcome(String handoffId, Outcome outcome, {String? notes});
  Future<ConversationDetail> conversation(String conversationId);
  Future<MessagePage> messages(String conversationId, {String? beforeId});
  Future<ChatMessage> sendText(String conversationId, String text, {required String clientId});
  Future<ChatMessage> sendTemplate(String conversationId, String templateName);
  Future<ChatMessage> sendPropertyCard(String conversationId, String propertyCode);

  /// D101: foto (JPEG, PNG ou WebP, até 5 MB) com legenda opcional. O servidor confere os
  /// magic bytes, tira EXIF/GPS e aplica as mesmas regras do texto (janela, PARAR, papel).
  Future<ChatMessage> sendImage(
    String conversationId,
    Uint8List bytes, {
    required String clientId,
    String? caption,
  });

  /// Bytes da imagem pelo endpoint autenticado. Ficam só em memória: nada de cache em disco.
  /// Expurgada → [ApiException] `MEDIA_PURGED` (410).
  Future<Uint8List> imageBytes(String imageId);
  Future<List<MessageTemplate>> templates(String conversationId);
  Future<ConversationDetail> returnToAssistant(String conversationId);

  // --- agenda ---
  Future<List<Visit>> visits(VisitPeriod period, {required bool mineOnly});
  Future<Visit> confirmVisit(String visitId);
  Future<Visit> declineVisit(String visitId);

  // --- catálogo e datas ---
  Future<CatalogPage> searchProperties(CatalogQuery query);
  Future<PropertyDetail> property(String code);
  Future<Availability> availability(String code, String month);
  Future<DateBlock> createBlock(String code, String startDate, String endDate, {String? note});
  Future<void> removeBlock(String blockId);
  Future<void> confirmDates();

  // --- resultados e gestão ---
  Future<Results> results(ResultsPeriod period);
  Future<List<TeamMember>> team();
  Future<TeamMember> invite({required String name, required String email, required Role role});
  Future<void> removeMember(String userId);
  Future<void> revokeSessions(String userId);
  Future<TeamMember> setMemberDuty(String userId, DutyStatus status);
  Future<Me> setMyDuty(DutyStatus status);
  Future<TenantSettings> settings();
  Future<TenantSettings> setAssistantPaused(bool paused);
  Future<TenantSettings> saveHours(BrokerHours hours);

  // --- tempo real ---
  /// Stream de eventos da imobiliária e do escopo do usuário. Reconecta sozinho.
  Stream<AppEvent> events();
}
