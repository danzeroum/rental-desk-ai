/// Modelos do contrato `/api/v1/app/*` (ver `mobile/docs/contrato-api.md` e
/// `mobile/openapi/app-v1.yaml`). Imutáveis, com `fromJson`/`toJson` escritos à mão (DM-002).
///
/// Valores fechados usam os mesmos nomes do backend (`app/models/enums.py`): papel
/// `gestor`/`corretor`, passagem `open`/`assumed`/`closed`, desfecho `won`/`lost`/`pending`.
library;

DateTime? _dt(Object? v) => v == null ? null : DateTime.parse(v as String).toUtc();
DateTime _dtReq(Object? v) => DateTime.parse(v as String).toUtc();
String? _iso(DateTime? v) => v?.toUtc().toIso8601String();
List<T> _list<T>(Object? v, T Function(Map<String, dynamic>) f) =>
    ((v as List?) ?? const []).map((e) => f(e as Map<String, dynamic>)).toList();

// ------------------------------------------------------------------ papéis e sessão

enum Role {
  gestor,
  corretor;

  static Role parse(String v) => Role.values.firstWhere((r) => r.name == v);
  String get label => this == Role.gestor ? 'Gestor' : 'Corretor';
}

enum DutyStatus {
  online,
  pausa;

  static DutyStatus parse(String? v) => v == 'pausa' ? DutyStatus.pausa : DutyStatus.online;
  String get label => this == DutyStatus.online ? 'Disponível' : 'Em pausa';
}

/// Situação da imobiliária (`TenantStatus`). Suspensa e arquivada = fora de serviço (D097).
enum TenantStatus {
  onboarding,
  shadow,
  active,
  suspended,
  archived;

  static TenantStatus parse(String v) => TenantStatus.values.firstWhere((s) => s.name == v);
  bool get outOfService => this == suspended || this == archived;
  String get label => switch (this) {
    onboarding => 'Em implantação',
    shadow => 'Modo sombra',
    active => 'Atendendo',
    suspended => 'Suspensa',
    archived => 'Arquivada',
  };
}

class UserInfo {
  const UserInfo({required this.id, required this.name, required this.email});
  factory UserInfo.fromJson(Map<String, dynamic> j) =>
      UserInfo(id: j['id'] as String, name: j['name'] as String, email: j['email'] as String);
  final String id, name, email;
  Map<String, dynamic> toJson() => {'id': id, 'name': name, 'email': email};
}

class TenantInfo {
  const TenantInfo({
    required this.id,
    required this.name,
    required this.status,
    required this.readOnly,
    required this.assistantPaused,
    this.channelAlert,
  });
  factory TenantInfo.fromJson(Map<String, dynamic> j) => TenantInfo(
    id: j['id'] as String,
    name: j['name'] as String,
    status: TenantStatus.parse(j['status'] as String),
    readOnly: j['read_only'] as bool? ?? false,
    assistantPaused: j['assistant_paused'] as bool? ?? false,
    channelAlert: j['channel_alert'] as String?,
  );
  final String id, name;
  final TenantStatus status;

  /// Fora de serviço (D097): só leitura; mutações respondem `403 TENANT_OUT_OF_SERVICE`.
  final bool readOnly;
  final bool assistantPaused;

  /// Aviso de canal com problema (todos veem; só o gestor vê o detalhe em Canais).
  final String? channelAlert;

  Map<String, dynamic> toJson() => {
    'id': id,
    'name': name,
    'status': status.name,
    'read_only': readOnly,
    'assistant_paused': assistantPaused,
    'channel_alert': channelAlert,
  };
}

/// `GET /auth/me`: quem sou, em qual imobiliária e com qual papel.
class Me {
  const Me({required this.user, required this.tenant, required this.role, required this.duty});
  factory Me.fromJson(Map<String, dynamic> j) => Me(
    user: UserInfo.fromJson(j['user'] as Map<String, dynamic>),
    tenant: TenantInfo.fromJson(j['tenant'] as Map<String, dynamic>),
    role: Role.parse(j['role'] as String),
    duty: DutyStatus.parse(j['duty_status'] as String?),
  );
  final UserInfo user;
  final TenantInfo tenant;
  final Role role;
  final DutyStatus duty;

  bool get isGestor => role == Role.gestor;
  bool get readOnly => tenant.readOnly;

  Me copyWith({DutyStatus? duty, TenantInfo? tenant}) =>
      Me(user: user, tenant: tenant ?? this.tenant, role: role, duty: duty ?? this.duty);

