/// Cliente do [DemoServer] com o mesmo comportamento do [HttpAppApi]: guarda os tokens,
/// renova o access token quando ele vence e encerra a sessão quando o servidor recusa.
library;

import 'dart:async';
import 'dart:typed_data';

import '../../core/errors.dart';
import '../app_api.dart';
import '../http_app_api.dart' show TokenStore;
import '../models.dart';
import 'demo_server.dart';

class DemoAppApi implements AppApi {
  DemoAppApi({
    required this.server,
    required this.tokens,
    this.latency = Duration.zero,
    this.autoGuestReplies = false,
    this.onSessionEnded,
  });

  final DemoServer server;
  final TokenStore tokens;

  /// Atraso artificial (só na demonstração, para a tela mostrar o carregamento).
  final Duration latency;

  /// Na demonstração, o "cliente" responde alguns segundos depois do envio.
  final bool autoGuestReplies;
  void Function()? onSessionEnded;

  Future<void>? _refreshing;

  Future<T> _wait<T>(T Function() run) async {
    if (latency > Duration.zero) await Future<void>.delayed(latency);
    return run();
  }

  /// Chamada autenticada: um 401 por token vencido → renova uma vez e repete.
  Future<T> _auth<T>(T Function(String? access) run) async {
    try {
      return await _wait(() => run(tokens.access));
    } on ApiException catch (e) {
      if (e.status != 401) rethrow;
      await (_refreshing ??= _refresh().whenComplete(() => _refreshing = null));
      return _wait(() => run(tokens.access));
    }
  }

  Future<void> _refresh() async {
    try {
      final pair = server.refresh(await tokens.refresh());
      await tokens.save(pair);
    } on ApiException {
      await tokens.clear();
      onSessionEnded?.call();
      rethrow;
    }
  }

  Future<LoginStep> _keep(LoginStep step) async {
    if (step is TokenPair) await tokens.save(step);
    return step;
  }

  @override
  Future<LoginStep> login({required String email, required String password}) =>
      _wait(() => server.login(email, password)).then(_keep);

  @override
  Future<LoginStep> verifyTotp({required String mfaToken, required String code}) =>
      _wait(() => server.verifyTotp(mfaToken, code)).then(_keep);

  @override
  Future<TokenPair> chooseTenant({required String choiceToken, required String tenantId}) async {
    final pair = await _wait(() => server.chooseTenant(choiceToken, tenantId));
    await tokens.save(pair);
    return pair;
  }

  @override
  Future<Me> restoreSession() async {
    await _refresh();
    return me();
  }

  @override
  Future<Me> me() => _auth(server.me);

  @override
  Future<void> logout() async {
    server.logout(tokens.access, await tokens.refresh());
    await tokens.clear();
  }

  @override
  Future<void> registerDevice({required String platform, required String token}) =>
      _auth((a) => server.registerDevice(a, platform, token));

  @override
  Future<void> unregisterDevice(String token) => _auth((a) => server.unregisterDevice(a, token));

  @override
  Future<HandoffPage> handoffs(HandoffFilter filter, {String? cursor}) =>
      _auth((a) => server.listHandoffs(a, filter));

  @override
  Future<Handoff> assume(String handoffId) => _auth((a) => server.assume(a, handoffId));

  @override
  Future<Handoff> reassign(String handoffId, String userId) =>
      _auth((a) => server.reassign(a, handoffId, userId));

  @override
  Future<Handoff> setOutcome(String handoffId, Outcome outcome, {String? notes}) =>
      _auth((a) => server.setOutcome(a, handoffId, outcome, notes));

  @override
  Future<ConversationDetail> conversation(String conversationId) =>
      _auth((a) => server.conversation(a, conversationId));

  @override
  Future<MessagePage> messages(String conversationId, {String? beforeId}) =>
      _auth((a) => server.messages(a, conversationId, beforeId: beforeId));

