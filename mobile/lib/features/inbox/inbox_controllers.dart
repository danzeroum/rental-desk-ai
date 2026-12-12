/// Estado das Passagens (lista com abas e contadores) e da Conversa (histórico, envio com
/// fila local, ações de assumir/desfecho/devolver). Mensagens só em memória (LGPD).
library;

import 'dart:async';
import 'dart:math';
import 'dart:typed_data';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/providers.dart';
import '../../app/realtime.dart';
import '../../core/errors.dart';
import '../../data/app_api.dart';
import '../../data/models.dart';
import '../auth/auth_controller.dart';

// ------------------------------------------------------------------ lista

class HandoffFilterController extends Notifier<HandoffFilter> {
  @override
  HandoffFilter build() => HandoffFilter.abertas;
  void select(HandoffFilter f) => state = f;
}

final handoffFilterProvider = NotifierProvider<HandoffFilterController, HandoffFilter>(
  HandoffFilterController.new,
);

const _listEvents = {
  AppEvent.handoffCreated,
  AppEvent.handoffUpdated,
  AppEvent.messageNew,
  AppEvent.tenantStatus,
  AppEvent.resync,
};

final handoffPageProvider = FutureProvider<HandoffPage>((ref) async {
  final filter = ref.watch(handoffFilterProvider);
  final sub = ref
      .watch(realtimeProvider)
      .stream
      .where((e) => _listEvents.contains(e.type))
      .listen((_) => ref.invalidateSelf());
  ref.onDispose(sub.cancel);
  return ref.watch(apiProvider).handoffs(filter);
});

/// Busca e filtros locais da lista (não vão ao servidor: filtram o que já chegou).
class HandoffLocalFilter {
  const HandoffLocalFilter({this.text = '', this.channels = const {}, this.mineOnly = false});
  final String text;
  final Set<Channel> channels;
  final bool mineOnly;

  bool get active => text.trim().isNotEmpty || channels.isNotEmpty || mineOnly;

  bool matches(Handoff h) {
    if (mineOnly && !h.assumedByMe) return false;
    if (channels.isNotEmpty && !channels.contains(h.channel)) return false;
    final q = fold(text.trim());
    if (q.isEmpty) return true;
    final haystack = fold(
      [h.summary, h.guestName, h.reasonLabel, ?h.option?.code, ?h.option?.title].join(' '),
    );
    return q.split(RegExp(r'\s+')).every(haystack.contains);
  }

  HandoffLocalFilter copyWith({String? text, Set<Channel>? channels, bool? mineOnly}) =>
      HandoffLocalFilter(
        text: text ?? this.text,
        channels: channels ?? this.channels,
        mineOnly: mineOnly ?? this.mineOnly,
      );
}

/// Minúsculas e sem acento: "São" acha "sao".
String fold(String s) {
  const from = 'áàâãäéèêëíìîïóòôõöúùûüçñ';
  const to = 'aaaaaeeeeiiiiooooouuuucn';
  final lower = s.toLowerCase();
  final out = StringBuffer();
  for (final ch in lower.split('')) {
    final i = from.indexOf(ch);
    out.write(i < 0 ? ch : to[i]);
  }
  return out.toString();
}

class HandoffLocalFilterController extends Notifier<HandoffLocalFilter> {
  @override
  HandoffLocalFilter build() => const HandoffLocalFilter();
  void search(String text) => state = state.copyWith(text: text);
  void toggleChannel(Channel c) {
    final next = {...state.channels};
    if (!next.remove(c)) next.add(c);
    state = state.copyWith(channels: next);
  }

  void toggleMine() => state = state.copyWith(mineOnly: !state.mineOnly);
  void clear() => state = const HandoffLocalFilter();
}

final handoffLocalFilterProvider =
    NotifierProvider<HandoffLocalFilterController, HandoffLocalFilter>(
      HandoffLocalFilterController.new,
    );

/// Passagens abertas (selo na navegação).
final openCountProvider = Provider<int>((ref) {
  return ref.watch(handoffPageProvider).value?.counts.abertas ?? 0;
});

// ------------------------------------------------------------------ rascunhos

