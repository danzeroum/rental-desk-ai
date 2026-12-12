/// Servidor de demonstração em memória: implementa as **regras** do contrato `/api/v1/app/*`
/// (proposta D098) para o app rodar sem backend e para os testes exercitarem as permissões.
///
/// Não é o backend de produção: dados fictícios, sem banco. Cada chamada recebe o access token,
/// como o servidor real, e a imobiliária/papel saem só da sessão (nunca do pedido).
/// Isolamento: toda busca filtra pela imobiliária da sessão; id de outra → `404` (como o RLS).
library;

import 'dart:async';
import 'dart:math';
import 'dart:typed_data';

import '../../core/errors.dart';
import '../../core/format.dart';
import '../../core/media.dart';
import '../models.dart';
import 'demo_seed.dart';

typedef Clock = DateTime Function();

const accessTtl = Duration(minutes: 15);
const refreshTtl = Duration(days: 30);
const mfaTtl = Duration(minutes: 5);
const whatsappWindow = Duration(hours: 24);
const demoTotpCode = '123456';
const demoPassword = 'demo1234';
const maxFailedLogins = 5;
const maxMessageLength = 4096;

/// Retenção das imagens do chat (D101): `MEDIA_RETENTION_DAYS=90` no servidor.
const imageRetention = Duration(days: 90);

class DemoUser {
  DemoUser(this.id, this.name, this.email, {this.isOperator = false});
  final String id, name, email;
  final bool isOperator;
  int failedLogins = 0;
}

class DemoMember {
  DemoMember(this.userId, this.tenantId, this.role, {this.pendingInvite = false});
  final String userId, tenantId;
  Role role;
  DutyStatus duty = DutyStatus.online;
  bool pendingInvite;
}

class DemoTenant {
  DemoTenant(this.id, this.name, this.status, {this.assistantName = 'Assistente virtual'});
  final String id, name, assistantName;
  TenantStatus status;
  bool paused = false;
  int takeoverMinutes = 1440;
  BrokerHours hours = {
    for (var d = 0; d < 7; d++) d: d < 5 ? [('09:00', '18:00')] : [('09:00', '13:00')],
  };
  DateTime? datesUpdatedAt;
  Map<Channel, ChannelHealth> channels = {};
}

class DemoConversation {
  DemoConversation({
    required this.id,
    required this.tenantId,
    required this.channel,
    required this.guestName,
    required this.guestContact,
    this.optedOut = false,
    this.failSends = false,
  });
  final String id, tenantId, guestName;
  final String? guestContact;
  final Channel channel;
  bool optedOut;

  /// Demonstra a falha de entrega no canal (ex.: cliente bloqueou o bot do Telegram).
  bool failSends;
  ConversationStatus status = ConversationStatus.assistant;
  DateTime? mutedUntil;
  DateTime? lastInboundAt;
  final List<ChatMessage> messages = [];
}

class DemoHandoff {
  DemoHandoff({
    required this.id,
    required this.tenantId,
    required this.conversationId,
    required this.reasonLabel,
    required this.summary,
    required this.createdAt,
    this.option,
  });
  final String id, tenantId, conversationId, reasonLabel, summary;
  final DateTime createdAt;
  final HandoffOption? option;
  HandoffStatus status = HandoffStatus.open;
  String? assumedBy;
  DateTime? assumedAt;
  Outcome? outcome;
  String? notes;
  String? visitId;
}

class DemoVisit {
  DemoVisit({
    required this.id,
    required this.tenantId,
    required this.brokerId,
    required this.startsAt,
    required this.propertyCode,
    this.conversationId,
    this.handoffId,
    this.status = VisitStatus.hold,
  });
  final String id, tenantId, brokerId, propertyCode;
  final DateTime startsAt;
  final String? conversationId, handoffId;
  VisitStatus status;
}

class DemoProperty {
  const DemoProperty({
    required this.tenantId,
    required this.code,
    required this.title,
    required this.neighborhood,
    required this.typeLabel,
    required this.bedrooms,
    required this.maxGuests,
    required this.dailyCents,
    this.hasPool = false,
    this.acceptsPets = false,
    this.beachMeters,
    this.notes,
    this.address,
    this.postalCode,
  });
  final String tenantId, code, title, neighborhood, typeLabel;

  /// D101: endereço exato e CEP, só para a equipe e o link do mapa.
  final String? address, postalCode;

  /// Igual a `maps_query` do servidor: endereço + bairro + CEP; sem endereço, título + bairro.
  String get mapsQuery =>
      address == null ? '$title, $neighborhood' : [address!, neighborhood, ?postalCode].join(', ');
  final int bedrooms, maxGuests, dailyCents;
  final bool hasPool, acceptsPets;
  final int? beachMeters;
  final String? notes;

  List<String> get highlights => [
    if (hasPool) 'Piscina',
    if (acceptsPets) 'Aceita pet',
    if (beachMeters != null) '${beachMeters}m da praia',
  ];
}

class DemoBlock {
  DemoBlock(this.id, this.tenantId, this.code, this.start, this.end, this.source, {this.note});
  final String id, tenantId, code;

  /// Datas civis; `end` exclusivo (check-out).
  final DateTime start, end;
  final String source;
  final String? note;
}

/// Imagem guardada na memória da demonstração, por imobiliária (como o disco segregado do
/// servidor). [bytes] some quando a retenção vence.
class DemoImage {
  DemoImage(this.id, this.tenantId, this.conversationId, this.mimeType, this.bytes, this.expiresAt);
  final String id, tenantId, conversationId, mimeType;
  Uint8List? bytes;
  final DateTime expiresAt;
  bool get purged => bytes == null;
}

class _Session {
  _Session(this.userId, this.tenantId, this.familyId);
  final String userId, tenantId, familyId;
}

class _Access {
  _Access(this.session, this.expiresAt);
  final _Session session;
  final DateTime expiresAt;
}

class _Refresh {
  _Refresh(this.session, this.expiresAt);
  final _Session session;
  final DateTime expiresAt;
  bool used = false;
}

class _Pending {
  _Pending(this.userId, this.expiresAt, {this.mfaDone = false});
  final String userId;
  final DateTime expiresAt;
  final bool mfaDone;
}

class _Scoped {
  _Scoped(this.tenantId, this.event, {this.onlyUserId});
  final String tenantId;
  final AppEvent event;
  final String? onlyUserId;
}

/// Contexto resolvido do token: quem, onde e com qual papel.
class Caller {
  Caller(this.user, this.tenant, this.member, this.familyId);
  final DemoUser user;
  final DemoTenant tenant;
  final DemoMember member;
  final String familyId;
  bool get isGestor => member.role == Role.gestor;
}

ApiException _err(int status, String code, String message) =>
    ApiException(code, message, status: status);

class DemoServer {
  DemoServer({Clock? clock, int seed = 7}) : clock = clock ?? DateTime.now, _rnd = Random(seed) {
    seedDemoData(this);
  }

  final Clock clock;
  final Random _rnd;
  int _seq = 0;

  final users = <String, DemoUser>{};
  final members = <DemoMember>[];
  final tenants = <String, DemoTenant>{};
  final conversations = <String, DemoConversation>{};
  final handoffs = <String, DemoHandoff>{};
  final visits = <String, DemoVisit>{};
  final properties = <DemoProperty>[];
  final blocks = <String, DemoBlock>{};