  Map<String, dynamic> toJson() => {
    'user': user.toJson(),
    'tenant': tenant.toJson(),
    'role': role.name,
    'duty_status': duty.name,
  };
}

class TenantChoice {
  const TenantChoice({required this.id, required this.name, required this.role});
  factory TenantChoice.fromJson(Map<String, dynamic> j) => TenantChoice(
    id: j['id'] as String,
    name: j['name'] as String,
    role: Role.parse(j['role'] as String),
  );
  final String id, name;
  final Role role;
}

/// Resposta de cada passo do login: senha → TOTP → (escolha da imobiliária) → tokens.
sealed class LoginStep {
  const LoginStep();
  factory LoginStep.fromJson(Map<String, dynamic> j) {
    if (j['access_token'] != null) return TokenPair.fromJson(j);
    if (j['tenant_choice_required'] == true) {
      return TenantChoiceRequired(
        j['choice_token'] as String,
        _list(j['tenants'], TenantChoice.fromJson),
      );
    }
    return MfaRequired(j['mfa_token'] as String);
  }
}

class MfaRequired extends LoginStep {
  const MfaRequired(this.mfaToken);
  final String mfaToken;
}

class TenantChoiceRequired extends LoginStep {
  const TenantChoiceRequired(this.choiceToken, this.tenants);
  final String choiceToken;
  final List<TenantChoice> tenants;
}

class TokenPair extends LoginStep {
  const TokenPair({
    required this.accessToken,
    required this.refreshToken,
    required this.expiresIn,
    required this.me,
  });
  factory TokenPair.fromJson(Map<String, dynamic> j) => TokenPair(
    accessToken: j['access_token'] as String,
    refreshToken: j['refresh_token'] as String,
    expiresIn: j['expires_in'] as int? ?? 900,
    me: Me.fromJson(j['session'] as Map<String, dynamic>),
  );
  final String accessToken, refreshToken;
  final int expiresIn;
  final Me me;
}

// ------------------------------------------------------------------ passagens

enum Channel {
  whatsapp,
  telegram,
  web;

  static Channel parse(String v) => Channel.values.firstWhere((c) => c.name == v);
  String get label => switch (this) {
    whatsapp => 'WhatsApp',
    telegram => 'Telegram',
    web => 'Chat do site',
  };
}

enum HandoffStatus {
  open,
  assumed,
  closed;

  static HandoffStatus parse(String v) => HandoffStatus.values.firstWhere((s) => s.name == v);
}

enum Outcome {
  won,
  lost,
  pending;

  static Outcome? tryParse(String? v) =>
      v == null ? null : Outcome.values.firstWhere((o) => o.name == v);
  String get label => switch (this) {
    won => 'Fechou',
    lost => 'Perdeu',
    pending => 'Pendente',
  };
}

enum HandoffFilter {
  abertas('Abertas'),
  semDesfecho('Sem desfecho'),
  todas('Todas');

  const HandoffFilter(this.label);
  final String label;
  String get wire => this == semDesfecho ? 'sem_desfecho' : name;
}

class PersonRef {
  const PersonRef({required this.id, required this.name});
  factory PersonRef.fromJson(Map<String, dynamic> j) =>
      PersonRef(id: j['id'] as String, name: j['name'] as String);
  final String id, name;
  Map<String, dynamic> toJson() => {'id': id, 'name': name};
}

/// Imóvel escolhido pelo cliente: valor já formatado pelo servidor (template, nunca LLM).
class HandoffOption {
  const HandoffOption({required this.code, this.title, this.estimateLabel});
  factory HandoffOption.fromJson(Map<String, dynamic> j) => HandoffOption(
    code: j['code'] as String,
    title: j['title'] as String?,
    estimateLabel: j['estimate_label'] as String?,
  );
  final String code;
  final String? title, estimateLabel;
  Map<String, dynamic> toJson() => {'code': code, 'title': title, 'estimate_label': estimateLabel};
}

class Handoff {
  const Handoff({
    required this.id,
    required this.conversationId,
    required this.status,
    required this.reasonLabel,
    required this.summary,
    required this.channel,
    required this.createdAt,
    required this.guestName,
    this.guestContact,
    this.assumedBy,
    this.assumedByMe = false,
    this.assumedAt,
    this.outcome,
    this.notes,
    this.optedOut = false,
    this.unreadCount = 0,
    this.option,
    this.visitId,
    this.canSetOutcome = false,
    this.canReply = false,
    this.simulated = false,
  });