/// Rascunho por conversa, **só em memória** (LGPD: nada do cliente vai para disco). Some ao
/// sair da conta ou trocar de imobiliária; sobrevive a trocar de conversa e voltar.
class DraftsController extends Notifier<Map<String, String>> {
  @override
  Map<String, String> build() {
    ref.listen<AuthState>(authControllerProvider, (prev, next) {
      final sameTenant =
          prev is SignedIn && next is SignedIn && prev.me.tenant.id == next.me.tenant.id;
      if (!sameTenant && state.isNotEmpty) state = const {};
    });
    return const {};
  }

  String of(String conversationId) => state[conversationId] ?? '';

  void save(String conversationId, String text) {
    if (text.trim().isEmpty) return clear(conversationId);
    if (state[conversationId] == text) return;
    state = {...state, conversationId: text};
  }

  void clear(String conversationId) {
    if (!state.containsKey(conversationId)) return;
    state = {...state}..remove(conversationId);
  }
}

final draftsProvider = NotifierProvider<DraftsController, Map<String, String>>(
  DraftsController.new,
);

// ------------------------------------------------------------------ conversa

class OutgoingMessage {
  const OutgoingMessage({
    required this.clientId,
    required this.text,
    required this.createdAt,
    this.error,
    this.image,
  });

  /// Texto, ou a legenda da imagem.
  final String clientId, text;
  final DateTime createdAt;

  /// D101: bytes da foto só em memória, até sair (ou ser descartada).
  final Uint8List? image;

  /// Erro do envio (mensagem fica na tela para tentar de novo, sem perder o texto).
  final String? error;
  bool get failed => error != null;

  OutgoingMessage withError(String? e) =>
      OutgoingMessage(clientId: clientId, text: text, createdAt: createdAt, error: e, image: image);
}

class ConversationView {
  const ConversationView({
    required this.detail,
    required this.messages,
    required this.hasMore,
    this.outbox = const [],
  });
  final ConversationDetail detail;
  final List<ChatMessage> messages;
  final bool hasMore;
  final List<OutgoingMessage> outbox;

  ConversationView copyWith({
    ConversationDetail? detail,
    List<ChatMessage>? messages,
    bool? hasMore,
    List<OutgoingMessage>? outbox,
  }) => ConversationView(
    detail: detail ?? this.detail,
    messages: messages ?? this.messages,
    hasMore: hasMore ?? this.hasMore,
    outbox: outbox ?? this.outbox,
  );
}

String newClientId() {
  final r = Random.secure();
  return List.generate(16, (_) => r.nextInt(16).toRadixString(16)).join();
}

class ConversationController extends AsyncNotifier<ConversationView> {
  ConversationController(this.conversationId);
  final String conversationId;

  @override
  Future<ConversationView> build() async {
    final sub = ref
        .watch(realtimeProvider)
        .stream
        .where((e) {
          if (RealtimeHub.wantsReload(e)) return true;
          return e.conversationId == conversationId &&
              (e.type == AppEvent.messageNew || e.type == AppEvent.handoffUpdated);
        })
        .listen((_) => unawaited(refresh()));
    ref.onDispose(sub.cancel);
    return _load(const []);
  }

  Future<ConversationView> _load(List<OutgoingMessage> outbox) async {
    final api = ref.read(apiProvider);
    final results = await Future.wait([
      api.conversation(conversationId),
      api.messages(conversationId),
    ]);
    final page = results[1] as MessagePage;
    return ConversationView(
      detail: results[0] as ConversationDetail,
      messages: page.items,
      hasMore: page.hasMore,
      outbox: outbox,
    );
  }

  Future<void> refresh() async {
    final outbox = state.value?.outbox ?? const <OutgoingMessage>[];
    try {
      final view = await _load(outbox);
      if (ref.mounted) state = AsyncData(view);
    } on ApiException catch (e, st) {
      if (ref.mounted && state.value == null) state = AsyncError(e, st);
    }
  }

  Future<void> loadOlder() async {
    final view = state.value;
    if (view == null || !view.hasMore || view.messages.isEmpty) return;
    final page = await ref
        .read(apiProvider)
        .messages(conversationId, beforeId: view.messages.first.id);
    if (!ref.mounted) return;
    state = AsyncData(
      view.copyWith(messages: [...page.items, ...view.messages], hasMore: page.hasMore),
    );
  }

  void _setOutbox(List<OutgoingMessage> outbox) {
    final view = state.value;
    if (view != null && ref.mounted) state = AsyncData(view.copyWith(outbox: outbox));
  }