  /// Aparelhos de push por token: dono, plataforma e imobiliária (o `app_device` real tem
  /// `tenant_id`; encerrar sessões numa imobiliária não mexe nos aparelhos da outra).
  final devices = <String, (String userId, String platform, String tenantId)>{};

  /// Trilha (append-only) das ações: o servidor real grava `audit_log` encadeado por hash.
  final audit = <Map<String, Object?>>[];

  final _access = <String, _Access>{};
  final _refresh = <String, _Refresh>{};
  final _revokedFamilies = <String>{};
  final _pending = <String, _Pending>{};
  final _events = StreamController<_Scoped>.broadcast();

  String newId(String prefix) => '${prefix}_${++_seq}';
  String _token(String prefix) =>
      '$prefix.${List.generate(24, (_) => _rnd.nextInt(16).toRadixString(16)).join()}';

  // =========================================================== autenticação

  LoginStep login(String email, String password) {
    final user = users.values.where((u) => u.email == email.trim().toLowerCase()).firstOrNull;
    if (user != null && user.failedLogins >= maxFailedLogins) {
      throw _err(
        423,
        ErrorCodes.accountLocked,
        'Conta bloqueada por muitas tentativas. Aguarde 15 minutos ou fale com o gestor.',
      );
    }
    if (user == null || password != demoPassword) {
      if (user != null) user.failedLogins++;
      throw _err(401, ErrorCodes.invalidCredentials, 'E-mail ou senha incorretos.');
    }
    user.failedLogins = 0;
    if (user.isOperator) {
      throw _err(
        403,
        ErrorCodes.operatorNotAllowed,
        'O app é para as equipes das imobiliárias. O suporte usa o painel web.',
      );
    }
    if (_memberships(user.id).isEmpty) {
      throw _err(403, ErrorCodes.noTenant, 'Sua conta não está ligada a nenhuma imobiliária.');
    }
    final token = _token('mfa');
    _pending[token] = _Pending(user.id, clock().add(mfaTtl));
    return MfaRequired(token);
  }

  LoginStep verifyTotp(String mfaToken, String code) {
    final p = _pending[mfaToken];
    if (p == null || p.mfaDone || clock().isAfter(p.expiresAt)) {
      _pending.remove(mfaToken);
      throw _err(
        401,
        ErrorCodes.mfaExpired,
        'O tempo para digitar o código acabou. Entre de novo.',
      );
    }
    if (code.trim() != demoTotpCode) {
      throw _err(401, ErrorCodes.invalidTotp, 'Código do autenticador incorreto.');
    }
    _pending.remove(mfaToken);
    final options = _memberships(p.userId).where((m) => !m.pendingInvite).toList();
    if (options.length == 1) return _issue(p.userId, options.single.tenantId);
    final choice = _token('choice');
    _pending[choice] = _Pending(p.userId, clock().add(mfaTtl), mfaDone: true);
    return TenantChoiceRequired(choice, [
      for (final m in options)
        TenantChoice(id: m.tenantId, name: tenants[m.tenantId]!.name, role: m.role),
    ]);
  }

  TokenPair chooseTenant(String choiceToken, String tenantId) {
    final p = _pending[choiceToken];
    if (p == null || !p.mfaDone || clock().isAfter(p.expiresAt)) {
      throw _err(401, ErrorCodes.mfaExpired, 'O tempo para escolher acabou. Entre de novo.');
    }
    if (_memberships(p.userId).every((m) => m.tenantId != tenantId)) {
      throw _err(403, ErrorCodes.forbidden, 'Você não faz parte desta imobiliária.');
    }
    _pending.remove(choiceToken);
    return _issue(p.userId, tenantId);
  }

  TokenPair _issue(String userId, String tenantId, {String? familyId}) {
    final session = _Session(userId, tenantId, familyId ?? newId('fam'));
    final access = _token('acc');
    final refresh = _token('ref');
    _access[access] = _Access(session, clock().add(accessTtl));
    _refresh[refresh] = _Refresh(session, clock().add(refreshTtl));
    final caller = _callerFor(session);
    return TokenPair(
      accessToken: access,
      refreshToken: refresh,
      expiresIn: accessTtl.inSeconds,
      me: _me(caller),
    );
  }

  /// Rotação: cada refresh vale uma vez. Reuso de um já usado = roubo provável → revoga a
  /// família inteira e, sem outra sessão ativa da pessoa ali, apaga os aparelhos dela (D103).
  TokenPair refresh(String? token) {
    final r = token == null ? null : _refresh[token];
    if (r == null || clock().isAfter(r.expiresAt)) {
      throw _err(401, ErrorCodes.refreshInvalid, 'Sua sessão venceu. Entre de novo.');
    }
    if (_revokedFamilies.contains(r.session.familyId)) {
      throw _err(401, ErrorCodes.sessionRevoked, 'Sua sessão foi encerrada. Entre de novo.');
    }
    if (r.used) {
      _revokedFamilies.add(r.session.familyId);
      final dropped = _dropDevicesIfIdle(r.session.userId, r.session.tenantId);
      _log('refresh_reuse_detected', r.session.tenantId, {
        'family': r.session.familyId,
        'devices': dropped,
      });
      throw _err(
        401,
        ErrorCodes.refreshReused,
        'Por segurança, encerramos sua sessão. Entre de novo.',
      );
    }
    if (_member(r.session.userId, r.session.tenantId) == null) {
      throw _err(401, ErrorCodes.sessionRevoked, 'Seu acesso a esta imobiliária foi removido.');
    }
    r.used = true;
    return _issue(r.session.userId, r.session.tenantId, familyId: r.session.familyId);
  }

  void logout(String? access, String? refresh) {
    final a = access == null ? null : _access[access];
    final r = refresh == null ? null : _refresh[refresh];
    final session = a?.session ?? r?.session;
    if (session == null) return;
    _revokedFamilies.add(session.familyId);
    _dropDevicesIfIdle(session.userId, session.tenantId); // última sessão: sem push órfão
  }

  bool _hasLiveSession(String userId, String tenantId) => _refresh.values.any(
    (r) =>
        r.session.userId == userId &&
        r.session.tenantId == tenantId &&
        !r.used &&
        !clock().isAfter(r.expiresAt) &&
        !_revokedFamilies.contains(r.session.familyId),
  );

  int _dropDevices(String userId, String tenantId) {
    final before = devices.length;
    devices.removeWhere((_, v) => v.$1 == userId && v.$3 == tenantId);
    return before - devices.length;
  }

  int _dropDevicesIfIdle(String userId, String tenantId) =>
      _hasLiveSession(userId, tenantId) ? 0 : _dropDevices(userId, tenantId);

  Caller authorize(String? access) {
    final a = access == null ? null : _access[access];
    if (a == null || clock().isAfter(a.expiresAt)) {
      throw _err(401, ErrorCodes.unauthenticated, 'Sessão expirada.');
    }
    if (_revokedFamilies.contains(a.session.familyId)) {
      throw _err(401, ErrorCodes.sessionRevoked, 'Sua sessão foi encerrada. Entre de novo.');
    }
    return _callerFor(a.session);
  }

  Caller _callerFor(_Session s) {
    final member = _member(s.userId, s.tenantId);
    if (member == null) {
      _revokedFamilies.add(s.familyId);
      throw _err(401, ErrorCodes.sessionRevoked, 'Seu acesso a esta imobiliária foi removido.');
    }
    return Caller(users[s.userId]!, tenants[s.tenantId]!, member, s.familyId);
  }

