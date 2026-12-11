/// Catálogo rápido e disponibilidade (consulta para todos; bloqueio manual só do gestor).
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../app/providers.dart';
import '../../core/format.dart';
import '../../data/models.dart';

final catalogSearchProvider = FutureProvider.autoDispose.family<CatalogPage, CatalogQuery>((
  ref,
  query,
) {
  return ref.watch(apiProvider).searchProperties(query);
});

final propertyProvider = FutureProvider.autoDispose.family<PropertyDetail, String>((ref, code) {
  return ref.watch(apiProvider).property(code);
});

/// Mês exibido no calendário de um imóvel ("2026-12").
class MonthController extends Notifier<String> {
  @override
  String build() {
    final today = saoPauloDate(ref.watch(clockProvider)());
    return isoDate(today).substring(0, 7);
  }

  void shift(int delta) {
    final p = state.split('-').map(int.parse).toList();
    final d = DateTime.utc(p[0], p[1] + delta);
    state = isoDate(d).substring(0, 7);
  }
}

final monthProvider = NotifierProvider.autoDispose<MonthController, String>(MonthController.new);

final availabilityProvider = FutureProvider.autoDispose.family<Availability, (String, String)>((
  ref,
  key,
) {
  return ref.watch(apiProvider).availability(key.$1, key.$2);
});