  /// Envio com eco imediato na tela; falha fica marcada para "Tentar de novo".
  Future<void> sendText(String text, {String? retryClientId}) => _queue(
    text,
    retryClientId,
    null,
    (api, clientId) => api.sendText(conversationId, text, clientId: clientId),
  );

  /// D101: foto com legenda opcional, pela mesma fila (o mesmo `client_id` no reenvio: o
  /// servidor não duplica).
  Future<void> sendImage(Uint8List bytes, {String? caption, String? retryClientId}) => _queue(
    caption?.trim() ?? '',
    retryClientId,
    bytes,
    (api, clientId) => api.sendImage(conversationId, bytes, clientId: clientId, caption: caption),
  );

  Future<void> _queue(
    String text,
    String? retryClientId,
    Uint8List? image,
    Future<ChatMessage> Function(AppApi api, String clientId) send,
  ) async {
    final view = state.value;
    if (view == null) return;
    final clientId = retryClientId ?? newClientId();
    final item = OutgoingMessage(
      clientId: clientId,
      text: text,
      createdAt: ref.read(clockProvider)(),
      image: image,
    );
    _setOutbox([...view.outbox.where((o) => o.clientId != clientId), item]);
    try {
      await send(ref.read(apiProvider), clientId);
      if (!ref.mounted) return;
      _setOutbox([...state.value!.outbox.where((o) => o.clientId != clientId)]);
      await refresh();
    } on ApiException catch (e) {
      if (!ref.mounted) return;
      _setOutbox([
        for (final o in state.value!.outbox) o.clientId == clientId ? o.withError(e.message) : o,
      ]);
      if (e.code == ErrorCodes.whatsappWindowExpired ||
          e.code == ErrorCodes.handoffNotAssumed ||
          e.code == ErrorCodes.tenantOutOfService) {
        await refresh();
      }
    }
  }

  Future<void> retry(String clientId) async {
    final item = state.value?.outbox.where((o) => o.clientId == clientId).firstOrNull;
    if (item == null) return;
    final image = item.image;
    if (image != null) {
      await sendImage(image, caption: item.text, retryClientId: clientId);
    } else {
      await sendText(item.text, retryClientId: clientId);
    }
  }

  void discard(String clientId) =>
      _setOutbox([...?state.value?.outbox.where((o) => o.clientId != clientId)]);

  Future<T> _mutate<T>(Future<T> Function() run) async {
    final result = await run();
    ref.invalidate(handoffPageProvider);
    if (ref.mounted) await refresh();
    return result;
  }

  Future<void> sendTemplate(String name) =>
      _mutate(() => ref.read(apiProvider).sendTemplate(conversationId, name));

  Future<void> sendPropertyCard(String code) =>
      _mutate(() => ref.read(apiProvider).sendPropertyCard(conversationId, code));

  Future<void> assume() async {
    final h = state.value?.detail.handoff;
    if (h == null) return;
    await _mutate(() => ref.read(apiProvider).assume(h.id));
  }

  Future<void> setOutcome(Outcome outcome, {String? notes}) async {
    final h = state.value?.detail.handoff;
    if (h == null) return;
    await _mutate(() => ref.read(apiProvider).setOutcome(h.id, outcome, notes: notes));
  }

  Future<void> reassign(String userId) async {
    final h = state.value?.detail.handoff;
    if (h == null) return;
    await _mutate(() => ref.read(apiProvider).reassign(h.id, userId));
  }

  Future<void> returnToAssistant() =>
      _mutate(() => ref.read(apiProvider).returnToAssistant(conversationId));
}

final conversationProvider = AsyncNotifierProvider.autoDispose
    .family<ConversationController, ConversationView, String>(ConversationController.new);

/// D101: bytes de uma imagem do chat, pelo endpoint autenticado. `autoDispose`: saiu da tela,
/// saiu da memória; nada vai para disco.
final chatImageProvider = FutureProvider.autoDispose.family<Uint8List, String>((ref, imageId) {
  return ref.watch(apiProvider).imageBytes(imageId);
});

final templatesProvider = FutureProvider.autoDispose.family<List<MessageTemplate>, String>((
  ref,
  conversationId,
) {
  return ref.watch(apiProvider).templates(conversationId);
});