  List<DemoMember> _memberships(String userId) => members.where((m) => m.userId == userId).toList();

  DemoMember? _member(String userId, String tenantId) =>
      members.where((m) => m.userId == userId && m.tenantId == tenantId).firstOrNull;

  Me _me(Caller c) => Me(
    user: UserInfo(id: c.user.id, name: c.user.name, email: c.user.email),
    tenant: TenantInfo(
      id: c.tenant.id,
      name: c.tenant.name,
      status: c.tenant.status,
      readOnly: c.tenant.status.outOfService,
      assistantPaused: c.tenant.paused,
      channelAlert: _channelAlert(c.tenant),
    ),
    role: c.member.role,
    duty: c.member.duty,
  );

  Me me(String? access) => _me(authorize(access));

  String? _channelAlert(DemoTenant t) {
    final bad = t.channels.values.where((h) => h.level == ChannelHealthLevel.error);
    if (bad.isEmpty) return null;
    return '${bad.first.channel.label} com problema: o assistente pode não estar recebendo '
        'mensagens. O gestor foi avisado.';
  }

  // =========================================================== guardas

  Caller _mutation(String? access) {
    final c = authorize(access);
    if (c.tenant.status.outOfService) {
      throw _err(
        403,
        ErrorCodes.tenantOutOfService,
        'A imobiliária está ${c.tenant.status.label.toLowerCase()}. O app está em modo somente '
        'leitura.',
      );
    }
    return c;
  }

  void _gestor(Caller c) {
    if (!c.isGestor) {
      throw _err(403, ErrorCodes.forbidden, 'Só o gestor da imobiliária pode fazer isso.');
    }
  }

  void _log(String event, String tenantId, Map<String, Object?> payload) =>
      audit.add({'event': event, 'tenant_id': tenantId, 'at': clock(), ...payload});

  void _emit(String tenantId, String type, Map<String, dynamic> data, {String? onlyUser}) =>
      _events.add(_Scoped(tenantId, AppEvent(type, data), onlyUserId: onlyUser));

  // =========================================================== passagens

  bool _visible(Caller c, DemoHandoff h) =>
      c.isGestor || h.status == HandoffStatus.open || h.assumedBy == c.user.id;

  DemoHandoff _handoffInTenant(Caller c, String id) {
    final h = handoffs[id];
    if (h == null || h.tenantId != c.tenant.id) {
      throw _err(404, ErrorCodes.notFound, 'Passagem não encontrada.');
    }
    return h;
  }

  DemoHandoff _handoff(Caller c, String id) {
    final h = _handoffInTenant(c, id);
    if (!_visible(c, h)) {
      throw _err(403, ErrorCodes.forbidden, 'Esta passagem foi assumida por outra pessoa.');
    }
    return h;
  }

  bool _matches(DemoHandoff h, HandoffFilter f) => switch (f) {
    HandoffFilter.abertas => h.status == HandoffStatus.open,
    HandoffFilter.semDesfecho => h.status == HandoffStatus.assumed && h.outcome == null,
    HandoffFilter.todas => true,
  };

  Handoff toHandoff(Caller c, DemoHandoff h) {
    final conv = conversations[h.conversationId]!;
    final mine = h.assumedBy == c.user.id;
    final assumedUser = h.assumedBy == null ? null : users[h.assumedBy];
    final canContact = c.isGestor || mine;
    final readOnly = c.tenant.status.outOfService;
    final lastSeen = h.assumedAt ?? h.createdAt;
    final unread = conv.messages
        .where((m) => m.sender == SenderType.lead && m.createdAt.isAfter(lastSeen))
        .length;
    return Handoff(
      id: h.id,
      conversationId: h.conversationId,
      status: h.status,
      reasonLabel: h.reasonLabel,
      summary: h.summary,
      channel: conv.channel,
      createdAt: h.createdAt,
      guestName: conv.guestName,
      guestContact: canContact ? conv.guestContact : null,
      assumedBy: assumedUser == null ? null : PersonRef(id: assumedUser.id, name: assumedUser.name),
      assumedByMe: mine,
      assumedAt: h.assumedAt,
      outcome: h.outcome,
      notes: canContact ? h.notes : null,
      optedOut: conv.optedOut,
      unreadCount: h.status == HandoffStatus.open ? 0 : unread,
      option: h.option,
      visitId: h.visitId,
      canSetOutcome: !readOnly && h.status != HandoffStatus.open && (c.isGestor || mine),
      canReply:
          !readOnly &&
          c.tenant.status == TenantStatus.active &&
          h.status == HandoffStatus.assumed &&
          (c.isGestor || mine) &&
          !conv.optedOut,
    );
  }

  HandoffPage listHandoffs(String? access, HandoffFilter filter) {
    final c = authorize(access);
    final visible =
        handoffs.values.where((h) => h.tenantId == c.tenant.id && _visible(c, h)).toList()
          ..sort((a, b) => b.createdAt.compareTo(a.createdAt));
    int count(HandoffFilter f) => visible.where((h) => _matches(h, f)).length;
    return HandoffPage(
      items: [for (final h in visible.where((h) => _matches(h, filter))) toHandoff(c, h)],
      counts: HandoffCounts(
        abertas: count(HandoffFilter.abertas),
        semDesfecho: count(HandoffFilter.semDesfecho),
        todas: visible.length,
      ),
    );
  }

  /// Atômico (o servidor real usa `SELECT … FOR UPDATE`): o segundo a tentar recebe `409`.
  Handoff assume(String? access, String handoffId) {
    final c = _mutation(access);
    // Sem checar visibilidade antes: quem chegou depois precisa do 409 com o nome de quem pegou.
    final h = _handoffInTenant(c, handoffId);
    if (h.status == HandoffStatus.assumed && h.assumedBy == c.user.id) return toHandoff(c, h);
    if (h.status != HandoffStatus.open) {
      final who = users[h.assumedBy]?.name ?? 'outra pessoa';
      throw _err(409, ErrorCodes.handoffAlreadyAssumed, '$who assumiu esta passagem antes.');
    }
    final now = clock();
    h
      ..status = HandoffStatus.assumed
      ..assumedBy = c.user.id
      ..assumedAt = now;
    final conv = conversations[h.conversationId]!
      ..status = ConversationStatus.human
      ..mutedUntil = now.add(Duration(minutes: c.tenant.takeoverMinutes));
    _system(conv, '${c.user.name} assumiu a conversa. O assistente fica em silêncio.');
    _log('handoff_assumed', c.tenant.id, {'handoff_id': h.id, 'via': 'app', 'by': c.user.id});
    _emit(c.tenant.id, AppEvent.handoffUpdated, {
      'handoff_id': h.id,
      'conversation_id': h.conversationId,
    });
    return toHandoff(c, h);
  }

  Handoff reassign(String? access, String handoffId, String userId) {
    final c = _mutation(access);
    _gestor(c);
    final h = _handoff(c, handoffId);
    if (h.status == HandoffStatus.closed) {
      throw _err(409, ErrorCodes.conflict, 'A passagem já foi encerrada.');
    }
    final target = _member(userId, c.tenant.id);
    if (target == null || target.pendingInvite) {
      throw _err(422, ErrorCodes.validation, 'Escolha alguém ativo da equipe.');
    }
    final now = clock();
    h
      ..status = HandoffStatus.assumed
      ..assumedBy = userId
      ..assumedAt = now;
    final conv = conversations[h.conversationId]!
      ..status = ConversationStatus.human
      ..mutedUntil = now.add(Duration(minutes: c.tenant.takeoverMinutes));
    _system(conv, 'Conversa passada para ${users[userId]!.name} por ${c.user.name}.');
    _log('handoff_reassigned', c.tenant.id, {'handoff_id': h.id, 'to': userId, 'by': c.user.id});
    _emit(c.tenant.id, AppEvent.handoffUpdated, {
      'handoff_id': h.id,
      'conversation_id': h.conversationId,
    });
    return toHandoff(c, h);
  }

