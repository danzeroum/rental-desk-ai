/// Ficha do imóvel + calendário mensal de disponibilidade. Gestor: bloqueio manual rápido
/// (evita reserva dupla em negociação presencial) e "datas conferidas". Corretor: só consulta.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/errors.dart';
import '../../core/format.dart';
import '../../core/routing/guards.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';
import 'catalog_controllers.dart';
import 'block_dialog.dart';

class ImovelScreen extends ConsumerWidget {
  const ImovelScreen({super.key, required this.code});
  final String code;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(propertyProvider(code));
    return Scaffold(
      appBar: AppBar(title: Text(code)),
      body: switch (async) {
        AsyncValue(value: final p?) => Readable(
          child: ListView(
            padding: const EdgeInsets.only(bottom: Esp.e8),
            children: [
              _Ficha(detail: p),
              AvailabilityCalendar(code: p.summary.code),
            ],
          ),
        ),
        AsyncValue(:final error?) => ErrorView(
          error: error,
          onRetry: () => ref.invalidate(propertyProvider(code)),
        ),
        _ => const Center(child: CircularProgressIndicator()),
      },
    );
  }
}

class _Ficha extends ConsumerWidget {
  const _Ficha({required this.detail});
  final PropertyDetail detail;

  Future<void> _sendToConversation(BuildContext context, WidgetRef ref) async {
    final api = ref.read(apiProvider);
    try {
      final page = await api.handoffs(HandoffFilter.semDesfecho);
      final mine = page.items.where((h) => h.canReply).toList();
      if (!context.mounted) return;
      if (mine.isEmpty) {
        showOk(context, 'Você não tem conversa assumida para enviar a ficha.');
        return;
      }
      final target = await showModalBottomSheet<Handoff>(
        context: context,
        showDragHandle: true,
        builder: (ctx) => ListView(
          shrinkWrap: true,
          children: [
            const ListTile(
              title: Text(
                'Enviar para qual conversa?',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            for (final h in mine)
              ListTile(
                key: ValueKey('destino-${h.id}'),
                leading: const Icon(Icons.chat_bubble_outline),
                title: Text(h.guestName),
                subtitle: Text('${h.channel.label} · ${h.summary}'),
                onTap: () => Navigator.pop(ctx, h),
              ),
            const SizedBox(height: Esp.e4),
          ],
        ),
      );
      if (target == null) return;
      await api.sendPropertyCard(target.conversationId, detail.summary.code);
      if (!context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Ficha enviada para ${target.guestName}.'),
          action: SnackBarAction(
            label: 'Abrir',
            onPressed: () => context.push(Paths.conversa(target.conversationId)),
          ),
        ),
      );
    } on ApiException catch (e) {
      if (context.mounted) showApiError(context, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = context.farol;
    final s = detail.summary;
    return Padding(
      padding: const EdgeInsets.all(Esp.e4),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(Esp.e4),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(s.title, style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: Esp.e2),
              for (final line in detail.fichaLines.skip(1))
                Padding(padding: const EdgeInsets.only(bottom: 2), child: Text(line)),
              if (detail.notes != null) ...[
                const SizedBox(height: Esp.e2),
                Text(detail.notes!, style: TextStyle(color: t.suave)),
              ],
              const SizedBox(height: Esp.e2),
              Text(
                'Valores sujeitos à confirmação do corretor.',
                style: TextStyle(color: t.suave, fontSize: 12),
              ),
              const SizedBox(height: Esp.e3),
              FilledButton.icon(
                key: const Key('enviar-ficha'),
                onPressed: () => _sendToConversation(context, ref),
                icon: const Icon(Icons.send),
                label: const Text('Enviar ficha na conversa'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class AvailabilityCalendar extends ConsumerWidget {
  const AvailabilityCalendar({super.key, required this.code});
  final String code;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final month = ref.watch(monthProvider);
    final key = (code, month);
    final async = ref.watch(availabilityProvider(key));
    final p = month.split('-').map(int.parse).toList();
    final t = context.farol;
    final api = ref.read(apiProvider);

    Future<void> mutate(Future<void> Function() run, String ok) async {
      try {
        await run();
        ref.invalidate(availabilityProvider(key));
        if (context.mounted) showOk(context, ok);
      } on ApiException catch (e) {
        if (context.mounted) showApiError(context, e);
      }
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionTitle(
          'Datas',
          trailing: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              IconButton(
                tooltip: 'Mês anterior',
                onPressed: () => ref.read(monthProvider.notifier).shift(-1),
                icon: const Icon(Icons.chevron_left),
              ),
              Text(monthLabel(p[0], p[1]), key: const Key('mes')),
              IconButton(
                tooltip: 'Próximo mês',
                onPressed: () => ref.read(monthProvider.notifier).shift(1),
                icon: const Icon(Icons.chevron_right),
              ),
            ],
          ),
        ),
        switch (async) {
          AsyncValue(value: final a?) => Padding(
            padding: const EdgeInsets.symmetric(horizontal: Esp.e4),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (a.stale)
                  Padding(
                    padding: const EdgeInsets.only(bottom: Esp.e3),
                    child: ClipRRect(
                      borderRadius: BorderRadius.circular(Esp.rMd),
                      child: Aviso(
                        text:
                            'Datas não conferidas há mais de 24 h: o assistente não confirma '
                            'disponibilidade até alguém conferir.',
                        action: a.canBlock ? 'Datas conferidas' : null,
                        onAction: () => mutate(api.confirmDates, 'Datas marcadas como conferidas.'),
                      ),
                    ),
                  ),
                _MonthGrid(year: p[0], month: p[1], days: a.days),
                const SizedBox(height: Esp.e2),
                Row(
                  children: [
                    _Legend(color: t.okSuave, label: 'Livre'),
                    const SizedBox(width: Esp.e4),
                    _Legend(color: t.erroSuave, label: 'Bloqueado'),
                  ],
                ),
                if (a.blocks.isNotEmpty) ...[
                  const SizedBox(height: Esp.e3),
                  for (final b in a.blocks)
                    ListTile(
                      key: ValueKey('bloqueio-${b.id}'),
                      contentPadding: EdgeInsets.zero,
                      leading: const Icon(Icons.block),
                      title: Text(
                        'Entrada ${dateBr(parseDate(b.startDate))} · saída '
                        '${dateBr(parseDate(b.endDate))}',
                      ),
                      subtitle: Text([b.sourceLabel, ?b.note].join(' · ')),
                      trailing: b.canRemove
                          ? IconButton(
                              tooltip: 'Remover bloqueio',
                              icon: const Icon(Icons.delete_outline),
                              onPressed: () async {
                                final ok = await confirm(
                                  context,
                                  title: 'Remover bloqueio?',
                                  message: 'As datas voltam a aparecer livres para o assistente.',
                                  confirmLabel: 'Remover',
                                  danger: true,
                                );
                                if (ok) {
                                  await mutate(() => api.removeBlock(b.id), 'Bloqueio removido.');
                                }
                              },
                            )
                          : null,
                    ),
                ],
                const SizedBox(height: Esp.e3),
                if (a.canBlock)
                  OutlinedButton.icon(
                    key: const Key('bloquear-datas'),
                    onPressed: () async {
                      final r = await showBlockDialog(context, ref.read(clockProvider)());
                      if (r != null) {
                        await mutate(
                          () => api.createBlock(code, r.start, r.end, note: r.note),
                          'Datas bloqueadas.',
                        );
                      }
                    },
                    icon: const Icon(Icons.event_busy),
                    label: const Text('Bloquear datas'),
                  )
                else
                  Text(
                    'Para bloquear datas, fale com o gestor.',
                    style: TextStyle(color: t.suave, fontSize: 13),
                  ),
              ],
            ),
          ),
          AsyncValue(:final error?) => ErrorView(
            error: error,
            onRetry: () => ref.invalidate(availabilityProvider(key)),
          ),
          _ => const Padding(
            padding: EdgeInsets.all(Esp.e6),
            child: Center(child: CircularProgressIndicator()),
          ),
        },
      ],
    );
  }
}

class _Legend extends StatelessWidget {
  const _Legend({required this.color, required this.label});
  final Color color;
  final String label;
  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      Container(
        width: 14,
        height: 14,
        decoration: BoxDecoration(
          color: color,
          borderRadius: BorderRadius.circular(3),
          border: Border.all(color: context.farol.borda),
        ),
      ),
      const SizedBox(width: Esp.e1),
      Text(label, style: const TextStyle(fontSize: 13)),
    ],
  );
}

