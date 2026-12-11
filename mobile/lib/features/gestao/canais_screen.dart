/// Saúde dos canais (só gestor): WhatsApp (API oficial), Telegram e chat do site.
/// Conectar/desconectar continua no painel web (credenciais não passam pelo app).
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';
import 'assistente_screen.dart';

class CanaisScreen extends ConsumerWidget {
  const CanaisScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(settingsProvider);
    final t = context.farol;
    return Scaffold(
      appBar: AppBar(title: const Text('Canais')),
      body: switch (async) {
        AsyncValue(value: final s?) => Readable(
          child: RefreshIndicator(
            onRefresh: () => ref.refresh(settingsProvider.future),
            child: ListView(
              padding: const EdgeInsets.all(Esp.e4),
              children: [
                for (final c in s.channels) ...[
                  Card(
                    key: ValueKey('canal-${c.channel.name}'),
                    child: Padding(
                      padding: const EdgeInsets.all(Esp.e4),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Icon(channelIcon(c.channel)),
                              const SizedBox(width: Esp.e2),
                              Expanded(
                                child: Text(
                                  c.channel.label,
                                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
                                ),
                              ),
                              Selo(
                                switch (c.level) {
                                  ChannelHealthLevel.ok => 'Funcionando',
                                  ChannelHealthLevel.warning => 'Atenção',
                                  ChannelHealthLevel.error => 'Com problema',
                                  ChannelHealthLevel.off => 'Desligado',
                                },
                                tone: switch (c.level) {
                                  ChannelHealthLevel.ok => Tone.ok,
                                  ChannelHealthLevel.warning => Tone.alerta,
                                  ChannelHealthLevel.error => Tone.erro,
                                  ChannelHealthLevel.off => Tone.neutro,
                                },
                              ),
                            ],
                          ),
                          const SizedBox(height: Esp.e2),
                          Text(c.detail),
                          if (c.lastInboundAt != null || c.lastOutboundAt != null) ...[
                            const SizedBox(height: Esp.e1),
                            Text(
                              [
                                if (c.lastInboundAt != null)
                                  'Última recebida: ${dateTimeSp(c.lastInboundAt!)}',
                                if (c.lastOutboundAt != null)
                                  'Última enviada: ${dateTimeSp(c.lastOutboundAt!)}',
                              ].join(' · '),
                              style: TextStyle(color: t.suave, fontSize: 13),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: Esp.e3),
                ],
                Text(
                  'Para conectar um número ou bot, use o painel web (Canais).',
                  style: TextStyle(color: t.suave, fontSize: 13),
                ),
              ],
            ),
          ),
        ),
        AsyncValue(:final error?) => ErrorView(
          error: error,
          onRetry: () => ref.invalidate(settingsProvider),
        ),
        _ => const Center(child: CircularProgressIndicator()),
      },
    );
  }
}