  Handoff setOutcome(String? access, String handoffId, Outcome outcome, String? notes) {
    final c = _mutation(access);
    final h = _handoff(c, handoffId);
    if (h.status == HandoffStatus.open) {
      throw _err(
        409,
        ErrorCodes.handoffNotAssumed,
        'Assuma a passagem antes de marcar o desfecho.',
      );
    }
    if (!c.isGestor && h.assumedBy != c.user.id) {
      throw _err(
        403,
        ErrorCodes.forbidden,
        'Só quem assumiu a passagem (ou o gestor) marca o desfecho.',
      );
    }
    h
      ..outcome = outcome
      ..notes = (notes?.trim().isEmpty ?? true) ? h.notes : notes!.trim();
    if (outcome != Outcome.pending) h.status = HandoffStatus.closed;
    _log('handoff_outcome', c.tenant.id, {
      'handoff_id': h.id,
      'outcome': outcome.name,
      'as': c.isGestor ? 'gestor' : 'responsavel',
    });
    _emit(c.tenant.id, AppEvent.handoffUpdated, {
      'handoff_id': h.id,
      'conversation_id': h.conversationId,
    });
    return toHandoff(c, h);
  }

  // =========================================================== conversa

  DemoHandoff? _latestHandoff(String conversationId) {
    final list = handoffs.values.where((h) => h.conversationId == conversationId).toList()
      ..sort((a, b) => b.createdAt.compareTo(a.createdAt));
    return list.firstOrNull;
  }

  DemoConversation _conversation(Caller c, String id) {
    final conv = conversations[id];
    if (conv == null || conv.tenantId != c.tenant.id) {
      throw _err(404, ErrorCodes.notFound, 'Conversa não encontrada.');
    }
    final h = _latestHandoff(id);
    if (!c.isGestor && (h == null || !_visible(c, h))) {
      throw _err(403, ErrorCodes.forbidden, 'Esta conversa está com outra pessoa da equipe.');
    }
    return conv;
  }

  WhatsAppWindow _window(DemoConversation conv) {
    if (conv.channel != Channel.whatsapp) {
      return const WhatsAppWindow(applies: false, canSendFreeform: true);
    }
    final expires = conv.lastInboundAt?.add(whatsappWindow);
    return WhatsAppWindow(
      applies: true,
      canSendFreeform: expires != null && clock().isBefore(expires),
      expiresAt: expires,
    );
  }

  String? _replyBlock(Caller c, DemoConversation conv, DemoHandoff? h) {
    if (c.tenant.status.outOfService) {
      return 'Imobiliária ${c.tenant.status.label.toLowerCase()}: somente leitura.';
    }
    if (c.tenant.status != TenantStatus.active) {
      return 'O atendimento ainda não foi ativado (${c.tenant.status.label.toLowerCase()}). '
          'Responda pelo app do WhatsApp Business.';
    }
    if (h == null || h.status == HandoffStatus.open) return 'Assuma a passagem para responder.';
    if (h.status == HandoffStatus.closed) return 'Passagem encerrada.';
    if (!c.isGestor && h.assumedBy != c.user.id) return 'Conversa assumida por outra pessoa.';
    if (conv.optedOut) return optedOutMessage;
    return null;
  }

  ConversationDetail conversation(String? access, String id) {
    final c = authorize(access);
    final conv = _conversation(c, id);
    final h = _latestHandoff(id);
    final block = _replyBlock(c, conv, h);
    final canContact = c.isGestor || h?.assumedBy == c.user.id;
    final muted = conv.mutedUntil != null && clock().isBefore(conv.mutedUntil!);
    return ConversationDetail(
      id: conv.id,
      channel: conv.channel,
      status: muted ? ConversationStatus.human : ConversationStatus.assistant,
      guestName: conv.guestName,
      window: _window(conv),
      handoff: h == null ? null : toHandoff(c, h),
      mutedUntil: muted ? conv.mutedUntil : null,
      guestContact: canContact ? conv.guestContact : null,
      optedOut: conv.optedOut,
      canReply: block == null,
      replyBlockReason: block,
    );
  }

  MessagePage messages(String? access, String id, {String? beforeId, int limit = 50}) {
    final c = authorize(access);
    final conv = _conversation(c, id);
    var all = conv.messages;
    if (beforeId != null) {
      final idx = all.indexWhere((m) => m.id == beforeId);
      all = idx < 0 ? const [] : all.sublist(0, idx);
    }
    final start = max(0, all.length - limit);
    return MessagePage(items: all.sublist(start), hasMore: start > 0);
  }

  ChatMessage _system(DemoConversation conv, String text) {
    final m = ChatMessage(
      id: newId('msg'),
      sender: SenderType.system,
      text: text,
      createdAt: clock(),
    );
    conv.messages.add(m);
    return m;
  }

  (Caller, DemoConversation) _replyGuard(String? access, String conversationId) {
    final c = _mutation(access);
    final conv = _conversation(c, conversationId);
    if (c.tenant.status != TenantStatus.active) {
      throw _err(
        409,
        ErrorCodes.tenantNotActive,
        'O atendimento pelo Assistente Certo ainda não foi ativado nesta imobiliária.',
      );
    }
    final h = _latestHandoff(conversationId);
    if (h == null || h.status == HandoffStatus.open) {
      throw _err(409, ErrorCodes.handoffNotAssumed, 'Assuma a passagem para responder.');
    }
    if (h.status == HandoffStatus.closed) {
      throw _err(409, ErrorCodes.conflict, 'Passagem encerrada. Peça ao gestor para reabrir.');
    }
    if (!c.isGestor && h.assumedBy != c.user.id) {
      throw _err(403, ErrorCodes.forbidden, 'Esta conversa está com outra pessoa da equipe.');
    }
    if (conv.optedOut) throw _err(409, ErrorCodes.conflict, optedOutMessage);
    return (c, conv);
  }

  /// Regra do painel (a mais restritiva, D098): nada sai para quem pediu PARAR.
  static const optedOutMessage =
      'O cliente pediu para não receber mensagens (PARAR). Não é possível enviar por aqui.';

  void _requireWindow(DemoConversation conv) {
    if (!_window(conv).canSendFreeform) {
      throw _err(
        422,
        ErrorCodes.whatsappWindowExpired,
        'Passaram 24 h da última mensagem do cliente. No WhatsApp, agora só sai mensagem '
        'aprovada (template).',
      );
    }
  }

  ChatMessage _deliver(
    Caller c,
    DemoConversation conv,
    String text, {
    String kind = 'text',
    ChatImage? image,
  }) {
    final now = clock();
    final failed = conv.failSends;
    final m = ChatMessage(
      id: newId('msg'),
      sender: SenderType.agent,
      text: text,
      createdAt: now,
      kind: kind,
      senderName: c.user.name,
      delivery: failed ? DeliveryStatus.failed : DeliveryStatus.sent,
      deliveryError: failed ? 'O cliente bloqueou o bot do Telegram.' : null,
      image: image,
    );
    conv.messages.add(m);
    conv
      ..status = ConversationStatus.human
      ..mutedUntil = now.add(Duration(minutes: c.tenant.takeoverMinutes));
    _log('human_reply', c.tenant.id, {
      'conversation_id': conv.id,
      'message_id': m.id,
      'kind': kind,
      'delivery': m.delivery!.name,
    });
    _emit(c.tenant.id, AppEvent.messageNew, {
      'conversation_id': conv.id,
      'message_id': m.id,
      'from': 'agent',
    });
    return m;
  }