  factory Handoff.fromJson(Map<String, dynamic> j) => Handoff(
    id: j['id'] as String,
    conversationId: j['conversation_id'] as String,
    status: HandoffStatus.parse(j['status'] as String),
    reasonLabel: j['reason_label'] as String,
    summary: j['summary'] as String,
    channel: Channel.parse(j['channel'] as String),
    createdAt: _dtReq(j['created_at']),
    guestName: j['guest_name'] as String? ?? 'Cliente',
    guestContact: j['guest_contact'] as String?,
    assumedBy: j['assumed_by'] == null
        ? null
        : PersonRef.fromJson(j['assumed_by'] as Map<String, dynamic>),
    assumedByMe: j['assumed_by_me'] as bool? ?? false,
    assumedAt: _dt(j['assumed_at']),
    outcome: Outcome.tryParse(j['outcome'] as String?),
    notes: j['notes'] as String?,
    optedOut: j['opted_out'] as bool? ?? false,
    unreadCount: j['unread_count'] as int? ?? 0,
    option: j['option'] == null
        ? null
        : HandoffOption.fromJson(j['option'] as Map<String, dynamic>),
    visitId: j['visit_id'] as String?,
    canSetOutcome: j['can_set_outcome'] as bool? ?? false,
    canReply: j['can_reply'] as bool? ?? false,
    simulated: j['simulated'] as bool? ?? false,
  );

  final String id, conversationId, reasonLabel, summary, guestName;
  final HandoffStatus status;
  final Channel channel;
  final DateTime createdAt;

  /// Telefone/contato: só para o gestor ou quem assumiu (D071, `can_contact`).
  final String? guestContact;
  final PersonRef? assumedBy;
  final bool assumedByMe;
  final DateTime? assumedAt;
  final Outcome? outcome;
  final String? notes;
  final bool optedOut;
  final int unreadCount;
  final HandoffOption? option;
  final String? visitId;
  final bool canSetOutcome, canReply, simulated;

  Map<String, dynamic> toJson() => {
    'id': id,
    'conversation_id': conversationId,
    'status': status.name,
    'reason_label': reasonLabel,
    'summary': summary,
    'channel': channel.name,
    'created_at': _iso(createdAt),
    'guest_name': guestName,
    'guest_contact': guestContact,
    'assumed_by': assumedBy?.toJson(),
    'assumed_by_me': assumedByMe,
    'assumed_at': _iso(assumedAt),
    'outcome': outcome?.name,
    'notes': notes,
    'opted_out': optedOut,
    'unread_count': unreadCount,
    'option': option?.toJson(),
    'visit_id': visitId,
    'can_set_outcome': canSetOutcome,
    'can_reply': canReply,
    'simulated': simulated,
  };
}

class HandoffCounts {
  const HandoffCounts({required this.abertas, required this.semDesfecho, required this.todas});
  factory HandoffCounts.fromJson(Map<String, dynamic> j) => HandoffCounts(
    abertas: j['abertas'] as int,
    semDesfecho: j['sem_desfecho'] as int,
    todas: j['todas'] as int,
  );
  final int abertas, semDesfecho, todas;
  int of(HandoffFilter f) => switch (f) {
    HandoffFilter.abertas => abertas,
    HandoffFilter.semDesfecho => semDesfecho,
    HandoffFilter.todas => todas,
  };
}

class HandoffPage {
  const HandoffPage({required this.items, required this.counts, this.nextCursor});
  factory HandoffPage.fromJson(Map<String, dynamic> j) => HandoffPage(
    items: _list(j['items'], Handoff.fromJson),
    counts: HandoffCounts.fromJson(j['counts'] as Map<String, dynamic>),
    nextCursor: j['next_cursor'] as String?,
  );
  final List<Handoff> items;
  final HandoffCounts counts;
  final String? nextCursor;
}

// ------------------------------------------------------------------ conversa

enum SenderType {
  lead,
  assistant,
  agent,
  system;

  static SenderType parse(String v) => SenderType.values.firstWhere((s) => s.name == v);
}

enum DeliveryStatus {
  pending,
  sent,
  delivered,
  read,
  failed,
  simulated;

  /// Valor desconhecido (servidor mais novo que o app) vira `null` em vez de quebrar a tela.
  static DeliveryStatus? tryParse(String? v) =>
      DeliveryStatus.values.where((s) => s.name == v).firstOrNull;
}

/// D101: imagem enviada pela equipe. Nunca há URL pública: [url] é o endpoint autenticado
/// (Bearer) e os bytes ficam só em memória. Expurgada pela retenção → [expired] e sem bytes.
class ChatImage {
  const ChatImage({
    required this.id,
    required this.mimeType,
    required this.sizeBytes,
    required this.url,
    this.expired = false,
  });

