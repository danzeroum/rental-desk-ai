/// Componentes visuais compartilhados (equivalentes a `.selo`, `.aviso`, `.vazio` do painel).
library;

import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';
import '../errors.dart';
import '../theme/farol.dart';

enum Tone { neutro, info, ok, alerta, erro }

extension ToneColors on Tone {
  (Color bg, Color fg) colors(FarolTokens t) => switch (this) {
    Tone.neutro => (t.superficie2, t.texto),
    Tone.info => (t.acentoSuave, t.acento),
    Tone.ok => (t.okSuave, t.ok),
    Tone.alerta => (t.alertaSuave, t.alerta),
    Tone.erro => (t.erroSuave, t.erro),
  };
}

/// Selo em pílula (status, contagem, canal).
class Selo extends StatelessWidget {
  const Selo(this.text, {super.key, this.tone = Tone.neutro, this.icon});
  final String text;
  final Tone tone;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final (bg, fg) = tone.colors(context.farol);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: Esp.e2, vertical: 2),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(999)),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (icon != null) ...[Icon(icon, size: 14, color: fg), const SizedBox(width: 4)],
          Flexible(
            child: Text(
              text,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(color: fg, fontSize: 12, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
    );
  }
}

IconData channelIcon(Channel c) => switch (c) {
  Channel.whatsapp => Icons.chat,
  Channel.telegram => Icons.send,
  Channel.web => Icons.language,
};

class ChannelSelo extends StatelessWidget {
  const ChannelSelo(this.channel, {super.key});
  final Channel channel;
  @override
  Widget build(BuildContext context) =>
      Selo(channel.label, icon: channelIcon(channel), tone: Tone.neutro);
}

/// Faixa de aviso (`.aviso` do painel) com ícone, texto e ação opcional.
class Aviso extends StatelessWidget {
  const Aviso({
    super.key,
    required this.text,
    this.tone = Tone.alerta,
    this.icon,
    this.action,
    this.onAction,
    this.dense = false,
  });
  final String text;
  final Tone tone;
  final IconData? icon;
  final String? action;
  final VoidCallback? onAction;
  final bool dense;

  @override
  Widget build(BuildContext context) {
    final (bg, fg) = tone.colors(context.farol);
    final defaultIcon = switch (tone) {
      Tone.erro => Icons.error_outline,
      Tone.ok => Icons.check_circle_outline,
      Tone.info => Icons.info_outline,
      _ => Icons.warning_amber_rounded,
    };
    return Semantics(
      liveRegion: true,
      child: Container(
        width: double.infinity,
        color: bg,
        padding: EdgeInsets.symmetric(horizontal: Esp.e4, vertical: dense ? Esp.e2 : Esp.e3),
        child: Row(
          children: [
            Icon(icon ?? defaultIcon, color: fg, size: 20),
            const SizedBox(width: Esp.e2),
            Expanded(
              child: Text(text, style: TextStyle(color: fg)),
            ),
            if (action != null)
              TextButton(
                onPressed: onAction,
                style: TextButton.styleFrom(foregroundColor: fg),
                child: Text(action!),
              ),
          ],
        ),
      ),
    );
  }
}

class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.title, this.hint, this.icon = Icons.inbox_outlined});
  final String title;
  final String? hint;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(Esp.e8),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 48, color: t.suave),
            const SizedBox(height: Esp.e3),
            Text(
              title,
              textAlign: TextAlign.center,
              style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 16),
            ),
            if (hint != null) ...[
              const SizedBox(height: Esp.e2),
              Text(
                hint!,
                textAlign: TextAlign.center,
                style: TextStyle(color: t.suave),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// Erro de carregamento com "Tentar de novo" (sem conexão, servidor fora…).
class ErrorView extends StatelessWidget {
  const ErrorView({super.key, required this.error, required this.onRetry});
  final Object error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final message = error is ApiException
        ? (error as ApiException).message
        : defaultMessageFor(ErrorCodes.server);
    final offline = error is ApiException && (error as ApiException).isNetwork;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(Esp.e6),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              offline ? Icons.wifi_off : Icons.error_outline,
              size: 40,
              color: context.farol.erro,
            ),
            const SizedBox(height: Esp.e3),
            Text(message, textAlign: TextAlign.center),
            const SizedBox(height: Esp.e4),
            OutlinedButton.icon(
              onPressed: onRetry,
              icon: const Icon(Icons.refresh),
              label: const Text('Tentar de novo'),
            ),
          ],
        ),
      ),
    );
  }
}

