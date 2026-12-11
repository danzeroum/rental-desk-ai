/// Catálogo rápido: busca por código (ex.: RIVI1087), bairro, quartos e diária máxima.
/// A edição da planilha continua só no painel web.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../core/routing/guards.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';
import 'catalog_controllers.dart';

class CatalogQueryController extends Notifier<CatalogQuery> {
  @override
  CatalogQuery build() => const CatalogQuery();
  void set(CatalogQuery q) => state = q;
}

final catalogQueryProvider = NotifierProvider<CatalogQueryController, CatalogQuery>(
  CatalogQueryController.new,
);

const _priceSteps = [50000, 80000, 120000, 200000];

class ImoveisScreen extends ConsumerWidget {
  const ImoveisScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final q = ref.watch(catalogQueryProvider);
    final async = ref.watch(catalogSearchProvider(q));
    final ctrl = ref.read(catalogQueryProvider.notifier);
    final hoods = async.value?.neighborhoods ?? const <String>[];
    CatalogQuery copy({
      String? text,
      String? hood,
      int? beds,
      int? price,
      bool clearHood = false,
      bool clearBeds = false,
      bool clearPrice = false,
    }) => CatalogQuery(
      text: text ?? q.text,
      neighborhood: clearHood ? null : (hood ?? q.neighborhood),
      minBedrooms: clearBeds ? null : (beds ?? q.minBedrooms),
      maxPriceCents: clearPrice ? null : (price ?? q.maxPriceCents),
    );

    return Scaffold(
      appBar: AppBar(title: const Text('Imóveis')),
      body: Readable(
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(Esp.e4, Esp.e2, Esp.e4, 0),
              child: TextField(
                key: const Key('busca-imovel'),
                decoration: const InputDecoration(
                  prefixIcon: Icon(Icons.search),
                  hintText: 'Código, nome ou bairro (ex.: RIVI1087)',
                ),
                onChanged: (v) => ctrl.set(copy(text: v)),
              ),
            ),
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: Esp.e4, vertical: Esp.e2),
              child: Row(
                children: [
                  _MenuChip<String>(
                    label: q.neighborhood ?? 'Bairro',
                    active: q.neighborhood != null,
                    options: {for (final h in hoods) h: h},
                    onSelected: (v) => ctrl.set(v == null ? copy(clearHood: true) : copy(hood: v)),
                  ),
                  const SizedBox(width: Esp.e2),
                  _MenuChip<int>(
                    label: q.minBedrooms == null ? 'Quartos' : '${q.minBedrooms}+ quartos',
                    active: q.minBedrooms != null,
                    options: {
                      for (final n in [1, 2, 3, 4, 5]) n: '$n ou mais',
                    },
                    onSelected: (v) => ctrl.set(v == null ? copy(clearBeds: true) : copy(beds: v)),
                  ),
                  const SizedBox(width: Esp.e2),
                  _MenuChip<int>(
                    label: q.maxPriceCents == null ? 'Diária até' : 'Até ${brl(q.maxPriceCents!)}',
                    active: q.maxPriceCents != null,
                    options: {for (final p in _priceSteps) p: 'Até ${brl(p)}'},
                    onSelected: (v) =>
                        ctrl.set(v == null ? copy(clearPrice: true) : copy(price: v)),
                  ),
                ],
              ),
            ),
            Expanded(
              child: switch (async) {
                AsyncValue(value: final page?) =>
                  page.items.isEmpty
                      ? const EmptyState(
                          icon: Icons.search_off,
                          title: 'Nenhum imóvel encontrado',
                          hint: 'Tente outro código ou tire um filtro.',
                        )
                      : ListView.separated(
                          padding: const EdgeInsets.all(Esp.e4),
                          itemCount: page.items.length,
                          separatorBuilder: (_, _) => const SizedBox(height: Esp.e3),
                          itemBuilder: (_, i) => PropertyTile(property: page.items[i]),
                        ),
                AsyncValue(:final error?) => ErrorView(
                  error: error,
                  onRetry: () => ref.invalidate(catalogSearchProvider(q)),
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

class _MenuChip<T> extends StatelessWidget {
  const _MenuChip({
    required this.label,
    required this.active,
    required this.options,
    required this.onSelected,
  });
  final String label;
  final bool active;
  final Map<T, String> options;
  final void Function(T?) onSelected;

  @override
  Widget build(BuildContext context) {
    return PopupMenuButton<T?>(
      onSelected: onSelected,
      itemBuilder: (_) => [
        PopupMenuItem<T?>(value: null, child: const Text('Qualquer')),
        for (final e in options.entries) PopupMenuItem<T?>(value: e.key, child: Text(e.value)),
      ],
      child: Chip(
        label: Text(label),
        avatar: Icon(active ? Icons.filter_alt : Icons.arrow_drop_down, size: 18),
        backgroundColor: active ? context.farol.acentoSuave : null,
      ),
    );
  }
}

class PropertyTile extends StatelessWidget {
  const PropertyTile({super.key, required this.property});
  final PropertySummary property;

  @override
  Widget build(BuildContext context) {
    final p = property;
    final t = context.farol;
    return Card(
      key: ValueKey('imovel-${p.code}'),
      child: InkWell(
        borderRadius: BorderRadius.circular(Esp.rLg),
        onTap: () => context.push(Paths.imovel(p.code)),
        child: Padding(
          padding: const EdgeInsets.all(Esp.e4),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Selo(p.code, tone: Tone.info),
                  const SizedBox(width: Esp.e2),
                  Expanded(
                    child: Text(
                      p.title,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 16),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: Esp.e2),
              Text(
                [
                  ?p.typeLabel,
                  ?p.neighborhood,
                  if (p.bedrooms != null) plural(p.bedrooms!, 'quarto', 'quartos'),
                  if (p.maxGuests != null) 'até ${p.maxGuests} pessoas',
                ].join(' · '),
                style: TextStyle(color: t.suave),
              ),
              if (p.highlights.isNotEmpty) ...[
                const SizedBox(height: Esp.e2),
                Wrap(
                  spacing: Esp.e1,
                  runSpacing: Esp.e1,
                  children: [for (final h in p.highlights) Selo(h)],
                ),
              ],
              if (p.priceLabel != null) ...[
                const SizedBox(height: Esp.e2),
                Text(p.priceLabel!, style: const TextStyle(fontWeight: FontWeight.w600)),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
