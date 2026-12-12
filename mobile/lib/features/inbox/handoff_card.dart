/// Cartão de passagem (mesma informação do `_handoff_card.html` do painel, D071).
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/format.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';

class HandoffCard extends ConsumerWidget {
  const HandoffCard({
    super.key,
    required this.handoff,
    required this.onOpen,
    this.onAssume,
    this.selected = false,
  });

  final Handoff handoff;
  final VoidCallback onOpen;

  /// `null` quando não dá para assumir (somente leitura, já assumida).
  final VoidCallback? onAssume;
  final bool selected;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = context.farol;
    final now = ref.watch(clockProvider)();
    final h = handoff;
    final long = h.status == HandoffStatus.open && waitingLong(h.createdAt, now);
    final statusSelo = switch (h.status) {
      HandoffStatus.open => Selo(
        waitingLabel(h.createdAt, now),
        tone: long ? Tone.alerta : Tone.info,
      ),
      HandoffStatus.assumed => Selo(
        h.assumedByMe
            ? 'Assumida por você${h.assumedAt != null ? ' · ${timeSp(h.assumedAt!)}' : ''}'
            : 'Assumida por ${h.assumedBy?.name ?? 'alguém da equipe'}',
        tone: Tone.info,
      ),
      HandoffStatus.closed => Selo(
        h.outcome?.label ?? 'Encerrada',
        tone: h.outcome == Outcome.won ? Tone.ok : Tone.neutro,
      ),
    };
    return Card(
      key: ValueKey('passagem-${h.id}'),
      color: selected ? t.acentoSuave : null,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(Esp.rLg),
        side: BorderSide(color: long ? t.alerta : t.borda, width: long ? 2 : 1),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(Esp.rLg),
        onTap: onOpen,
        child: Padding(
          padding: const EdgeInsets.all(Esp.e4),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(
                spacing: Esp.e2,
                runSpacing: Esp.e1,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  if (h.status == HandoffStatus.open) UrgencyDot(urgencyOf(h.createdAt, now)),
                  statusSelo,
                  ChannelSelo(h.channel),
                  if (h.unreadCount > 0)
                    Selo('${h.unreadCount} nova${h.unreadCount > 1 ? 's' : ''}', tone: Tone.ok),
                ],
              ),
              const SizedBox(height: Esp.e3),
              Text(h.summary, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 16)),
              const SizedBox(height: Esp.e1),
              Text(
                [h.guestName, ?h.guestContact, h.reasonLabel].join(' · '),
                style: TextStyle(color: t.suave),
              ),
              if (h.optedOut) ...[
                const SizedBox(height: Esp.e2),
                const Selo('Saiu (PARAR)', tone: Tone.alerta),
              ],
              if (h.option != null) ...[
                const SizedBox(height: Esp.e3),
                _OptionBox(option: h.option!),
              ],
              if (h.status == HandoffStatus.open && onAssume != null) ...[
                const SizedBox(height: Esp.e3),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(onPressed: onAssume, child: const Text('Assumir')),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _OptionBox extends StatelessWidget {
  const _OptionBox({required this.option});
  final HandoffOption option;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(Esp.e3),
      decoration: BoxDecoration(color: t.superficie2, borderRadius: BorderRadius.circular(Esp.rMd)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '${option.code}${option.title != null ? ' · ${option.title}' : ''}',
            style: const TextStyle(fontWeight: FontWeight.w600),
          ),
          if (option.estimateLabel != null) ...[
            Text(option.estimateLabel!),
            Text(
              'Valor estimado, sujeito à confirmação do corretor.',
              style: TextStyle(color: t.suave, fontSize: 12),
            ),
          ],
        ],
      ),
    );
  }
}

/// Bolinha de SLA (verde, âmbar, vermelha) com o nível dito em voz pelo leitor de tela, para não
/// depender só da cor.
class UrgencyDot extends StatelessWidget {
  const UrgencyDot(this.urgency, {super.key});
  final Urgency urgency;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    final color = switch (urgency) {
      Urgency.normal => t.ok,
      Urgency.atencao => t.alerta,
      Urgency.urgente => t.erro,
    };
    return Semantics(
      label: urgency.label,
      child: Tooltip(
        message: urgency.label,
        child: Container(
          key: Key('sla-${urgency.name}'),
          width: 12,
          height: 12,
          decoration: BoxDecoration(color: color, shape: BoxShape.circle),
        ),
      ),
    );
  }
}
