/// Conversa com o cliente: linha do tempo (cliente × Assistente IA × equipe × sistema),
/// Assumir, janela de 24 h do WhatsApp, envio, ficha de imóvel, desfecho e devolver à IA.
library;

import 'dart:typed_data';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/errors.dart';
import '../../core/format.dart';
import '../../core/media.dart';
import '../../core/photo_picker.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';
import '../auth/auth_controller.dart';
import 'conversation_sheets.dart';
import 'inbox_controllers.dart';
import 'message_bubble.dart';

/// Tela cheia (celular) para `/conversa/:id`.
class ConversationScreen extends StatelessWidget {
  const ConversationScreen({super.key, required this.conversationId});
  final String conversationId;
  @override
  Widget build(BuildContext context) => ConversationPane(conversationId: conversationId);
}

enum _MenuAction { outcome, card, giveBack, reassign }

class ConversationPane extends ConsumerWidget {
  const ConversationPane({super.key, required this.conversationId, this.embedded = false});
  final String conversationId;

  /// Dentro da tela dividida (sem botão de voltar).
  final bool embedded;

  Future<void> _run(BuildContext context, Future<void> Function() action, {String? ok}) async {
    try {
      await action();
      if (ok != null && context.mounted) showOk(context, ok);
    } on ApiException catch (e) {
      if (context.mounted) showApiError(context, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final provider = conversationProvider(conversationId);
    final async = ref.watch(provider);
    final me = ref.watch(meProvider);
    final ctrl = ref.read(provider.notifier);
    final view = async.value;
    final detail = view?.detail;
    final h = detail?.handoff;

    Future<void> onMenu(_MenuAction a) async {
      switch (a) {
        case _MenuAction.outcome:
          final r = await showOutcomeSheet(context, current: h?.outcome);
          if (r != null && context.mounted) {
            await _run(
              context,
              () => ctrl.setOutcome(r.$1, notes: r.$2),
              ok: 'Desfecho registrado: ${r.$1.label}.',
            );
          }
        case _MenuAction.card:
          final code = await showPropertyPicker(context);
          if (code != null && context.mounted) {
            await _run(context, () => ctrl.sendPropertyCard(code), ok: 'Ficha $code enviada.');
          }
        case _MenuAction.giveBack:
          final ok = await confirm(
            context,
            title: 'Devolver para a IA?',
            message:
                'O assistente volta a responder este cliente a partir da próxima '
                'mensagem.',
            confirmLabel: 'Devolver',
          );
          if (ok && context.mounted) {
            await _run(context, ctrl.returnToAssistant, ok: 'Conversa devolvida ao assistente.');
          }
        case _MenuAction.reassign:
          final userId = await showReassignSheet(context, exceptUserId: h?.assumedBy?.id);
          if (userId != null && context.mounted) {
            await _run(context, () => ctrl.reassign(userId), ok: 'Conversa reatribuída.');
          }
      }
    }

    final readOnly = me?.readOnly ?? true;
    final canOutcome = h?.canSetOutcome ?? false;
    final canGiveBack =
        !readOnly &&
        detail != null &&
        detail.assistantMuted &&
        (me!.isGestor || (h?.assumedByMe ?? false));
    final canReassign =
        !readOnly && (me?.isGestor ?? false) && h != null && h.status != HandoffStatus.closed;
    final canCard = detail?.canReply ?? false;

    return Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: !embedded,
        titleSpacing: embedded ? Esp.e4 : 0,
        title: detail == null
            ? const Text('Conversa')
            : Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Flexible(child: Text(detail.guestName, overflow: TextOverflow.ellipsis)),
                      const SizedBox(width: Esp.e2),
                      ChannelSelo(detail.channel),
                    ],
                  ),
                  Text(
                    detail.assistantMuted
                        ? 'Atendimento humano${detail.mutedUntil != null ? ' · assistente em '
                                    'silêncio até ${dateTimeSp(detail.mutedUntil!)}' : ''}'
                        : 'Assistente atendendo',
                    style: TextStyle(fontSize: 12, color: context.farol.suave),
                  ),
                ],
              ),
        actions: [
          if (canCard)
            IconButton(
              tooltip: 'Enviar ficha de imóvel',
              icon: const Icon(Icons.home_work_outlined),
              onPressed: () => onMenu(_MenuAction.card),
            ),
          if (canOutcome || canGiveBack || canReassign)
            PopupMenuButton<_MenuAction>(
              key: const Key('menu-conversa'),
              tooltip: 'Mais ações',
              onSelected: onMenu,
              itemBuilder: (_) => [
                if (canOutcome)
                  const PopupMenuItem(
                    value: _MenuAction.outcome,
                    child: Text('Registrar desfecho'),
                  ),
                if (canGiveBack)
                  const PopupMenuItem(
                    value: _MenuAction.giveBack,
                    child: Text('Devolver para a IA'),
                  ),
                if (canReassign)
                  const PopupMenuItem(value: _MenuAction.reassign, child: Text('Reatribuir')),
              ],
            ),
        ],
      ),
      body: switch (async) {
        AsyncValue(value: final v?) => _Body(view: v, conversationId: conversationId, run: _run),
        AsyncValue(:final error?) => ErrorView(
          error: error,
          onRetry: () => ref.invalidate(provider),
        ),
        _ => const Center(child: CircularProgressIndicator()),
      },
    );
  }
}