  final _clientIds = <String, ChatMessage>{};

  ChatMessage sendText(String? access, String conversationId, String text, String clientId) {
    final (c, conv) = _replyGuard(access, conversationId);
    final previous = _clientIds['${c.tenant.id}:$clientId'];
    if (previous != null) return previous; // repetição do mesmo envio (rede instável)
    final clean = text.trim();
    if (clean.isEmpty) throw _err(422, ErrorCodes.validation, 'Escreva a mensagem.');
    if (clean.length > maxMessageLength) {
      throw _err(422, ErrorCodes.validation, 'Mensagem longa demais (até 4.096 caracteres).');
    }
    _requireWindow(conv);
    return _clientIds['${c.tenant.id}:$clientId'] = _deliver(c, conv, clean);
  }

  final images = <String, DemoImage>{};

  /// D101: mesmas regras do texto (papel, estado, PARAR, janela de 24 h, `client_id`), mais
  /// tipo pelos magic bytes e 5 MB. A demonstração não reescreve a imagem (o servidor tira o
  /// EXIF); ela só fica na memória.
  ChatMessage sendImage(
    String? access,
    String conversationId,
    Uint8List bytes,
    String clientId, {
    String? caption,
  }) {
    final (c, conv) = _replyGuard(access, conversationId);
    final previous = _clientIds['${c.tenant.id}:$clientId'];
    if (previous != null) return previous;
    final text = (caption ?? '').trim();
    if (text.length > maxCaptionLength) {
      throw _err(422, ErrorCodes.validation, 'Legenda longa demais (até 1.024 caracteres).');
    }
    _requireWindow(conv);
    if (bytes.isEmpty) throw _err(422, ErrorCodes.validation, 'A imagem está vazia.');
    if (bytes.length > maxImageBytes) {
      throw _err(413, ErrorCodes.mediaTooLarge, 'A imagem passa de 5 MB. Escolha uma menor.');
    }
    final mime = sniffImage(bytes);
    if (mime == null) {
      throw _err(415, ErrorCodes.mediaUnsupportedType, 'Envie uma foto JPEG, PNG ou WebP.');
    }
    final id = newId('img');
    images[id] = DemoImage(
      id,
      c.tenant.id,
      conv.id,
      mime,
      Uint8List.fromList(bytes),
      clock().add(imageRetention),
    );
    final image = ChatImage(
      id: id,
      mimeType: mime,
      sizeBytes: bytes.length,
      url: '/api/v1/app/midias/$id',
    );
    return _clientIds['${c.tenant.id}:$clientId'] = _deliver(
      c,
      conv,
      text,
      kind: 'image',
      image: image,
    );
  }

  /// Bytes da imagem: só quem lê a conversa; outra imobiliária → 404; expurgada → 410.
  Uint8List imageBytes(String? access, String imageId) {
    final c = authorize(access);
    final image = images[imageId];
    if (image == null || image.tenantId != c.tenant.id) {
      throw _err(404, ErrorCodes.notFound, 'Imagem não encontrada.');
    }
    _conversation(c, image.conversationId);
    final bytes = image.bytes;
    if (bytes == null) {
      throw _err(410, ErrorCodes.mediaPurged, '$purgedImageNotice.');
    }
    return bytes;
  }

  /// Rotina de retenção (no servidor, o job `expurgo_midias`): apaga os bytes vencidos e marca
  /// a mensagem como expirada. Devolve quantas imagens saíram.
  int purgeExpiredImages() {
    final now = clock();
    final byTenant = <String, int>{};
    for (final image in images.values) {
      if (image.purged || now.isBefore(image.expiresAt)) continue;
      image.bytes = null;
      byTenant.update(image.tenantId, (n) => n + 1, ifAbsent: () => 1);
      final conv = conversations[image.conversationId];
      if (conv == null) continue;
      final index = conv.messages.indexWhere((m) => m.image?.id == image.id);
      if (index < 0) continue;
      final m = conv.messages[index];
      conv.messages[index] = ChatMessage.fromJson({
        ...m.toJson(),
        'image': {...m.image!.toJson(), 'expired': true},
      });
    }
    byTenant.forEach((tenant, n) => _log('media_purged', tenant, {'images': n}));
    return byTenant.values.fold(0, (a, b) => a + b);
  }

  List<MessageTemplate> templates(String? access, String conversationId) {
    final c = authorize(access);
    final conv = _conversation(c, conversationId);
    if (conv.channel != Channel.whatsapp) return const [];
    return [
      // Mesmos modelos do servidor (`app/domain/guest_templates.py`).
      MessageTemplate(
        name: 'retomada_atendimento',
        label: 'Retomar o atendimento',
        preview:
            'Olá! Aqui é da ${c.tenant.name}. Vimos sua mensagem e queremos continuar seu '
            'atendimento. Podemos falar por aqui?',
      ),
      MessageTemplate(
        name: 'retomada_visita',
        label: 'Combinar a visita',
        preview:
            'Olá! Aqui é da ${c.tenant.name}. Queremos combinar a sua visita. Responda esta '
            'mensagem para escolhermos o melhor horário.',
      ),
    ];
  }

  ChatMessage sendTemplate(String? access, String conversationId, String name) {
    final (c, conv) = _replyGuard(access, conversationId);
    final tpl = templates(access, conversationId).where((t) => t.name == name).firstOrNull;
    if (tpl == null) throw _err(422, ErrorCodes.validation, 'Template não aprovado.');
    return _deliver(c, conv, tpl.preview, kind: 'template');
  }

  /// Ficha do imóvel: texto montado por template (nunca pelo LLM nem pelo app). Vai ao cliente
  /// como texto comum (`kind: text`), igual ao servidor.
  ChatMessage sendPropertyCard(String? access, String conversationId, String code) {
    final (c, conv) = _replyGuard(access, conversationId);
    final p = _property(c, code);
    _requireWindow(conv);
    final text = [...fichaLines(p), 'Valores sujeitos à confirmação do corretor.'].join('\n');
    return _deliver(c, conv, text);
  }

  ConversationDetail returnToAssistant(String? access, String conversationId) {
    final c = _mutation(access);
    final conv = _conversation(c, conversationId);
    final h = _latestHandoff(conversationId);
    if (!c.isGestor && h?.assumedBy != c.user.id) {
      throw _err(
        403,
        ErrorCodes.forbidden,
        'Só quem assumiu a conversa ou o gestor pode devolvê-la.',
      );
    }
    conv
      ..status = ConversationStatus.assistant
      ..mutedUntil = null;
    _system(conv, '${c.user.name} devolveu a conversa ao assistente.');
    _log('assistant_resumed', c.tenant.id, {'conversation_id': conv.id, 'by': c.user.id});
    _emit(c.tenant.id, AppEvent.handoffUpdated, {
      'handoff_id': h?.id,
      'conversation_id': conversationId,
    });
    return conversation(access, conversationId);
  }

  // =========================================================== agenda