  factory ChatImage.fromJson(Map<String, dynamic> j) => ChatImage(
    id: j['id'] as String,
    mimeType: j['mime_type'] as String,
    sizeBytes: j['size_bytes'] as int? ?? 0,
    url: j['url'] as String,
    expired: j['expired'] as bool? ?? false,
  );

  final String id, mimeType, url;
  final int sizeBytes;
  final bool expired;

  Map<String, dynamic> toJson() => {
    'id': id,
    'mime_type': mimeType,
    'size_bytes': sizeBytes,
    'url': url,
    'expired': expired,
  };
}

class ChatMessage {
  const ChatMessage({
    required this.id,
    required this.sender,
    required this.text,
    required this.createdAt,
    this.kind = 'text',
    this.senderName,
    this.delivery,
    this.deliveryError,
    this.viaBusinessApp = false,
    this.image,
    this.imageStatus,
  });

  factory ChatMessage.fromJson(Map<String, dynamic> j) => ChatMessage(
    id: j['id'] as String,
    sender: SenderType.parse(j['sender_type'] as String),
    text: j['text'] as String? ?? '',
    createdAt: _dtReq(j['created_at']),
    kind: j['kind'] as String? ?? 'text',
    senderName: j['sender_name'] as String?,
    delivery: DeliveryStatus.tryParse(j['delivery_status'] as String?),
    deliveryError: j['delivery_error'] as String?,
    viaBusinessApp: j['via_business_app'] as bool? ?? false,
    image: j['image'] == null ? null : ChatImage.fromJson(j['image'] as Map<String, dynamic>),
    imageStatus: j['image_status'] as String?,
  );

  final String id, text, kind;
  final SenderType sender;
  final DateTime createdAt;
  final String? senderName, deliveryError;
  final DeliveryStatus? delivery;

  /// Eco do app WhatsApp Business (coexistência): resposta da equipe fora do Assistente Certo.
  final bool viaBusinessApp;

  /// Só em `kind == 'image'` (D101).
  final ChatImage? image;

  /// D102, só em `kind == 'image'`: `received`, `pending` (o servidor ainda baixa a imagem do
  /// cliente) ou `not_received`.
  final String? imageStatus;

  Map<String, dynamic> toJson() => {
    'id': id,
    'sender_type': sender.name,
    'text': text,
    'created_at': _iso(createdAt),
    'kind': kind,
    'sender_name': senderName,
    'delivery_status': delivery?.name,
    'delivery_error': deliveryError,
    'via_business_app': viaBusinessApp,
    'image': image?.toJson(),
    'image_status': imageStatus,
  };
}

class MessagePage {
  const MessagePage({required this.items, required this.hasMore});
  factory MessagePage.fromJson(Map<String, dynamic> j) => MessagePage(
    items: _list(j['items'], ChatMessage.fromJson),
    hasMore: j['has_more'] as bool? ?? false,
  );

  /// Ordem cronológica (mais antiga primeiro).
  final List<ChatMessage> items;
  final bool hasMore;
}

/// Janela de 24 h do WhatsApp: fora dela só sai template aprovado.
class WhatsAppWindow {
  const WhatsAppWindow({required this.applies, required this.canSendFreeform, this.expiresAt});
  factory WhatsAppWindow.fromJson(Map<String, dynamic>? j) => j == null
      ? const WhatsAppWindow(applies: false, canSendFreeform: true)
      : WhatsAppWindow(
          applies: j['applies'] as bool? ?? false,
          canSendFreeform: j['can_send_freeform'] as bool? ?? true,
          expiresAt: _dt(j['expires_at']),
        );
  final bool applies, canSendFreeform;
  final DateTime? expiresAt;
  Map<String, dynamic> toJson() => {
    'applies': applies,
    'can_send_freeform': canSendFreeform,
    'expires_at': _iso(expiresAt),
  };
}

enum ConversationStatus {
  assistant,
  human,
  closed;

  static ConversationStatus parse(String v) =>
      ConversationStatus.values.firstWhere((s) => s.name == v);
}

class ConversationDetail {
  const ConversationDetail({
    required this.id,
    required this.channel,
    required this.status,
    required this.guestName,
    required this.window,
    this.handoff,
    this.mutedUntil,
    this.guestContact,
    this.optedOut = false,
    this.canReply = false,
    this.replyBlockReason,
  });

