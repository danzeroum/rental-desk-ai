/// Formatação para a tela: dinheiro (centavos → R$), datas e horas no fuso de São Paulo.
///
/// O Brasil não tem horário de verão desde 2019: `America/Sao_Paulo` = UTC−3 fixo. Toda hora
/// mostrada segue o fuso da imobiliária, não o do aparelho (CLAUDE.md, regra 4).
library;

import 'package:intl/intl.dart';

const _saoPauloOffset = Duration(hours: -3);

/// Instante UTC → "relógio de parede" de São Paulo (DateTime sem fuso, só para exibir).
DateTime toSaoPaulo(DateTime instant) => instant.toUtc().add(_saoPauloOffset);

/// Data civil de São Paulo do instante.
DateTime saoPauloDate(DateTime instant) {
  final local = toSaoPaulo(instant);
  return DateTime.utc(local.year, local.month, local.day);
}

final _brl = NumberFormat.currency(locale: 'pt_BR', symbol: r'R$', decimalDigits: 2);

/// 123456 → "R$ 1.234,56" (dinheiro sempre em centavos inteiros).
String brl(int cents) => _brl.format(cents / 100).replaceAll(' ', ' ');

String _two(int v) => v.toString().padLeft(2, '0');

/// "28/12/2026".
String dateBr(DateTime day) => '${_two(day.day)}/${_two(day.month)}/${day.year}';

/// "28/12".
String dayMonth(DateTime day) => '${_two(day.day)}/${_two(day.month)}';

/// Instante → "14:05" em São Paulo.
String timeSp(DateTime instant) {
  final l = toSaoPaulo(instant);
  return '${_two(l.hour)}:${_two(l.minute)}';
}

/// Instante → "28/12 14:05" em São Paulo.
String dateTimeSp(DateTime instant) {
  final l = toSaoPaulo(instant);
  return '${dayMonth(l)} ${timeSp(instant)}';
}

const _weekdays = ['segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo'];
const weekdayNames = [
  'Segunda-feira', 'Terça-feira', 'Quarta-feira', 'Quinta-feira', 'Sexta-feira', 'Sábado',
  'Domingo', //
];
const _months = [
  'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro',
  'outubro', 'novembro', 'dezembro', //
];

/// "dezembro de 2026".
String monthLabel(int year, int month) => '${_months[month - 1]} de $year';

/// Cabeçalho de dia da conversa: "Hoje", "Ontem" ou "sexta, 11/12".
String dayHeader(DateTime instant, DateTime now) {
  final d = saoPauloDate(instant);
  final today = saoPauloDate(now);
  final diff = today.difference(d).inDays;
  if (diff == 0) return 'Hoje';
  if (diff == 1) return 'Ontem';
  return '${_weekdays[d.weekday - 1]}, ${dayMonth(d)}';
}

/// "Esperando há 4 min" / "há 2 h 5 min" / "há 3 dias" (mesma regra do painel, D071).
String waitingLabel(DateTime created, DateTime now) {
  final minutes = now.difference(created).inMinutes.clamp(0, 1 << 30);
  if (minutes < 60) return 'Esperando há $minutes min';
  final hours = minutes ~/ 60;
  final rest = minutes % 60;
  if (hours < 24) return 'Esperando há $hours h${rest > 0 ? ' $rest min' : ''}';
  final days = hours ~/ 24;
  return 'Esperando há $days ${days == 1 ? 'dia' : 'dias'}';
}

/// Acima de 30 min a passagem fica em destaque (painel, D071).
bool waitingLong(DateTime created, DateTime now) =>
    now.difference(created) > const Duration(minutes: 30);

/// Urgência de uma passagem aberta pelo tempo de espera (SLA): até 10 min normal, até 30 min
/// atenção, depois urgente (mesmo limite do destaque do painel, D071).
enum Urgency {
  normal('Prioridade normal'),
  atencao('Prioridade: atenção'),
  urgente('Prioridade: urgente');

  const Urgency(this.label);
  final String label;
}

Urgency urgencyOf(DateTime created, DateTime now) {
  final waited = now.difference(created);
  if (waited > const Duration(minutes: 30)) return Urgency.urgente;
  if (waited > const Duration(minutes: 10)) return Urgency.atencao;
  return Urgency.normal;
}

/// Tempo restante legível: "3 h 12 min", "45 min".
String remainingLabel(Duration d) {
  if (d.isNegative) return '0 min';
  final h = d.inHours;
  final m = d.inMinutes % 60;
  if (h == 0) return '$m min';
  return m == 0 ? '$h h' : '$h h $m min';
}

/// "1 quarto" / "3 quartos".
String plural(int n, String one, String many) => '$n ${n == 1 ? one : many}';

/// "62%". `null` quando não há base.
String percent(double? ratio) => ratio == null ? '—' : '${(ratio * 100).round()}%';

/// Data ISO "2026-12-28" → DateTime UTC (data civil).
DateTime parseDate(String iso) {
  final p = iso.split('-').map(int.parse).toList();
  return DateTime.utc(p[0], p[1], p[2]);
}

/// DateTime (data civil) → "2026-12-28".
String isoDate(DateTime day) => '${day.year}-${_two(day.month)}-${_two(day.day)}';