  Visit _toVisit(Caller c, DemoVisit v) {
    final p = properties
        .where((p) => p.tenantId == v.tenantId && p.code == v.propertyCode)
        .firstOrNull;
    final conv = v.conversationId == null ? null : conversations[v.conversationId];
    final broker = users[v.brokerId]!;
    final mine = v.brokerId == c.user.id;
    return Visit(
      id: v.id,
      startsAt: v.startsAt,
      endsAt: v.startsAt.add(const Duration(minutes: 45)),
      status: v.status,
      broker: PersonRef(id: broker.id, name: broker.name),
      propertyCode: v.propertyCode,
      propertyTitle: p?.title,
      neighborhood: p?.neighborhood,
      mapsQuery: p?.mapsQuery,
      address: p?.address,
      postalCode: p?.postalCode,
      holdExpiresAt: v.status == VisitStatus.hold
          ? v.startsAt.subtract(const Duration(hours: 2))
          : null,
      conversationId: v.conversationId,
      handoffId: v.handoffId,
      guestName: (c.isGestor || mine) ? conv?.guestName : null,
      canAct: !c.tenant.status.outOfService && v.status == VisitStatus.hold && (c.isGestor || mine),
    );
  }

  List<Visit> listVisits(String? access, VisitPeriod period, {required bool mineOnly}) {
    final c = authorize(access);
    final today = saoPauloDate(clock());
    final end = today.add(Duration(days: period == VisitPeriod.hoje ? 1 : 7));
    final onlyMine = mineOnly || !c.isGestor;
    final list = visits.values.where((v) {
      final d = saoPauloDate(v.startsAt);
      return v.tenantId == c.tenant.id &&
          !d.isBefore(today) &&
          d.isBefore(end) &&
          (!onlyMine || v.brokerId == c.user.id);
    }).toList()..sort((a, b) => a.startsAt.compareTo(b.startsAt));
    return [for (final v in list) _toVisit(c, v)];
  }

  Visit _actOnVisit(String? access, String id, VisitStatus to) {
    final c = _mutation(access);
    final v = visits[id];
    if (v == null || v.tenantId != c.tenant.id) {
      throw _err(404, ErrorCodes.notFound, 'Visita não encontrada.');
    }
    if (!c.isGestor && v.brokerId != c.user.id) {
      throw _err(403, ErrorCodes.forbidden, 'Esta visita é de outro corretor.');
    }
    if (v.status != VisitStatus.hold) {
      throw _err(409, ErrorCodes.conflict, 'A visita já está ${v.status.label.toLowerCase()}.');
    }
    v.status = to;
    _log('visit_${to.name}', c.tenant.id, {'visit_id': id, 'by': c.user.id});
    _emit(c.tenant.id, AppEvent.visitUpdated, {'visit_id': id});
    return _toVisit(c, v);
  }

  Visit confirmVisit(String? access, String id) => _actOnVisit(access, id, VisitStatus.confirmed);
  Visit declineVisit(String? access, String id) => _actOnVisit(access, id, VisitStatus.cancelled);

  // =========================================================== catálogo e datas

  static String fold(String s) {
    const from = 'áàâãäéèêëíìîïóòôõöúùûüçÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ';
    const to = 'aaaaaeeeeiiiiooooouuuucAAAAAEEEEIIIIOOOOOUUUUC';
    final b = StringBuffer();
    for (final ch in s.split('')) {
      final i = from.indexOf(ch);
      b.write(i < 0 ? ch : to[i]);
    }
    return b.toString().toLowerCase();
  }

  static List<String> fichaLines(DemoProperty p) => [
    '${p.code} · ${p.title}',
    '${p.typeLabel} em ${p.neighborhood} · ${plural(p.bedrooms, 'quarto', 'quartos')} · '
        'até ${plural(p.maxGuests, 'pessoa', 'pessoas')}',
    if (p.highlights.isNotEmpty) p.highlights.join(' · '),
    'Diárias a partir de ${brl(p.dailyCents)}',
  ];

  PropertySummary _summary(DemoProperty p) => PropertySummary(
    code: p.code,
    title: p.title,
    neighborhood: p.neighborhood,
    typeLabel: p.typeLabel,
    bedrooms: p.bedrooms,
    maxGuests: p.maxGuests,
    priceLabel: 'Diárias a partir de ${brl(p.dailyCents)}',
    modalities: const ['temporada'],
    highlights: p.highlights,
    address: p.address,
    postalCode: p.postalCode,
  );

  DemoProperty _property(Caller c, String code) {
    final p = properties
        .where((p) => p.tenantId == c.tenant.id && p.code == code.toUpperCase())
        .firstOrNull;
    if (p == null) throw _err(404, ErrorCodes.notFound, 'Imóvel $code não encontrado.');
    return p;
  }

  CatalogPage search(String? access, CatalogQuery q) {
    final c = authorize(access);
    final mine = properties.where((p) => p.tenantId == c.tenant.id).toList();
    final text = fold(q.text.trim());
    final items = mine.where((p) {
      if (text.isNotEmpty && !fold('${p.code} ${p.title} ${p.neighborhood}').contains(text)) {
        return false;
      }
      if (q.neighborhood != null && p.neighborhood != q.neighborhood) return false;
      if (q.minBedrooms != null && p.bedrooms < q.minBedrooms!) return false;
      if (q.maxPriceCents != null && p.dailyCents > q.maxPriceCents!) return false;
      return true;
    }).toList()..sort((a, b) => a.code.compareTo(b.code));
    final hoods = {for (final p in mine) p.neighborhood}.toList()..sort();
    return CatalogPage(items: [for (final p in items) _summary(p)], neighborhoods: hoods);
  }

  PropertyDetail property(String? access, String code) {
    final c = authorize(access);
    final p = _property(c, code);
    return PropertyDetail(
      summary: _summary(p),
      fichaLines: fichaLines(p),
      photosUrl: 'https://exemplo.invalid/fotos/${p.code}',
      notes: p.notes,
    );
  }

  bool _stale(DemoTenant t) =>
      t.datesUpdatedAt == null || clock().difference(t.datesUpdatedAt!) > const Duration(hours: 24);

  Availability availability(String? access, String code, String month) {
    final c = authorize(access);
    final p = _property(c, code);
    final parts = month.split('-').map(int.parse).toList();
    final first = DateTime.utc(parts[0], parts[1]);
    final next = DateTime.utc(parts[0], parts[1] + 1);
    final mine = blocks.values.where((b) => b.tenantId == c.tenant.id && b.code == p.code);
    final days = <String, DayStatus>{};
    for (var d = first; d.isBefore(next); d = d.add(const Duration(days: 1))) {
      final blocked = mine.any((b) => !d.isBefore(b.start) && d.isBefore(b.end));
      days[isoDate(d)] = blocked ? DayStatus.blocked : DayStatus.free;
    }
    final gestorEdits = c.isGestor && !c.tenant.status.outOfService;
    return Availability(
      code: p.code,
      month: month,
      days: days,
      blocks: [
        for (final b in mine.where((b) => b.start.isBefore(next) && b.end.isAfter(first)))
          DateBlock(
            id: b.id,
            startDate: isoDate(b.start),
            endDate: isoDate(b.end),
            sourceLabel: _sourceLabel(b.source),
            note: b.note,
            canRemove: gestorEdits && b.source == 'panel',
          ),
      ],
      stale: _stale(c.tenant),
      updatedAt: c.tenant.datesUpdatedAt,
      canBlock: gestorEdits,
    );
  }