  factory ConversationDetail.fromJson(Map<String, dynamic> j) => ConversationDetail(
    id: j['id'] as String,
    channel: Channel.parse(j['channel'] as String),
    status: ConversationStatus.parse(j['status'] as String),
    guestName: j['guest_name'] as String? ?? 'Cliente',
    window: WhatsAppWindow.fromJson(j['whatsapp_window'] as Map<String, dynamic>?),
    handoff: j['handoff'] == null ? null : Handoff.fromJson(j['handoff'] as Map<String, dynamic>),
    mutedUntil: _dt(j['muted_until']),
    guestContact: j['guest_contact'] as String?,
    optedOut: j['opted_out'] as bool? ?? false,
    canReply: j['can_reply'] as bool? ?? false,
    replyBlockReason: j['reply_block_reason'] as String?,
  );

  final String id, guestName;
  final Channel channel;
  final ConversationStatus status;
  final WhatsAppWindow window;
  final Handoff? handoff;

  /// Assistente em silêncio até este instante (RF11/D087).
  final DateTime? mutedUntil;
  final String? guestContact;
  final bool optedOut, canReply;

  /// Por que o campo de envio está travado (texto do servidor, pronto para a tela).
  final String? replyBlockReason;

  bool get assistantMuted => status == ConversationStatus.human;

  Map<String, dynamic> toJson() => {
    'id': id,
    'channel': channel.name,
    'status': status.name,
    'guest_name': guestName,
    'whatsapp_window': window.toJson(),
    'handoff': handoff?.toJson(),
    'muted_until': _iso(mutedUntil),
    'guest_contact': guestContact,
    'opted_out': optedOut,
    'can_reply': canReply,
    'reply_block_reason': replyBlockReason,
  };
}

/// Template aprovado pela Meta (texto final montado pelo servidor; o app só escolhe).
class MessageTemplate {
  const MessageTemplate({required this.name, required this.label, required this.preview});
  factory MessageTemplate.fromJson(Map<String, dynamic> j) => MessageTemplate(
    name: j['name'] as String,
    label: j['label'] as String,
    preview: j['preview'] as String,
  );
  final String name, label, preview;
}

// ------------------------------------------------------------------ agenda

enum VisitStatus {
  hold,
  confirmed,
  cancelled,
  expired;

  static VisitStatus parse(String v) => VisitStatus.values.firstWhere((s) => s.name == v);
  String get label => switch (this) {
    hold => 'Pré-agendada',
    confirmed => 'Confirmada',
    cancelled => 'Cancelada',
    expired => 'Expirada',
  };
}

enum VisitPeriod { hoje, semana }

class Visit {
  const Visit({
    required this.id,
    required this.startsAt,
    required this.endsAt,
    required this.status,
    required this.broker,
    this.propertyCode,
    this.propertyTitle,
    this.neighborhood,
    this.mapsQuery,
    this.address,
    this.postalCode,
    this.holdExpiresAt,
    this.conversationId,
    this.handoffId,
    this.guestName,
    this.canAct = false,
  });

  factory Visit.fromJson(Map<String, dynamic> j) => Visit(
    id: j['id'] as String,
    startsAt: _dtReq(j['starts_at']),
    endsAt: _dtReq(j['ends_at']),
    status: VisitStatus.parse(j['status'] as String),
    broker: PersonRef.fromJson(j['broker'] as Map<String, dynamic>),
    propertyCode: j['property_code'] as String?,
    propertyTitle: j['property_title'] as String?,
    neighborhood: j['neighborhood'] as String?,
    mapsQuery: j['maps_query'] as String?,
    address: j['address'] as String?,
    postalCode: j['postal_code'] as String?,
    holdExpiresAt: _dt(j['hold_expires_at']),
    conversationId: j['conversation_id'] as String?,
    handoffId: j['handoff_id'] as String?,
    guestName: j['guest_name'] as String?,
    canAct: j['can_act'] as bool? ?? false,
  );

  final String id;
  final DateTime startsAt, endsAt;
  final VisitStatus status;
  final PersonRef broker;
  final String? propertyCode, propertyTitle, neighborhood;

  /// Texto de busca no mapa: endereço + bairro + CEP quando a planilha tem endereço (D101);
  /// senão título + bairro.
  final String? mapsQuery;

  /// Endereço exato e CEP: só para a equipe (o cliente vê bairro e cidade).
  final String? address, postalCode;
  final DateTime? holdExpiresAt;
  final String? conversationId, handoffId, guestName;
  final bool canAct;