class _Body extends ConsumerWidget {
  const _Body({required this.view, required this.conversationId, required this.run});
  final ConversationView view;
  final String conversationId;
  final Future<void> Function(BuildContext, Future<void> Function(), {String? ok}) run;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final d = view.detail;
    final h = d.handoff;
    final now = ref.watch(clockProvider)();
    final me = ref.watch(meProvider);
    final ctrl = ref.read(conversationProvider(conversationId).notifier);
    final items = _timeline(view, now, ctrl);

    return Column(
      children: [
        if (me?.readOnly ?? false)
          const Aviso(
            tone: Tone.erro,
            icon: Icons.lock_outline,
            text: 'Imobiliária fora de serviço: conversa somente para leitura.',
            dense: true,
          ),
        if (d.optedOut)
          const Aviso(
            dense: true,
            text:
                'O cliente escreveu PARAR: o assistente não responde mais. Só fale com ele se '
                'for continuação do atendimento que ele pediu.',
          ),
        if (d.window.applies && h?.status == HandoffStatus.assumed) _WindowBanner(d.window, now),
        if (h != null) _SummaryHeader(handoff: h, contact: d.guestContact),
        Expanded(
          child: ListView.builder(
            reverse: true,
            padding: const EdgeInsets.symmetric(horizontal: Esp.e3, vertical: Esp.e3),
            itemCount: items.length + (view.hasMore ? 1 : 0),
            itemBuilder: (_, i) {
              if (i == items.length) {
                return Center(
                  child: TextButton(
                    onPressed: () => run(context, ctrl.loadOlder),
                    child: const Text('Ver mensagens anteriores'),
                  ),
                );
              }
              return items[items.length - 1 - i];
            },
          ),
        ),
        _BottomBar(view: view, conversationId: conversationId, run: run),
      ],
    );
  }

  List<Widget> _timeline(ConversationView v, DateTime now, ConversationController ctrl) {
    final out = <Widget>[];
    String? lastDay;
    for (final m in v.messages) {
      final day = dayHeader(m.createdAt, now);
      if (day != lastDay) {
        out.add(DayDivider(day));
        lastDay = day;
      }
      out.add(MessageBubble(key: ValueKey(m.id), message: m));
    }
    for (final o in v.outbox) {
      out.add(
        OutgoingBubble(
          key: ValueKey('out-${o.clientId}'),
          message: o,
          onRetry: () => ctrl.retry(o.clientId),
          onDiscard: () => ctrl.discard(o.clientId),
        ),
      );
    }
    return out;
  }
}

class _WindowBanner extends StatelessWidget {
  const _WindowBanner(this.window, this.now);
  final WhatsAppWindow window;
  final DateTime now;

  @override
  Widget build(BuildContext context) {
    if (!window.canSendFreeform) {
      return const Aviso(
        dense: true,
        icon: Icons.schedule,
        text:
            'Janela de 24 h do WhatsApp fechada: agora só sai mensagem aprovada (template). '
            'Quando o cliente responder, a conversa livre volta.',
      );
    }
    final left = window.expiresAt!.difference(now);
    return Aviso(
      dense: true,
      tone: left < const Duration(hours: 2) ? Tone.alerta : Tone.info,
      icon: Icons.schedule,
      text:
          'Janela do WhatsApp aberta: fecha em ${remainingLabel(left)} '
          '(${dateTimeSp(window.expiresAt!)}).',
    );
  }
}