  static String _sourceLabel(String s) => switch (s) {
    'panel' => 'Bloqueio manual',
    'ical' => 'Calendário externo (iCal)',
    'spreadsheet' => 'Planilha',
    _ => 'Outro',
  };

  DateBlock createBlock(String? access, String code, String start, String end, String? note) {
    final c = _mutation(access);
    _gestor(c);
    final p = _property(c, code);
    final s = parseDate(start);
    final e = parseDate(end);
    if (!s.isBefore(e)) {
      throw _err(422, ErrorCodes.validation, 'A saída precisa ser depois da entrada.');
    }
    final clash = blocks.values.any(
      (b) =>
          b.tenantId == c.tenant.id && b.code == p.code && s.isBefore(b.end) && e.isAfter(b.start),
    );
    if (clash) throw _err(409, ErrorCodes.conflict, 'Já existe bloqueio nessas datas.');
    final b = DemoBlock(
      newId('blk'),
      c.tenant.id,
      p.code,
      s,
      e,
      'panel',
      note: (note?.trim().isEmpty ?? true) ? null : note!.trim(),
    );
    blocks[b.id] = b;
    _log('block_created', c.tenant.id, {'code': p.code, 'start': start, 'end': end});
    return DateBlock(
      id: b.id,
      startDate: start,
      endDate: end,
      sourceLabel: _sourceLabel('panel'),
      note: b.note,
      canRemove: true,
    );
  }

  void removeBlock(String? access, String id) {
    final c = _mutation(access);
    _gestor(c);
    final b = blocks[id];
    if (b == null || b.tenantId != c.tenant.id) {
      throw _err(404, ErrorCodes.notFound, 'Bloqueio não encontrado.');
    }
    if (b.source != 'panel') {
      throw _err(
        409,
        ErrorCodes.conflict,
        'Este bloqueio vem da planilha ou do calendário; altere na origem.',
      );
    }
    blocks.remove(id);
    _log('block_removed', c.tenant.id, {'block_id': id});
  }

  void confirmDates(String? access) {
    final c = _mutation(access);
    _gestor(c);
    c.tenant.datesUpdatedAt = clock();
    _log('dates_confirmed', c.tenant.id, {'by': c.user.id});
  }

  // =========================================================== resultados

  Results results(String? access, ResultsPeriod period) {
    final c = authorize(access);
    final days = switch (period) {
      ResultsPeriod.hoje => 1,
      ResultsPeriod.d7 => 7,
      ResultsPeriod.d30 => 30,
    };
    final today = saoPauloDate(clock());
    final first = today.subtract(Duration(days: days - 1));
    final inRange = handoffs.values.where(
      (h) => h.tenantId == c.tenant.id && !saoPauloDate(h.createdAt).isBefore(first),
    );
    final scoped = c.isGestor ? inRange : inRange.where((h) => h.assumedBy == c.user.id);
    int n(bool Function(DemoHandoff) f) => scoped.where(f).length;
    final waits = [
      for (final h in scoped)
        if (h.assumedAt != null) h.assumedAt!.difference(h.createdAt).inMinutes,
    ];
    final team = <TeamMetric>[];
    if (c.isGestor) {
      for (final m in members.where((m) => m.tenantId == c.tenant.id && !m.pendingInvite)) {
        final mine = inRange.where((h) => h.assumedBy == m.userId).toList();
        final w = [for (final h in mine) h.assumedAt!.difference(h.createdAt).inMinutes];
        team.add(
          TeamMetric(
            user: PersonRef(id: m.userId, name: users[m.userId]!.name),
            handoffs: mine.length,
            won: mine.where((h) => h.outcome == Outcome.won).length,
            lost: mine.where((h) => h.outcome == Outcome.lost).length,
            avgResponseMinutes: w.isEmpty ? null : w.reduce((a, b) => a + b) ~/ w.length,
          ),
        );
      }
      team.sort((a, b) => b.won.compareTo(a.won));
    }
    final conversationsInRange = conversations.values.where(
      (cv) =>
          cv.tenantId == c.tenant.id &&
          cv.messages.isNotEmpty &&
          !saoPauloDate(cv.messages.first.createdAt).isBefore(first),
    );
    return Results(
      scope: c.isGestor ? 'tenant' : 'me',
      rangeLabel: days == 1 ? 'Hoje, ${dateBr(today)}' : '${dateBr(first)} a ${dateBr(today)}',
      contacts: c.isGestor ? conversationsInRange.length : 0,
      handoffs: scoped.length,
      openHandoffs: c.isGestor ? n((h) => h.status == HandoffStatus.open) : 0,
      won: n((h) => h.outcome == Outcome.won),
      lost: n((h) => h.outcome == Outcome.lost),
      pending: n(
        (h) =>
            h.status == HandoffStatus.assumed &&
            h.outcome != Outcome.won &&
            h.outcome != Outcome.lost,
      ),
      avgWaitMinutes: waits.isEmpty ? null : waits.reduce((a, b) => a + b) ~/ waits.length,
      team: team,
    );
  }

  // =========================================================== equipe e configurações

  TeamMember _toMember(Caller c, DemoMember m) {
    final u = users[m.userId]!;
    return TeamMember(
      id: u.id,
      name: u.name,
      email: u.email,
      role: m.role,
      duty: m.duty,
      active: !m.pendingInvite,
      pendingInvite: m.pendingInvite,
      isMe: u.id == c.user.id,
    );
  }

  List<TeamMember> team(String? access) {
    final c = authorize(access);
    _gestor(c);
    return [for (final m in members.where((m) => m.tenantId == c.tenant.id)) _toMember(c, m)]
      ..sort((a, b) => a.name.compareTo(b.name));
  }

  TeamMember invite(String? access, String name, String email, Role role) {
    final c = _mutation(access);
    _gestor(c);
    final e = email.trim().toLowerCase();
    if (name.trim().isEmpty || !RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(e)) {
      throw _err(422, ErrorCodes.validation, 'Informe nome e um e-mail válido.');
    }
    var user = users.values.where((u) => u.email == e).firstOrNull;
    if (user != null && _member(user.id, c.tenant.id) != null) {
      throw _err(409, ErrorCodes.conflict, '$e já faz parte da equipe.');
    }
    if (user == null) {
      final id = newId('usr');
      user = users[id] = DemoUser(id, name.trim(), e);
    }
    final m = DemoMember(user.id, c.tenant.id, role, pendingInvite: true);
    members.add(m);
    _log('member_added', c.tenant.id, {'user_id': user.id, 'role': role.name, 'by': c.user.id});
    return _toMember(c, m);
  }

  /// Encerra as sessões da pessoa **nesta imobiliária** e apaga os aparelhos de push dela aqui
  /// (D103). Devolve quantos aparelhos saíram (a trilha guarda só a contagem).
  int _revokeUser(String userId, String tenantId) {
    bool mine(_Session s) => s.userId == userId && s.tenantId == tenantId;
    for (final a in _access.values.where((a) => mine(a.session))) {
      _revokedFamilies.add(a.session.familyId);
    }
    for (final r in _refresh.values.where((r) => mine(r.session))) {
      _revokedFamilies.add(r.session.familyId);
    }
    return _dropDevices(userId, tenantId);
  }