  Map<String, dynamic> toJson() => {
    'id': id,
    'starts_at': _iso(startsAt),
    'ends_at': _iso(endsAt),
    'status': status.name,
    'broker': broker.toJson(),
    'property_code': propertyCode,
    'property_title': propertyTitle,
    'neighborhood': neighborhood,
    'maps_query': mapsQuery,
    'address': address,
    'postal_code': postalCode,
    'hold_expires_at': _iso(holdExpiresAt),
    'conversation_id': conversationId,
    'handoff_id': handoffId,
    'guest_name': guestName,
    'can_act': canAct,
  };
}

// ------------------------------------------------------------------ catálogo e datas

class PropertySummary {
  const PropertySummary({
    required this.code,
    required this.title,
    this.neighborhood,
    this.typeLabel,
    this.bedrooms,
    this.maxGuests,
    this.priceLabel,
    this.modalities = const [],
    this.highlights = const [],
    this.address,
    this.postalCode,
  });
  factory PropertySummary.fromJson(Map<String, dynamic> j) => PropertySummary(
    code: j['code'] as String,
    title: j['title'] as String,
    neighborhood: j['neighborhood'] as String?,
    typeLabel: j['type_label'] as String?,
    bedrooms: j['bedrooms'] as int?,
    maxGuests: j['max_guests'] as int?,
    priceLabel: j['price_label'] as String?,
    modalities: ((j['modalities'] as List?) ?? const []).cast<String>(),
    highlights: ((j['highlights'] as List?) ?? const []).cast<String>(),
    address: j['address'] as String?,
    postalCode: j['postal_code'] as String?,
  );
  final String code, title;
  final String? neighborhood, typeLabel;
  final int? bedrooms, maxGuests;

  /// "Diárias a partir de R$ 650" — formatado pelo servidor a partir da planilha aprovada.
  final String? priceLabel;
  final List<String> modalities, highlights;

  /// D101: endereço e CEP, só para a equipe.
  final String? address, postalCode;

  Map<String, dynamic> toJson() => {
    'code': code,
    'title': title,
    'neighborhood': neighborhood,
    'type_label': typeLabel,
    'bedrooms': bedrooms,
    'max_guests': maxGuests,
    'price_label': priceLabel,
    'modalities': modalities,
    'highlights': highlights,
    'address': address,
    'postal_code': postalCode,
  };
}

class PropertyDetail {
  const PropertyDetail({
    required this.summary,
    required this.fichaLines,
    this.photosUrl,
    this.notes,
  });
  factory PropertyDetail.fromJson(Map<String, dynamic> j) => PropertyDetail(
    summary: PropertySummary.fromJson(j),
    fichaLines: ((j['ficha_lines'] as List?) ?? const []).cast<String>(),
    photosUrl: j['photos_url'] as String?,
    notes: j['public_notes'] as String?,
  );
  final PropertySummary summary;

  /// Linhas da ficha, montadas pelo template do servidor (mesma fonte do cartão do WhatsApp).
  final List<String> fichaLines;
  final String? photosUrl, notes;
}

class CatalogQuery {
  const CatalogQuery({this.text = '', this.neighborhood, this.minBedrooms, this.maxPriceCents});
  final String text;
  final String? neighborhood;
  final int? minBedrooms;
  final int? maxPriceCents;

  bool get isEmpty =>
      text.trim().isEmpty && neighborhood == null && minBedrooms == null && maxPriceCents == null;

  Map<String, dynamic> toQuery() => {
    if (text.trim().isNotEmpty) 'q': text.trim(),
    'bairro': ?neighborhood,
    'quartos_min': ?minBedrooms,
    'valor_max_centavos': ?maxPriceCents,
  };

  @override
  bool operator ==(Object other) =>
      other is CatalogQuery &&
      other.text == text &&
      other.neighborhood == neighborhood &&
      other.minBedrooms == minBedrooms &&
      other.maxPriceCents == maxPriceCents;

  @override
  int get hashCode => Object.hash(text, neighborhood, minBedrooms, maxPriceCents);
}

class CatalogPage {
  const CatalogPage({required this.items, required this.neighborhoods});
  factory CatalogPage.fromJson(Map<String, dynamic> j) => CatalogPage(
    items: _list(j['items'], PropertySummary.fromJson),
    neighborhoods: ((j['neighborhoods'] as List?) ?? const []).cast<String>(),
  );
  final List<PropertySummary> items;
  final List<String> neighborhoods;
}

enum DayStatus {
  free,
  blocked;

  static DayStatus parse(String v) => v == 'blocked' ? blocked : free;
}

