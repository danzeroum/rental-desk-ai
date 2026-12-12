/// Agenda de visitas: Hoje / Semana, Minhas / Todas (gestor), confirmar ou pedir outro
/// horário, abrir no mapa e ir para a conversa do cliente.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../app/providers.dart';
import '../../app/realtime.dart';
import '../../core/errors.dart';
import '../../core/format.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';
import '../auth/auth_controller.dart';
import '../inbox/conversation_pane.dart';

class AgendaFilter {
  const AgendaFilter({this.period = VisitPeriod.hoje, this.mineOnly = true});
  final VisitPeriod period;
  final bool mineOnly;

  @override
  bool operator ==(Object other) =>
      other is AgendaFilter && other.period == period && other.mineOnly == mineOnly;
  @override
  int get hashCode => Object.hash(period, mineOnly);
}

class AgendaFilterController extends Notifier<AgendaFilter> {
  @override
  AgendaFilter build() => const AgendaFilter();
  void set(AgendaFilter f) => state = f;
}

final agendaFilterProvider = NotifierProvider<AgendaFilterController, AgendaFilter>(
  AgendaFilterController.new,
);

final visitsProvider = FutureProvider.autoDispose<List<Visit>>((ref) {
  final f = ref.watch(agendaFilterProvider);
  final sub = ref
      .watch(realtimeProvider)
      .stream
      .where((e) => e.type == AppEvent.visitUpdated || RealtimeHub.wantsReload(e))
      .listen((_) => ref.invalidateSelf());
  ref.onDispose(sub.cancel);
  return ref.watch(apiProvider).visits(f.period, mineOnly: f.mineOnly);
});

/// Link do mapa: Apple Maps no iPhone/Mac, Google Maps no resto.
Uri mapsUri(String query, {required bool apple}) => apple
    ? Uri.https('maps.apple.com', '/', {'q': query})
    : Uri.https('www.google.com', '/maps/search/', {'api': '1', 'query': query});

class AgendaScreen extends ConsumerWidget {
  const AgendaScreen({super.key});

  Future<void> _act(
    BuildContext context,
    WidgetRef ref,
    Future<Visit> Function() run,
    String ok,
  ) async {
    try {
      await run();
      ref.invalidate(visitsProvider);
      if (context.mounted) showOk(context, ok);
    } on ApiException catch (e) {
      ref.invalidate(visitsProvider);
      if (context.mounted) showApiError(context, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final me = ref.watch(meProvider);
    final f = ref.watch(agendaFilterProvider);
    final async = ref.watch(visitsProvider);
    final api = ref.read(apiProvider);
    final isGestor = me?.isGestor ?? false;
    final apple = const {
      TargetPlatform.iOS,
      TargetPlatform.macOS,
    }.contains(Theme.of(context).platform);

    return Scaffold(
      appBar: AppBar(title: const Text('Agenda de visitas')),
      body: Readable(
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(Esp.e4, Esp.e2, Esp.e4, 0),
              child: Wrap(
                spacing: Esp.e2,
                runSpacing: Esp.e2,
                children: [
                  for (final p in VisitPeriod.values)
                    ChoiceChip(
                      label: Text(p == VisitPeriod.hoje ? 'Hoje' : 'Próximos 7 dias'),
                      selected: f.period == p,
                      onSelected: (_) => ref
                          .read(agendaFilterProvider.notifier)
                          .set(AgendaFilter(period: p, mineOnly: f.mineOnly)),
                    ),
                  if (isGestor) ...[
                    ChoiceChip(
                      label: const Text('Minhas'),
                      selected: f.mineOnly,
                      onSelected: (_) => ref
                          .read(agendaFilterProvider.notifier)
                          .set(AgendaFilter(period: f.period)),
                    ),
                    ChoiceChip(
                      label: const Text('Todas'),
                      selected: !f.mineOnly,
                      onSelected: (_) => ref
                          .read(agendaFilterProvider.notifier)
                          .set(AgendaFilter(period: f.period, mineOnly: false)),
                    ),
                  ],
                ],
              ),
            ),
            Expanded(
              child: switch (async) {
                AsyncValue(value: final list?) => RefreshIndicator(
                  onRefresh: () => ref.refresh(visitsProvider.future),
                  child: list.isEmpty
                      ? ListView(
                          children: const [
                            EmptyState(
                              icon: Icons.event_available_outlined,
                              title: 'Nenhuma visita neste período',
                              hint:
                                  'Visitas pré-agendadas pelo assistente aparecem aqui para '
                                  'confirmar.',
                            ),
                          ],
                        )
                      : ListView.separated(
                          padding: const EdgeInsets.all(Esp.e4),
                          itemCount: list.length,
                          separatorBuilder: (_, _) => const SizedBox(height: Esp.e3),
                          itemBuilder: (_, i) {
                            final v = list[i];
                            return _VisitCard(
                              visit: v,
                              showBroker: isGestor && !f.mineOnly,
                              onConfirm: () => _act(
                                context,
                                ref,
                                () => api.confirmVisit(v.id),
                                'Visita confirmada.',
                              ),
                              onDecline: () async {
                                final ok = await confirm(
                                  context,
                                  title: 'Pedir outro horário?',
                                  message:
                                      'O pré-agendamento é cancelado e o cliente '
                                      'recebe a mensagem para escolher outro horário.',
                                  confirmLabel: 'Pedir outro horário',
                                );
                                if (ok && context.mounted) {
                                  await _act(
                                    context,
                                    ref,
                                    () => api.declineVisit(v.id),
                                    'Pedido de outro horário enviado.',
                                  );
                                }
                              },
                              onMap: v.mapsQuery == null
                                  ? null
                                  : () => launchUrl(
                                      mapsUri(v.mapsQuery!, apple: apple),
                                      mode: LaunchMode.externalApplication,
                                    ),
                              onChat: v.conversationId == null
                                  ? null
                                  : () => openConversation(context, v.conversationId!),
                            );
                          },
                        ),
                ),
                AsyncValue(:final error?) => ErrorView(
                  error: error,
                  onRetry: () => ref.invalidate(visitsProvider),
                ),
                _ => const Center(child: CircularProgressIndicator()),
              },
            ),
          ],
        ),
      ),
    );
  }
}

