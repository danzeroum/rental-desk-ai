/// Resultados: gestor vê a imobiliária (conversão, espera, ranking da equipe); corretor vê
/// só os próprios números.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/format.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';

class ResultsPeriodController extends Notifier<ResultsPeriod> {
  @override
  ResultsPeriod build() => ResultsPeriod.d7;
  void set(ResultsPeriod p) => state = p;
}

final resultsPeriodProvider = NotifierProvider<ResultsPeriodController, ResultsPeriod>(
  ResultsPeriodController.new,
);

final resultsProvider = FutureProvider.autoDispose<Results>((ref) {
  return ref.watch(apiProvider).results(ref.watch(resultsPeriodProvider));
});

class ResultadosScreen extends ConsumerWidget {
  const ResultadosScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final period = ref.watch(resultsPeriodProvider);
    final async = ref.watch(resultsProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Resultados')),
      body: Readable(
        child: ListView(
          padding: const EdgeInsets.all(Esp.e4),
          children: [
            SegmentedButton<ResultsPeriod>(
              showSelectedIcon: false,
              segments: [
                for (final p in ResultsPeriod.values) ButtonSegment(value: p, label: Text(p.label)),
              ],
              selected: {period},
              onSelectionChanged: (s) => ref.read(resultsPeriodProvider.notifier).set(s.first),
            ),
            const SizedBox(height: Esp.e4),
            switch (async) {
              AsyncValue(value: final r?) => _ResultsBody(results: r),
              AsyncValue(:final error?) => ErrorView(
                error: error,
                onRetry: () => ref.invalidate(resultsProvider),
              ),
              _ => const Padding(
                padding: EdgeInsets.all(Esp.e8),
                child: Center(child: CircularProgressIndicator()),
              ),
            },
          ],
        ),
      ),
    );
  }
}

class _ResultsBody extends StatelessWidget {
  const _ResultsBody({required this.results});
  final Results results;

  @override
  Widget build(BuildContext context) {
    final r = results;
    final t = context.farol;
    final mine = r.scope == 'me';
    final kpis = <(String, String, String?)>[
      if (!mine) ('Contatos', '${r.contacts}', 'conversas iniciadas'),
      (mine ? 'Minhas passagens' : 'Passagens', '${r.handoffs}', null),
      if (!mine) ('Abertas agora', '${r.openHandoffs}', 'esperando alguém assumir'),
      ('Conversão', percent(r.conversion), 'Fechou ÷ (Fechou + Perdeu)'),
      ('Fechou', '${r.won}', null),
      ('Perdeu', '${r.lost}', null),
      ('Pendentes', '${r.pending}', null),
      (
        mine ? 'Meu tempo até assumir' : 'Espera média',
        r.avgWaitMinutes == null ? '—' : '${r.avgWaitMinutes} min',
        'da passagem até alguém assumir',
      ),
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          mine ? 'Seus números · ${r.rangeLabel}' : r.rangeLabel,
          style: TextStyle(color: t.suave),
        ),
        const SizedBox(height: Esp.e3),
        LayoutBuilder(
          builder: (context, c) {
            final cols = c.maxWidth >= 600 ? 4 : 2;
            final w = (c.maxWidth - (cols - 1) * Esp.e3) / cols;
            return Wrap(
              spacing: Esp.e3,
              runSpacing: Esp.e3,
              children: [
                for (final k in kpis)
                  SizedBox(
                    width: w,
                    child: Card(
                      child: Padding(
                        padding: const EdgeInsets.all(Esp.e3),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(k.$1, style: TextStyle(color: t.suave, fontSize: 13)),
                            Text(
                              k.$2,
                              key: ValueKey('kpi-${k.$1}'),
                              style: const TextStyle(
                                fontSize: 26,
                                fontWeight: FontWeight.w700,
                                fontFeatures: [FontFeature.tabularFigures()],
                              ),
                            ),
                            if (k.$3 != null)
                              Text(k.$3!, style: TextStyle(color: t.suave, fontSize: 11)),
                          ],
                        ),
                      ),
                    ),
                  ),
              ],
            );
          },
        ),
        if (!mine && r.team.isNotEmpty) ...[
          const SectionTitle('Equipe'),
          Card(
            child: Column(
              children: [
                for (final m in r.team)
                  ListTile(
                    key: ValueKey('ranking-${m.user.id}'),
                    title: Text(m.user.name),
                    subtitle: Text(
                      '${plural(m.handoffs, 'passagem', 'passagens')} · ${m.won} fechou · '
                      '${m.lost} perdeu'
                      '${m.avgResponseMinutes != null ? ' · assume em ${m.avgResponseMinutes} min' : ''}',
                    ),
                    trailing: Selo(
                      percent(m.won + m.lost == 0 ? null : m.won / (m.won + m.lost)),
                      tone: Tone.info,
                    ),
                  ),
              ],
            ),
          ),
        ],
        if (mine)
          Padding(
            padding: const EdgeInsets.only(top: Esp.e4),
            child: Text(
              'Os resultados da imobiliária toda ficam com o gestor.',
              style: TextStyle(color: t.suave, fontSize: 13),
            ),
          ),
      ],
    );
  }
}