class DateBlock {
  const DateBlock({
    required this.id,
    required this.startDate,
    required this.endDate,
    required this.sourceLabel,
    this.note,
    this.canRemove = false,
  });
  factory DateBlock.fromJson(Map<String, dynamic> j) => DateBlock(
    id: j['id'] as String,
    startDate: j['start_date'] as String,
    endDate: j['end_date'] as String,
    sourceLabel: j['source_label'] as String,
    note: j['note'] as String?,
    canRemove: j['can_remove'] as bool? ?? false,
  );

  /// Check-in inclusivo / check-out exclusivo (CLAUDE.md, regra 4). ISO "AAAA-MM-DD".
  final String id, startDate, endDate, sourceLabel;
  final String? note;
  final bool canRemove;

  Map<String, dynamic> toJson() => {
    'id': id,
    'start_date': startDate,
    'end_date': endDate,
    'source_label': sourceLabel,
    'note': note,
    'can_remove': canRemove,
  };
}

class Availability {
  const Availability({
    required this.code,
    required this.month,
    required this.days,
    required this.blocks,
    required this.stale,
    this.updatedAt,
    this.canBlock = false,
  });
  factory Availability.fromJson(Map<String, dynamic> j) => Availability(
    code: j['code'] as String,
    month: j['month'] as String,
    days: {
      for (final d in (j['days'] as List).cast<Map<String, dynamic>>())
        d['date'] as String: DayStatus.parse(d['status'] as String),
    },
    blocks: _list(j['blocks'], DateBlock.fromJson),
    stale: j['stale'] as bool? ?? false,
    updatedAt: _dt(j['updated_at']),
    canBlock: j['can_block'] as bool? ?? false,
  );
  final String code;

  /// "2026-12".
  final String month;
  final Map<String, DayStatus> days;
  final List<DateBlock> blocks;

  /// Datas confirmadas há mais de 24 h (RF13): o assistente não confirma disponibilidade.
  final bool stale;
  final DateTime? updatedAt;
  final bool canBlock;
}

// ------------------------------------------------------------------ resultados

enum ResultsPeriod {
  hoje('Hoje'),
  d7('7 dias'),
  d30('30 dias');

  const ResultsPeriod(this.label);
  final String label;
  String get wire => switch (this) {
    hoje => 'hoje',
    d7 => '7d',
    d30 => '30d',
  };
}

class TeamMetric {
  const TeamMetric({
    required this.user,
    required this.handoffs,
    required this.won,
    required this.lost,
    this.avgResponseMinutes,
  });
  factory TeamMetric.fromJson(Map<String, dynamic> j) => TeamMetric(
    user: PersonRef.fromJson(j['user'] as Map<String, dynamic>),
    handoffs: j['handoffs'] as int,
    won: j['won'] as int,
    lost: j['lost'] as int,
    avgResponseMinutes: j['avg_response_minutes'] as int?,
  );
  final PersonRef user;
  final int handoffs, won, lost;
  final int? avgResponseMinutes;
}

class Results {
  const Results({
    required this.scope,
    required this.rangeLabel,
    required this.contacts,
    required this.handoffs,
    required this.openHandoffs,
    required this.won,
    required this.lost,
    required this.pending,
    this.avgWaitMinutes,
    this.offeredValueCents,
    this.team = const [],
  });
  factory Results.fromJson(Map<String, dynamic> j) => Results(
    scope: j['scope'] as String,
    rangeLabel: j['range_label'] as String,
    contacts: j['contacts'] as int? ?? 0,
    handoffs: j['handoffs'] as int,
    openHandoffs: j['open_handoffs'] as int,
    won: j['won'] as int,
    lost: j['lost'] as int,
    pending: j['pending'] as int,
    avgWaitMinutes: j['avg_wait_minutes'] as int?,
    offeredValueCents: j['offered_value_cents'] as int?,
    team: _list(j['team'], TeamMetric.fromJson),
  );

  /// `tenant` (gestor: a imobiliária toda) ou `me` (corretor: só as próprias passagens).
  final String scope;
  final String rangeLabel;
  final int contacts, handoffs, openHandoffs, won, lost, pending;
  final int? avgWaitMinutes, offeredValueCents;
  final List<TeamMetric> team;

  /// Fechou ÷ (Fechou + Perdeu); `null` sem desfechos.
  double? get conversion => won + lost == 0 ? null : won / (won + lost);
}

// ------------------------------------------------------------------ gestão