/// Mostra o erro da API num aviso rápido (texto já em português, vindo do servidor).
void showApiError(BuildContext context, Object error) {
  final message = error is ApiException
      ? error.message
      : error is ArgumentError
      ? '${error.message}'
      : defaultMessageFor(ErrorCodes.server);
  ScaffoldMessenger.maybeOf(context)
    ?..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(message), backgroundColor: context.farol.erro));
}

void showOk(BuildContext context, String message) {
  ScaffoldMessenger.maybeOf(context)
    ?..hideCurrentSnackBar()
    ..showSnackBar(
      SnackBar(
        content: Text(message),
        // Curta: confirmações não podem cobrir o campo de mensagem por muito tempo.
        duration: const Duration(seconds: 2),
      ),
    );
}

/// Confirmação simples ("Pausar o assistente?").
Future<bool> confirm(
  BuildContext context, {
  required String title,
  required String message,
  required String confirmLabel,
  bool danger = false,
}) async {
  final ok = await showDialog<bool>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(title),
      content: Text(message),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancelar')),
        FilledButton(
          style: danger ? FilledButton.styleFrom(backgroundColor: ctx.farol.erro) : null,
          onPressed: () => Navigator.pop(ctx, true),
          child: Text(confirmLabel),
        ),
      ],
    ),
  );
  return ok ?? false;
}

/// Cabeçalho de seção dentro de listas.
class SectionTitle extends StatelessWidget {
  const SectionTitle(this.text, {super.key, this.trailing});
  final String text;
  final Widget? trailing;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(Esp.e4, Esp.e6, Esp.e4, Esp.e2),
    child: Row(
      children: [
        Expanded(
          child: Text(
            text,
            style: Theme.of(context).textTheme.titleMedium
                ?.copyWith(fontWeight: FontWeight.w700, color: context.farol.texto),
          ),
        ),
        ?trailing,
      ],
    ),
  );
}

/// Largura máxima de leitura em telas largas.
class Readable extends StatelessWidget {
  const Readable({super.key, required this.child, this.maxWidth = 760});
  final Widget child;
  final double maxWidth;
  @override
  Widget build(BuildContext context) => Align(
    alignment: Alignment.topCenter,
    child: ConstrainedBox(
      constraints: BoxConstraints(maxWidth: maxWidth),
      child: child,
    ),
  );
}

/// Esqueleto de carregamento: cartões cinza no lugar da lista, sem dado nenhum (evita a tela
/// "pulando" quando a lista chega). Leitores de tela ouvem só "Carregando".
class SkeletonList extends StatelessWidget {
  const SkeletonList({super.key, this.count = 4, this.lines = 3});
  final int count, lines;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    Widget bar(double widthFactor) => FractionallySizedBox(
      alignment: Alignment.centerLeft,
      widthFactor: widthFactor,
      child: Container(
        height: 12,
        margin: const EdgeInsets.only(bottom: Esp.e2),
        decoration: BoxDecoration(
          color: t.superficie2,
          borderRadius: BorderRadius.circular(Esp.rSm),
        ),
      ),
    );
    return Semantics(
      key: const Key('esqueleto'),
      label: 'Carregando',
      liveRegion: true,
      child: ExcludeSemantics(
        child: ListView.separated(
          physics: const NeverScrollableScrollPhysics(),
          padding: const EdgeInsets.all(Esp.e4),
          itemCount: count,
          separatorBuilder: (_, _) => const SizedBox(height: Esp.e3),
          itemBuilder: (_, _) => Container(
            padding: const EdgeInsets.all(Esp.e4),
            decoration: BoxDecoration(
              border: Border.all(color: t.borda),
              borderRadius: BorderRadius.circular(Esp.rLg),
            ),
            child: Column(
              children: [for (var i = 0; i < lines; i++) bar(i == 0 ? .45 : (i.isOdd ? .9 : .7))],
            ),
          ),
        ),
      ),
    );
  }
}
