/// Balões da linha do tempo. Diferença visual clara entre quem fala:
/// cliente (à esquerda, superfície), Assistente IA (à direita, superfície 2 com selo "IA"),
/// equipe (à direita, navy com nome) e sistema (centralizado, discreto).
library;

import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/errors.dart';
import '../../core/format.dart';
import '../../core/media.dart';
import '../../core/theme/farol.dart';
import '../../data/models.dart';
import 'inbox_controllers.dart';

class DayDivider extends StatelessWidget {
  const DayDivider(this.label, {super.key});
  final String label;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: Esp.e3),
    child: Center(
      child: Text(
        label,
        style: TextStyle(fontSize: 12, color: context.farol.suave, fontWeight: FontWeight.w600),
      ),
    ),
  );
}

class MessageBubble extends StatelessWidget {
  const MessageBubble({super.key, required this.message});
  final ChatMessage message;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    final m = message;
    if (m.sender == SenderType.system) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: Esp.e2),
        child: Center(
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: Esp.e3, vertical: Esp.e1),
            decoration: BoxDecoration(
              color: t.superficie2,
              borderRadius: BorderRadius.circular(999),
            ),
            child: Text(
              m.text,
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 12, color: t.suave),
            ),
          ),
        ),
      );
    }
    final incoming = m.sender == SenderType.lead;
    final notice = mediaNotice(kind: m.kind, imageStatus: m.imageStatus);
    final (bg, fg, label, icon) = switch (m.sender) {
      SenderType.lead => (t.superficie, t.texto, null, null),
      SenderType.assistant => (t.superficie2, t.texto, 'Assistente IA', Icons.smart_toy_outlined),
      _ => (
        t.acento,
        t.acentoContraste,
        m.viaBusinessApp
            ? '${m.senderName ?? 'Equipe'} · pelo app do WhatsApp'
            : (m.senderName ?? 'Equipe'),
        Icons.person_outline,
      ),
    };
    return _Frame(
      incoming: incoming,
      semantics:
          '${incoming ? 'Cliente' : label}: '
          '${notice ?? ''}${notice != null && m.text.isNotEmpty ? '. ' : ''}'
          '${m.image == null ? m.text : 'imagem${m.text.isEmpty ? '' : ', ${m.text}'}'}',
      child: Container(
        padding: const EdgeInsets.fromLTRB(Esp.e3, Esp.e2, Esp.e3, Esp.e2),
        decoration: BoxDecoration(
          color: bg,
          border: incoming ? Border.all(color: t.borda) : null,
          borderRadius: BorderRadius.only(
            topLeft: const Radius.circular(Esp.rLg),
            topRight: const Radius.circular(Esp.rLg),
            bottomLeft: Radius.circular(incoming ? 2 : Esp.rLg),
            bottomRight: Radius.circular(incoming ? Esp.rLg : 2),
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (label != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 2),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(icon, size: 14, color: fg.withValues(alpha: .8)),
                    const SizedBox(width: 4),
                    Flexible(
                      child: Text(
                        label,
                        style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: fg.withValues(alpha: .85),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            if (m.kind == 'template')
              Padding(
                padding: const EdgeInsets.only(bottom: 2),
                child: Text(
                  'Template aprovado',
                  style: TextStyle(fontSize: 11, color: fg.withValues(alpha: .75)),
                ),
              ),
            if (m.image != null)
              Padding(
                padding: EdgeInsets.only(bottom: m.text.isEmpty ? 2 : Esp.e1),
                child: ChatImageView(image: m.image!, fg: fg),
              ),
            if (notice != null)
              Padding(
                padding: EdgeInsets.only(bottom: m.text.isEmpty ? 2 : Esp.e1),
                child: _ImageNotice(notice, fg, key: const Key('aviso-midia')),
              ),
            if (m.text.isNotEmpty) Text(m.text, style: TextStyle(color: fg)),
            const SizedBox(height: 2),
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  timeSp(m.createdAt),
                  style: TextStyle(fontSize: 11, color: fg.withValues(alpha: .7)),
                ),
                if (!incoming && m.delivery != null) ...[
                  const SizedBox(width: 4),
                  _DeliveryIcon(m.delivery!, fg),
                ],
              ],
            ),
            if (m.delivery == DeliveryStatus.failed)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  'Não entregue: ${m.deliveryError ?? 'erro no canal'}',
                  style: TextStyle(fontSize: 12, color: t.erroSuave, fontWeight: FontWeight.w600),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// D101: imagem pelo endpoint autenticado, só em memória (sem cache em disco). Expurgada pela
/// retenção → aviso no lugar.
class ChatImageView extends ConsumerWidget {
  const ChatImageView({super.key, required this.image, required this.fg});
  final ChatImage image;
  final Color fg;

  static const _size = 220.0;

  /// Alvo de toque mesmo para imagem minúscula ou ainda decodificando (≥ 48 dp).
  static const _minSize = 96.0;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (image.expired) {
      return _ImageNotice(purgedImageNotice, fg, key: const Key('imagem-expirada'));
    }
    final bytes = ref.watch(chatImageProvider(image.id));
    return switch (bytes) {
      AsyncValue(value: final data?) => Semantics(
        button: true,
        label: 'Abrir imagem em tela cheia',
        child: GestureDetector(
          key: Key('imagem-${image.id}'),
          onTap: () => showImageViewer(context, data),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(Esp.rMd),
            child: ConstrainedBox(
              constraints: const BoxConstraints(
                minWidth: _minSize,
                minHeight: _minSize,
                maxHeight: _size,
                maxWidth: _size,
              ),
              child: Image.memory(data, fit: BoxFit.cover, gaplessPlayback: true),
            ),
          ),
        ),
      ),
      AsyncValue(error: final ApiException e) when e.code == ErrorCodes.mediaPurged => _ImageNotice(
        purgedImageNotice,
        fg,
        key: const Key('imagem-expirada'),
      ),
      AsyncValue(:final error?) when error is ApiException => Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Flexible(child: _ImageNotice('Não foi possível abrir a imagem.', fg)),
          IconButton(
            tooltip: 'Carregar de novo',
            icon: Icon(Icons.refresh, color: fg),
            onPressed: () => ref.invalidate(chatImageProvider(image.id)),
          ),
        ],
      ),
      _ => SizedBox.square(
        dimension: 96,
        child: Center(child: CircularProgressIndicator(color: fg, strokeWidth: 2)),
      ),
    };
  }
}

