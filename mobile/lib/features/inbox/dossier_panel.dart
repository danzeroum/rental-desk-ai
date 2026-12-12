/// "Dossiê do Atendimento": terceiro painel em telas bem largas (≥ 1200 px, Mac e monitor),
/// ao lado da conversa. Reúne o que a pessoa da equipe precisa ver sem rolar a conversa:
/// cliente, pedido, opção com o valor estimado (sempre com o aviso do corretor), quem atende,
/// desfecho e a janela do WhatsApp. Tudo vem da API (nada é calculado aqui).
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/format.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';
import 'inbox_controllers.dart';

/// A partir desta largura a tela de Passagens ganha o dossiê.
const dossierBreakpoint = 1200.0;
const dossierWidth = 320.0;

/// Aberto ou recolhido (só na memória da sessão do app).
class DossierController extends Notifier<bool> {
  @override
  bool build() => true;
  void toggle() => state = !state;
}

final dossierOpenProvider = NotifierProvider<DossierController, bool>(DossierController.new);

class DossierPanel extends ConsumerWidget {
  const DossierPanel({super.key, required this.conversationId});
  final String conversationId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = context.farol;
    final view = ref.watch(conversationProvider(conversationId)).value;
    final now = ref.watch(clockProvider)();
    return Material(
      key: const Key('dossie'),
      color: t.superficie,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(Esp.e4, Esp.e3, Esp.e2, Esp.e2),
            child: Row(
              children: [
                Expanded(
                  child: Semantics(
                    header: true,
                    child: Text(
                      'Dossiê do Atendimento',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                  ),
                ),
                IconButton(
                  key: const Key('recolher-dossie'),
                  tooltip: 'Recolher dossiê',
                  icon: const Icon(Icons.chevron_right),
                  onPressed: ref.read(dossierOpenProvider.notifier).toggle,
                ),
              ],
            ),
          ),
          const Divider(height: 1),
          Expanded(
            child: view == null
                ? const SkeletonList(count: 3, lines: 2)
                : ListView(
                    padding: const EdgeInsets.all(Esp.e4),
                    children: _sections(context, view.detail, now),
                  ),
          ),
        ],
      ),
    );
  }

  List<Widget> _sections(BuildContext context, ConversationDetail d, DateTime now) {
    final h = d.handoff;
    final t = context.farol;
    return [
      _Section('Cliente', [
        _Line(Icons.person_outline, d.guestName),
        if (d.guestContact != null) _Line(Icons.call_outlined, d.guestContact!),
        _Line(channelIcon(d.channel), d.channel.label),
        if (d.optedOut) const Selo('Saiu (PARAR)', tone: Tone.alerta),
      ]),
      if (h != null)
        _Section('Pedido', [
          Text(h.summary, style: const TextStyle(fontWeight: FontWeight.w600)),
          _Line(Icons.flag_outlined, h.reasonLabel),
          if (h.status == HandoffStatus.open) _Line(Icons.schedule, waitingLabel(h.createdAt, now)),
          if (h.option != null) ...[
            const SizedBox(height: Esp.e2),
            Text(
              [h.option!.code, ?h.option!.title].join(' · '),
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
            if (h.option!.estimateLabel != null) ...[
              Text(h.option!.estimateLabel!),
              Text(
                'Valor estimado, sujeito à confirmação do corretor.',
                style: TextStyle(color: t.suave, fontSize: 12),
              ),
            ],
          ],
        ]),
      if (h != null)
        _Section('Atendimento', [
          _Line(Icons.support_agent_outlined, switch (h.status) {
            HandoffStatus.open => 'Esperando alguém da equipe',
            HandoffStatus.assumed =>
              h.assumedByMe ? 'Com você' : 'Com ${h.assumedBy?.name ?? 'alguém da equipe'}',
            HandoffStatus.closed => 'Encerrada',
          }),
          _Line(
            Icons.smart_toy_outlined,
            d.assistantMuted ? 'Assistente em silêncio' : 'Assistente atendendo',
          ),
          if (h.outcome != null)
            Selo(
              'Desfecho: ${h.outcome!.label}',
              tone: h.outcome == Outcome.won ? Tone.ok : Tone.neutro,
            ),
        ]),
      if (d.window.applies)
        _Section('WhatsApp', [
          _Line(
            Icons.schedule,
            d.window.canSendFreeform && d.window.expiresAt != null
                ? 'Janela aberta até ${dateTimeSp(d.window.expiresAt!)}'
                : 'Janela de 24 h fechada: só mensagem aprovada',
          ),
        ]),
    ];
  }
}

class _Section extends StatelessWidget {
  const _Section(this.title, this.children);
  final String title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: Esp.e6),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          header: true,
          child: Text(
            title.toUpperCase(),
            style: TextStyle(
              fontSize: 12,
              letterSpacing: .6,
              fontWeight: FontWeight.w700,
              color: context.farol.suave,
            ),
          ),
        ),
        const SizedBox(height: Esp.e2),
        ...children,
      ],
    ),
  );
}

class _Line extends StatelessWidget {
  const _Line(this.icon, this.text);
  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: Esp.e1),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 18, color: context.farol.suave),
        const SizedBox(width: Esp.e2),
        Expanded(child: Text(text)),
      ],
    ),
  );
}