  @override
  Future<ChatMessage> sendText(
    String conversationId,
    String text, {
    required String clientId,
  }) async {
    final m = await _auth((a) => server.sendText(a, conversationId, text, clientId));
    if (autoGuestReplies) {
      Timer(const Duration(seconds: 4), () {
        server.simulateGuestMessage(conversationId, 'Perfeito, obrigado pelo retorno!');
      });
    }
    return m;
  }

  @override
  Future<ChatMessage> sendTemplate(String conversationId, String templateName) =>
      _auth((a) => server.sendTemplate(a, conversationId, templateName));

  @override
  Future<ChatMessage> sendPropertyCard(String conversationId, String propertyCode) =>
      _auth((a) => server.sendPropertyCard(a, conversationId, propertyCode));

  @override
  Future<ChatMessage> sendImage(
    String conversationId,
    Uint8List bytes, {
    required String clientId,
    String? caption,
  }) => _auth((a) => server.sendImage(a, conversationId, bytes, clientId, caption: caption));

  @override
  Future<Uint8List> imageBytes(String imageId) => _auth((a) => server.imageBytes(a, imageId));

  @override
  Future<List<MessageTemplate>> templates(String conversationId) =>
      _auth((a) => server.templates(a, conversationId));

  @override
  Future<ConversationDetail> returnToAssistant(String conversationId) =>
      _auth((a) => server.returnToAssistant(a, conversationId));

  @override
  Future<List<Visit>> visits(VisitPeriod period, {required bool mineOnly}) =>
      _auth((a) => server.listVisits(a, period, mineOnly: mineOnly));

  @override
  Future<Visit> confirmVisit(String visitId) => _auth((a) => server.confirmVisit(a, visitId));

  @override
  Future<Visit> declineVisit(String visitId) => _auth((a) => server.declineVisit(a, visitId));

  @override
  Future<CatalogPage> searchProperties(CatalogQuery query) => _auth((a) => server.search(a, query));

  @override
  Future<PropertyDetail> property(String code) => _auth((a) => server.property(a, code));

  @override
  Future<Availability> availability(String code, String month) =>
      _auth((a) => server.availability(a, code, month));

  @override
  Future<DateBlock> createBlock(String code, String startDate, String endDate, {String? note}) =>
      _auth((a) => server.createBlock(a, code, startDate, endDate, note));

  @override
  Future<void> removeBlock(String blockId) => _auth((a) => server.removeBlock(a, blockId));

  @override
  Future<void> confirmDates() => _auth(server.confirmDates);

  @override
  Future<Results> results(ResultsPeriod period) => _auth((a) => server.results(a, period));

  @override
  Future<List<TeamMember>> team() => _auth(server.team);

  @override
  Future<TeamMember> invite({required String name, required String email, required Role role}) =>
      _auth((a) => server.invite(a, name, email, role));

  @override
  Future<void> removeMember(String userId) => _auth((a) => server.removeMember(a, userId));

  @override
  Future<void> revokeSessions(String userId) => _auth((a) => server.revokeSessions(a, userId));

  @override
  Future<TeamMember> setMemberDuty(String userId, DutyStatus status) =>
      _auth((a) => server.setMemberDuty(a, userId, status));

  @override
  Future<Me> setMyDuty(DutyStatus status) => _auth((a) => server.setMyDuty(a, status));

  @override
  Future<TenantSettings> settings() => _auth(server.settings);

  @override
  Future<TenantSettings> setAssistantPaused(bool paused) =>
      _auth((a) => server.setPaused(a, paused));

  @override
  Future<TenantSettings> saveHours(BrokerHours hours) => _auth((a) => server.saveHours(a, hours));

  @override
  Stream<AppEvent> events() {
    try {
      final source = server.events(tokens.access);
      // Como o cliente HTTP: ao assinar, avisa que a ligação abriu.
      return Stream.multi((out) {
        out.add(const AppEvent(AppEvent.linkUp, {}));
        final sub = source.listen(out.add, onError: out.addError, onDone: out.close);
        out.onCancel = sub.cancel;
      }, isBroadcast: true);
    } on ApiException catch (e) {
      return Stream.error(e);
    }
  }
}