/// Imagem em tela cheia, com pinça/rolagem para ampliar. Fecha no X, no Esc ou no voltar.
/// Os bytes já estão em memória: nada é gravado em disco (D101).
Future<void> showImageViewer(BuildContext context, Uint8List data) => showDialog<void>(
  context: context,
  barrierColor: Colors.black,
  builder: (dialog) => CallbackShortcuts(
    bindings: {const SingleActivator(LogicalKeyboardKey.escape): () => Navigator.of(dialog).pop()},
    child: Focus(
      autofocus: true,
      child: Dialog.fullscreen(
        key: const Key('visualizador-imagem'),
        backgroundColor: Colors.black,
        child: Stack(
          children: [
            Positioned.fill(
              child: InteractiveViewer(
                minScale: 1,
                maxScale: 5,
                child: Center(
                  child: Semantics(
                    image: true,
                    label: 'Imagem da conversa',
                    child: Image.memory(data, fit: BoxFit.contain),
                  ),
                ),
              ),
            ),
            Positioned(
              top: 0,
              right: 0,
              child: SafeArea(
                child: Padding(
                  padding: const EdgeInsets.all(Esp.e2),
                  child: IconButton.filledTonal(
                    key: const Key('fechar-imagem'),
                    tooltip: 'Fechar (Esc)',
                    icon: const Icon(Icons.close),
                    onPressed: () => Navigator.of(dialog).pop(),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    ),
  ),
);

class _ImageNotice extends StatelessWidget {
  const _ImageNotice(this.text, this.fg, {super.key});
  final String text;
  final Color fg;
  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      Icon(Icons.image_not_supported_outlined, size: 18, color: fg.withValues(alpha: .8)),
      const SizedBox(width: 6),
      Flexible(
        child: Text(
          text,
          style: TextStyle(fontStyle: FontStyle.italic, color: fg.withValues(alpha: .85)),
        ),
      ),
    ],
  );
}

class _DeliveryIcon extends StatelessWidget {
  const _DeliveryIcon(this.status, this.fg);
  final DeliveryStatus status;
  final Color fg;
  @override
  Widget build(BuildContext context) {
    final (icon, tip) = switch (status) {
      DeliveryStatus.pending => (Icons.schedule, 'Enviando'),
      DeliveryStatus.sent => (Icons.check, 'Enviada'),
      DeliveryStatus.delivered => (Icons.done_all, 'Entregue'),
      DeliveryStatus.read => (Icons.done_all, 'Lida'),
      DeliveryStatus.failed => (Icons.error_outline, 'Falhou'),
      DeliveryStatus.simulated => (Icons.science_outlined, 'Simulada'),
    };
    return Tooltip(
      message: tip,
      child: Icon(icon, size: 14, color: fg.withValues(alpha: .8)),
    );
  }
}

class _Frame extends StatelessWidget {
  const _Frame({required this.incoming, required this.child, required this.semantics});
  final bool incoming;
  final Widget child;
  final String semantics;
  @override
  Widget build(BuildContext context) {
    final max = MediaQuery.sizeOf(context).width * .78;
    return Semantics(
      label: semantics,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Align(
          alignment: incoming ? Alignment.centerLeft : Alignment.centerRight,
          child: ConstrainedBox(
            constraints: BoxConstraints(maxWidth: max.clamp(240, 560)),
            child: child,
          ),
        ),
      ),
    );
  }
}

/// Mensagem ainda na fila local (enviando ou com falha para tentar de novo).
class OutgoingBubble extends StatelessWidget {
  const OutgoingBubble({
    super.key,
    required this.message,
    required this.onRetry,
    required this.onDiscard,
  });
  final OutgoingMessage message;
  final VoidCallback onRetry, onDiscard;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    return _Frame(
      incoming: false,
      semantics: message.image == null ? 'Sua mensagem: ${message.text}' : 'Sua imagem',
      child: Container(
        padding: const EdgeInsets.all(Esp.e3),
        decoration: BoxDecoration(
          color: message.failed ? t.erroSuave : t.acentoSuave,
          borderRadius: BorderRadius.circular(Esp.rLg),
          border: Border.all(color: message.failed ? t.erro : t.borda),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            if (message.image != null)
              ClipRRect(
                borderRadius: BorderRadius.circular(Esp.rMd),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxHeight: 160, maxWidth: 160),
                  child: Image.memory(message.image!, fit: BoxFit.cover),
                ),
              ),
            if (message.text.isNotEmpty) Text(message.text, style: TextStyle(color: t.texto)),
            const SizedBox(height: 4),
            if (!message.failed)
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(Icons.schedule, size: 14, color: t.suave),
                  const SizedBox(width: 4),
                  Text('Enviando…', style: TextStyle(fontSize: 11, color: t.suave)),
                ],
              )
            else ...[
              Text(
                message.error!,
                key: const Key('erro-envio'),
                style: TextStyle(fontSize: 12, color: t.erro),
              ),
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  TextButton(onPressed: onDiscard, child: const Text('Descartar')),
                  TextButton(onPressed: onRetry, child: const Text('Tentar de novo')),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}