class _VisitCard extends StatelessWidget {
  const _VisitCard({
    required this.visit,
    required this.showBroker,
    required this.onConfirm,
    required this.onDecline,
    this.onMap,
    this.onChat,
  });
  final Visit visit;
  final bool showBroker;
  final VoidCallback onConfirm, onDecline;
  final VoidCallback? onMap, onChat;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    final v = visit;
    final local = toSaoPaulo(v.startsAt);
    return Card(
      key: ValueKey('visita-${v.id}'),
      child: Padding(
        padding: const EdgeInsets.all(Esp.e4),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Text(
                  '${dayMonth(local)} · ${timeSp(v.startsAt)}',
                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
                ),
                const SizedBox(width: Esp.e2),
                Selo(
                  v.status.label,
                  tone: v.status == VisitStatus.confirmed
                      ? Tone.ok
                      : v.status == VisitStatus.hold
                      ? Tone.alerta
                      : Tone.neutro,
                ),
              ],
            ),
            const SizedBox(height: Esp.e2),
            Text(
              [?v.propertyCode, ?v.propertyTitle].join(' · '),
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
            Text(
              [
                ?v.neighborhood,
                if (v.guestName != null) 'Cliente: ${v.guestName}',
                if (showBroker) 'Corretor: ${v.broker.name}',
              ].join(' · '),
              style: TextStyle(color: t.suave),
            ),
            // D101: endereço exato só para a equipe (o cliente vê só o bairro).
            if (v.address != null)
              Text(
                [v.address!, ?v.postalCode].join(' · CEP '),
                key: const Key('endereco-visita'),
                style: TextStyle(color: t.suave, fontSize: 13),
              ),
            if (v.holdExpiresAt != null)
              Text(
                'Confirme até ${dateTimeSp(v.holdExpiresAt!)} para não perder o horário.',
                style: TextStyle(color: t.alerta, fontSize: 13),
              ),
            const SizedBox(height: Esp.e3),
            Wrap(
              spacing: Esp.e2,
              runSpacing: Esp.e2,
              children: [
                if (v.canAct) ...[
                  FilledButton(onPressed: onConfirm, child: const Text('Confirmar visita')),
                  OutlinedButton(onPressed: onDecline, child: const Text('Outro horário')),
                ],
                if (onMap != null)
                  OutlinedButton.icon(
                    onPressed: onMap,
                    icon: const Icon(Icons.map_outlined),
                    label: const Text('Mapa'),
                  ),
                if (onChat != null)
                  OutlinedButton.icon(
                    onPressed: onChat,
                    icon: const Icon(Icons.chat_bubble_outline),
                    label: const Text('Conversa'),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