class _SummaryHeader extends StatelessWidget {
  const _SummaryHeader({required this.handoff, required this.contact});
  final Handoff handoff;
  final String? contact;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    final h = handoff;
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: t.superficie,
        border: Border(bottom: BorderSide(color: t.borda)),
      ),
      padding: const EdgeInsets.symmetric(horizontal: Esp.e4, vertical: Esp.e3),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(h.summary, style: const TextStyle(fontWeight: FontWeight.w600)),
          Text(
            [h.reasonLabel, ?contact].join(' · '),
            style: TextStyle(color: t.suave, fontSize: 13),
          ),
          if (h.option?.estimateLabel != null)
            Text(
              '${h.option!.code}: ${h.option!.estimateLabel} (estimado, sujeito à confirmação '
              'do corretor)',
              style: TextStyle(color: t.suave, fontSize: 13),
            ),
          if (h.outcome != null) ...[
            const SizedBox(height: Esp.e1),
            Selo(
              'Desfecho: ${h.outcome!.label}',
              tone: h.outcome == Outcome.won ? Tone.ok : Tone.neutro,
            ),
          ],
        ],
      ),
    );
  }
}

class _BottomBar extends ConsumerStatefulWidget {
  const _BottomBar({required this.view, required this.conversationId, required this.run});
  final ConversationView view;
  final String conversationId;
  final Future<void> Function(BuildContext, Future<void> Function(), {String? ok}) run;

  @override
  ConsumerState<_BottomBar> createState() => _BottomBarState();
}

class _BottomBarState extends ConsumerState<_BottomBar> {
  final _text = TextEditingController();
  bool _busy = false;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  ConversationController get _ctrl =>
      ref.read(conversationProvider(widget.conversationId).notifier);

  Future<void> _send() async {
    final text = _text.text.trim();
    if (text.isEmpty) return;
    _text.clear();
    await _ctrl.sendText(text);
  }

  /// D101: escolhe a foto, confere tipo e tamanho no aparelho (o servidor confere de novo),
  /// mostra a prévia com legenda e só então envia.
  Future<void> _attach() async {
    final picker = ref.read(photoPickerProvider);
    final source = picker.hasCamera ? await _askSource() : PhotoSource.gallery;
    if (source == null || !mounted) return;
    final Uint8List? bytes;
    try {
      bytes = await picker.pick(source);
    } on Exception {
      if (mounted) {
        showApiError(
          context,
          const ApiException(
            ErrorCodes.validation,
            'Não foi possível abrir as fotos. Confira a permissão do app nos ajustes.',
          ),
        );
      }
      return;
    }
    if (bytes == null || !mounted) return;
    final problem = imageProblem(bytes);
    if (problem != null) {
      showApiError(context, ApiException(ErrorCodes.validation, problem));
      return;
    }
    final caption = await showImagePreview(context, bytes);
    if (caption == null || !mounted) return;
    await _ctrl.sendImage(bytes, caption: caption);
  }