class _MonthGrid extends StatelessWidget {
  const _MonthGrid({required this.year, required this.month, required this.days});
  final int year, month;
  final Map<String, DayStatus> days;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    final first = DateTime.utc(year, month);
    final lead = first.weekday - 1; // segunda = 0
    final count = DateTime.utc(year, month + 1).difference(first).inDays;
    const heads = ['S', 'T', 'Q', 'Q', 'S', 'S', 'D'];
    return Column(
      children: [
        Row(
          children: [
            for (final h in heads)
              Expanded(
                child: Center(
                  child: Text(
                    h,
                    style: TextStyle(color: t.suave, fontWeight: FontWeight.w600),
                  ),
                ),
              ),
          ],
        ),
        const SizedBox(height: Esp.e1),
        GridView.count(
          crossAxisCount: 7,
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          mainAxisSpacing: 4,
          crossAxisSpacing: 4,
          childAspectRatio: 1.3,
          children: [
            for (var i = 0; i < lead; i++) const SizedBox.shrink(),
            for (var d = 1; d <= count; d++)
              Builder(
                builder: (_) {
                  final iso = isoDate(DateTime.utc(year, month, d));
                  final blocked = days[iso] == DayStatus.blocked;
                  return Semantics(
                    label: '$d, ${blocked ? 'bloqueado' : 'livre'}',
                    child: Container(
                      key: ValueKey('dia-$iso'),
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                        color: blocked ? t.erroSuave : t.okSuave,
                        borderRadius: BorderRadius.circular(Esp.rSm),
                      ),
                      child: Text(
                        '$d',
                        style: TextStyle(
                          color: blocked ? t.erro : t.ok,
                          fontWeight: FontWeight.w600,
                          decoration: blocked ? TextDecoration.lineThrough : null,
                        ),
                      ),
                    ),
                  );
                },
              ),
          ],
        ),
      ],
    );
  }
}