  void removeMember(String? access, String userId) {
    final c = _mutation(access);
    _gestor(c);
    if (userId == c.user.id) {
      throw _err(422, ErrorCodes.validation, 'Você não pode remover a si mesmo.');
    }
    final m = _member(userId, c.tenant.id);
    if (m == null) throw _err(404, ErrorCodes.notFound, 'Pessoa não encontrada na equipe.');
    members.remove(m);
    _revokeUser(userId, c.tenant.id);
    _emit(c.tenant.id, AppEvent.sessionRevoked, {}, onlyUser: userId);
    _log('member_removed', c.tenant.id, {'user_id': userId, 'by': c.user.id});
  }

  void revokeSessions(String? access, String userId) {
    final c = _mutation(access);
    _gestor(c);
    if (_member(userId, c.tenant.id) == null) {
      throw _err(404, ErrorCodes.notFound, 'Pessoa não encontrada na equipe.');
    }
    final dropped = _revokeUser(userId, c.tenant.id);
    _emit(c.tenant.id, AppEvent.sessionRevoked, {}, onlyUser: userId);
    _log('sessions_revoked', c.tenant.id, {'user_id': userId, 'by': c.user.id, 'devices': dropped});
  }

  TeamMember setMemberDuty(String? access, String userId, DutyStatus s) {
    final c = _mutation(access);
    _gestor(c);
    final m = _member(userId, c.tenant.id);
    if (m == null) throw _err(404, ErrorCodes.notFound, 'Pessoa não encontrada na equipe.');
    m.duty = s;
    _log('duty_changed', c.tenant.id, {'user_id': userId, 'status': s.name, 'by': c.user.id});
    return _toMember(c, m);
  }

  Me setMyDuty(String? access, DutyStatus s) {
    final c = _mutation(access);
    c.member.duty = s;
    _log('duty_changed', c.tenant.id, {'user_id': c.user.id, 'status': s.name});
    return _me(c);
  }

  TenantSettings _settings(DemoTenant t) => TenantSettings(
    assistantPaused: t.paused,
    assistantName: t.assistantName,
    hours: t.hours,
    humanTakeoverMinutes: t.takeoverMinutes,
    channels: t.channels.values.toList(),
  );

  TenantSettings settings(String? access) {
    final c = authorize(access);
    _gestor(c);
    return _settings(c.tenant);
  }

  TenantSettings setPaused(String? access, bool paused) {
    final c = _mutation(access);
    _gestor(c);
    c.tenant.paused = paused;
    _log('assistant_paused', c.tenant.id, {'paused': paused, 'by': c.user.id});
    _emit(c.tenant.id, AppEvent.tenantStatus, {'assistant_paused': paused});
    return _settings(c.tenant);
  }

  static final _hhmm = RegExp(r'^([01]\d|2[0-3]):[0-5]\d$');

  TenantSettings saveHours(String? access, BrokerHours hours) {
    final c = _mutation(access);
    _gestor(c);
    for (final shifts in hours.values) {
      for (final (start, end) in shifts) {
        if (!_hhmm.hasMatch(start) || !_hhmm.hasMatch(end) || start.compareTo(end) >= 0) {
          throw _err(
            422,
            ErrorCodes.validation,
            'Horário inválido: use HH:MM e o fim depois do início.',
          );
        }
      }
    }
    c.tenant.hours = {for (var d = 0; d < 7; d++) d: List.of(hours[d] ?? const [])};
    _log('settings_changed', c.tenant.id, {'field': 'broker_hours', 'by': c.user.id});
    return _settings(c.tenant);
  }

  // =========================================================== push e tempo real

  void registerDevice(String? access, String platform, String token) {
    final c = authorize(access);
    if (!const {'android', 'ios', 'macos'}.contains(platform)) {
      throw _err(422, ErrorCodes.validation, 'Plataforma inválida.');
    }
    devices[token] = (c.user.id, platform, c.tenant.id);
  }

  void unregisterDevice(String? access, String token) {
    final c = authorize(access);
    if (devices[token]?.$1 == c.user.id) devices.remove(token);
  }

  /// Eventos da imobiliária da sessão; para o corretor, só o que está no escopo dele.
  Stream<AppEvent> events(String? access) {
    final c = authorize(access);
    return _events.stream
        .where((s) {
          if (s.tenantId != c.tenant.id) return false;
          if (s.onlyUserId != null) return s.onlyUserId == c.user.id;
          if (c.isGestor) return true;
          final h = s.event.handoffId == null ? null : handoffs[s.event.handoffId];
          final conv = s.event.conversationId;
          final latest = h ?? (conv == null ? null : _latestHandoff(conv));
          return latest == null || _visible(c, latest);
        })
        .map((s) => s.event);
  }

  // =========================================================== simulação (só demonstração)

  /// Nova mensagem do cliente (como se tivesse chegado pelo webhook).
  ChatMessage simulateGuestMessage(String conversationId, String text) {
    final conv = conversations[conversationId]!;
    final m = ChatMessage(
      id: newId('msg'),
      sender: SenderType.lead,
      text: text,
      createdAt: clock(),
    );
    conv
      ..messages.add(m)
      ..lastInboundAt = m.createdAt;
    _emit(conv.tenantId, AppEvent.messageNew, {
      'conversation_id': conv.id,
      'message_id': m.id,
      'from': 'lead',
    });
    return m;
  }

  /// D102: imagem do cliente (como o worker faria depois de baixar e limpar). Bytes que não
  /// são JPEG/PNG/WebP ou passam de 5 MB viram "não recebida"; `bytes == null` é um arquivo que
  /// o sistema não abre (vídeo, documento…).
  ChatMessage simulateGuestImage(String conversationId, Uint8List? bytes, {String caption = ''}) {
    final conv = conversations[conversationId]!;
    ChatImage? image;
    String? status;
    if (bytes != null) {
      final mime = sniffImage(bytes);
      status = mime == null || bytes.length > maxImageBytes ? 'not_received' : 'received';
      if (status == 'received') {
        final id = newId('img');
        images[id] = DemoImage(
          id,
          conv.tenantId,
          conv.id,
          mime!,
          Uint8List.fromList(bytes),
          clock().add(imageRetention),
        );
        image = ChatImage(
          id: id,
          mimeType: mime,
          sizeBytes: bytes.length,
          url: '/api/v1/app/midias/$id',
        );
      }
    }
    final m = ChatMessage(
      id: newId('msg'),
      sender: SenderType.lead,
      text: caption,
      createdAt: clock(),
      kind: bytes == null ? 'media' : 'image',
      image: image,
      imageStatus: status,
    );
    conv
      ..messages.add(m)
      ..lastInboundAt = m.createdAt;
    _emit(conv.tenantId, AppEvent.messageNew, {
      'conversation_id': conv.id,
      'message_id': m.id,
      'from': 'lead',
    });
    return m;
  }

  /// Nova passagem: o assistente conversou e chamou a equipe.
  DemoHandoff simulateNewHandoff(String tenantId) {
    final h = seedSimulatedHandoff(this, tenantId);
    _emit(tenantId, AppEvent.handoffCreated, {
      'handoff_id': h.id,
      'conversation_id': h.conversationId,
    });
    return h;
  }

  /// Demonstra a queda da ligação em tempo real (a faixa "Tentar agora" aparece no app).
  void simulateLinkDrop(String tenantId) => _emit(tenantId, AppEvent.linkDown, const {});

  void setTenantStatus(String tenantId, TenantStatus status) {
    tenants[tenantId]!.status = status;
    _emit(tenantId, AppEvent.tenantStatus, {'status': status.name});
  }
}