  Future<PhotoSource?> _askSource() => showModalBottomSheet<PhotoSource>(
    context: context,
    showDragHandle: true,
    builder: (sheet) => SafeArea(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          ListTile(
            key: const Key('foto-galeria'),
            leading: const Icon(Icons.photo_library_outlined),
            title: const Text('Escolher da galeria'),
            onTap: () => Navigator.pop(sheet, PhotoSource.gallery),
          ),
          ListTile(
            key: const Key('foto-camera'),
            leading: const Icon(Icons.photo_camera_outlined),
            title: const Text('Tirar foto'),
            onTap: () => Navigator.pop(sheet, PhotoSource.camera),
          ),
        ],
      ),
    ),
  );

  Future<void> _assume() async {
    setState(() => _busy = true);
    await widget.run(context, _ctrl.assume, ok: 'Você assumiu a conversa.');
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _template() async {
    final name = await showTemplateSheet(context, widget.conversationId);
    if (name != null && mounted) {
      await widget.run(context, () => _ctrl.sendTemplate(name), ok: 'Template enviado.');
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    final d = widget.view.detail;
    final me = ref.watch(meProvider);
    final h = d.handoff;
    final Widget child;
    if (h != null && h.status == HandoffStatus.open && !(me?.readOnly ?? true)) {
      child = SizedBox(
        width: double.infinity,
        child: FilledButton.icon(
          key: const Key('assumir'),
          onPressed: _busy ? null : _assume,
          icon: const Icon(Icons.pan_tool_alt_outlined),
          label: const Text('Assumir esta conversa'),
        ),
      );
    } else if (!d.canReply) {
      child = Row(
        children: [
          Icon(Icons.lock_outline, size: 18, color: t.suave),
          const SizedBox(width: Esp.e2),
          Expanded(
            child: Text(
              d.replyBlockReason ?? 'Você não pode responder esta conversa.',
              key: const Key('motivo-bloqueio'),
              style: TextStyle(color: t.suave),
            ),
          ),
        ],
      );
    } else if (d.window.applies && !d.window.canSendFreeform) {
      child = SizedBox(
        width: double.infinity,
        child: OutlinedButton.icon(
          key: const Key('enviar-template'),
          onPressed: _template,
          icon: const Icon(Icons.mark_chat_read_outlined),
          label: const Text('Enviar mensagem aprovada (template)'),
        ),
      );
    } else {
      child = Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          IconButton(
            key: const Key('anexar'),
            tooltip: 'Anexar imagem',
            onPressed: _attach,
            icon: const Icon(Icons.attach_file),
          ),
          Expanded(
            child: TextField(
              key: const Key('campo-mensagem'),
              controller: _text,
              minLines: 1,
              maxLines: 5,
              maxLength: 4096,
              textInputAction: TextInputAction.newline,
              decoration: const InputDecoration(
                hintText: 'Escreva para o cliente',
                counterText: '',
                isDense: true,
              ),
            ),
          ),
          const SizedBox(width: Esp.e2),
          IconButton.filled(
            key: const Key('enviar'),
            tooltip: 'Enviar',
            onPressed: _send,
            icon: const Icon(Icons.send),
          ),
        ],
      );
    }
    return SafeArea(
      top: false,
      child: Container(
        decoration: BoxDecoration(
          color: t.superficie,
          border: Border(top: BorderSide(color: t.borda)),
        ),
        padding: const EdgeInsets.all(Esp.e3),
        child: child,
      ),
    );
  }
}

/// Prévia da foto antes de enviar. Devolve a legenda (pode ser vazia) ou `null` se cancelar.
Future<String?> showImagePreview(BuildContext context, Uint8List bytes) =>
    showDialog<String>(context: context, builder: (_) => _ImagePreview(bytes));

class _ImagePreview extends StatefulWidget {
  const _ImagePreview(this.bytes);
  final Uint8List bytes;
  @override
  State<_ImagePreview> createState() => _ImagePreviewState();
}

class _ImagePreviewState extends State<_ImagePreview> {
  final _caption = TextEditingController();

  @override
  void dispose() {
    _caption.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Enviar imagem'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ClipRRect(
            borderRadius: BorderRadius.circular(Esp.rMd),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 280),
              child: Image.memory(
                widget.bytes,
                key: const Key('previa-imagem'),
                fit: BoxFit.contain,
              ),
            ),
          ),
          const SizedBox(height: Esp.e3),
          TextField(
            key: const Key('legenda'),
            controller: _caption,
            maxLength: maxCaptionLength,
            maxLines: 3,
            minLines: 1,
            decoration: const InputDecoration(labelText: 'Legenda (opcional)'),
          ),
          Text(
            'Localização e dados da câmera são removidos antes do envio.',
            style: TextStyle(fontSize: 12, color: context.farol.suave),
          ),
        ],
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancelar')),
      FilledButton(
        key: const Key('enviar-imagem'),
        onPressed: () => Navigator.pop(context, _caption.text.trim()),
        child: const Text('Enviar'),
      ),
    ],
  );
}

/// Abre a conversa a partir de qualquer tela (ex.: agenda → chat do cliente).
void openConversation(BuildContext context, String conversationId) =>
    context.push('/conversa/$conversationId');