class TeamMember {
  const TeamMember({
    required this.id,
    required this.name,
    required this.email,
    required this.role,
    required this.duty,
    required this.active,
    this.pendingInvite = false,
    this.isMe = false,
  });
  factory TeamMember.fromJson(Map<String, dynamic> j) => TeamMember(
    id: j['id'] as String,
    name: j['name'] as String,
    email: j['email'] as String,
    role: Role.parse(j['role'] as String),
    duty: DutyStatus.parse(j['duty_status'] as String?),
    active: j['active'] as bool? ?? true,
    pendingInvite: j['pending_invite'] as bool? ?? false,
    isMe: j['is_me'] as bool? ?? false,
  );
  final String id, name, email;
  final Role role;
  final DutyStatus duty;
  final bool active, pendingInvite, isMe;

  Map<String, dynamic> toJson() => {
    'id': id,
    'name': name,
    'email': email,
    'role': role.name,
    'duty_status': duty.name,
    'active': active,
    'pending_invite': pendingInvite,
    'is_me': isMe,
  };
}

enum ChannelHealthLevel {
  ok,
  warning,
  error,
  off;

  static ChannelHealthLevel parse(String v) =>
      ChannelHealthLevel.values.firstWhere((s) => s.name == v);
}

class ChannelHealth {
  const ChannelHealth({
    required this.channel,
    required this.enabled,
    required this.level,
    required this.detail,
    this.lastInboundAt,
    this.lastOutboundAt,
  });
  factory ChannelHealth.fromJson(Map<String, dynamic> j) => ChannelHealth(
    channel: Channel.parse(j['channel'] as String),
    enabled: j['enabled'] as bool,
    level: ChannelHealthLevel.parse(j['health'] as String),
    detail: j['detail'] as String,
    lastInboundAt: _dt(j['last_inbound_at']),
    lastOutboundAt: _dt(j['last_outbound_at']),
  );
  final Channel channel;
  final bool enabled;
  final ChannelHealthLevel level;
  final String detail;
  final DateTime? lastInboundAt, lastOutboundAt;
}

/// Horário dos corretores (`tenant.broker_hours`): dia 0 = segunda … 6 = domingo →
/// turnos ["HH:MM", "HH:MM"] (fim exclusivo). Lista vazia = fechado.
typedef BrokerHours = Map<int, List<(String, String)>>;

BrokerHours brokerHoursFromJson(Map<String, dynamic> j) => {
  for (var d = 0; d < 7; d++)
    d: ((j['$d'] as List?) ?? const [])
        .map((s) => ((s as List)[0] as String, s[1] as String))
        .toList(),
};

Map<String, dynamic> brokerHoursToJson(BrokerHours h) => {
  for (final e in h.entries)
    '${e.key}': [
      for (final s in e.value) [s.$1, s.$2],
    ],
};

class TenantSettings {
  const TenantSettings({
    required this.assistantPaused,
    required this.assistantName,
    required this.hours,
    required this.humanTakeoverMinutes,
    required this.channels,
  });
  factory TenantSettings.fromJson(Map<String, dynamic> j) => TenantSettings(
    assistantPaused: j['assistant_paused'] as bool,
    assistantName: j['assistant_name'] as String,
    hours: brokerHoursFromJson(j['broker_hours'] as Map<String, dynamic>),
    humanTakeoverMinutes: j['human_takeover_minutes'] as int,
    channels: _list(j['channels'], ChannelHealth.fromJson),
  );
  final bool assistantPaused;
  final String assistantName;
  final BrokerHours hours;
  final int humanTakeoverMinutes;
  final List<ChannelHealth> channels;
}

// ------------------------------------------------------------------ tempo real

/// Evento do stream (`GET /stream`, SSE). Só ids: o app busca o resto pela API (sem PII no
/// stream nem no push).
class AppEvent {
  const AppEvent(this.type, this.data);
  final String type;
  final Map<String, dynamic> data;

  static const handoffCreated = 'passagem.criada';
  static const handoffUpdated = 'passagem.atualizada';
  static const messageNew = 'mensagem.nova';
  static const tenantStatus = 'tenant.status_alterado';
  static const visitUpdated = 'visita.atualizada';
  static const sessionRevoked = 'sessao.revogada';

  /// Estado da ligação em tempo real, gerado pelo próprio cliente (não vem do servidor):
  /// conectou (ou reconectou), caiu e está tentando de novo.
  static const linkUp = 'conexao.aberta';
  static const linkDown = 'conexao.caiu';

  /// Repassado às telas quando a ligação volta: relê o que pode ter mudado no intervalo.
  static const resync = 'conexao.retomada';

  bool get isLink => type == linkUp || type == linkDown;

  String? get handoffId => data['handoff_id'] as String?;
  String? get conversationId => data['conversation_id'] as String?;
}
