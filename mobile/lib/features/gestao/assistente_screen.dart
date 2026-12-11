/// Assistente e horário (só gestor): pausa de emergência do assistente (RF19, efeito
/// imediato) e horário dos corretores por dia da semana (RF24).
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/errors.dart';
import '../../core/format.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';
import '../auth/auth_controller.dart';

final settingsProvider = FutureProvider.autoDispose<TenantSettings>((ref) {
  return ref.watch(apiProvider).settings();
});

String takeoverLabel(int minutes) => switch (minutes) {
  1440 => '24 horas',
  >= 60 => '${minutes ~/ 60} h',
  _ => '$minutes min',
};

class AssistenteScreen extends ConsumerWidget {
  const AssistenteScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(settingsProvider);
    final api = ref.read(apiProvider);
    final t = context.farol;
    return Scaffold(
      appBar: AppBar(title: const Text('Assistente e horário')),
      body: switch (async) {
        AsyncValue(value: final s?) => Readable(
          child: ListView(
            padding: const EdgeInsets.all(Esp.e4),
            children: [
              Card(
                child: SwitchListTile(
                  key: const Key('pausar-assistente'),
                  title: Text(
                    s.assistantPaused
                        ? '${s.assistantName} está pausado'
                        : '${s.assistantName} está atendendo',
                  ),
                  subtitle: Text(
                    s.assistantPaused
                        ? 'Ninguém recebe resposta automática. A equipe atende tudo.'
                        : 'Desligue numa emergência: o efeito é imediato.',
                  ),
                  value: !s.assistantPaused,
                  onChanged: (on) async {
                    final ok = await confirm(
                      context,
                      title: on ? 'Religar o assistente?' : 'Pausar o assistente?',
                      message: on
                          ? 'O assistente volta a responder as próximas mensagens.'
                          : 'Os clientes deixam de receber resposta automática até você '
                                'religar.',
                      confirmLabel: on ? 'Religar' : 'Pausar',
                      danger: !on,
                    );
                    if (!ok) return;
                    try {
                      await api.setAssistantPaused(!on);
                      ref.invalidate(settingsProvider);
                      await ref.read(authControllerProvider.notifier).refreshMe();
                    } on ApiException catch (e) {
                      if (context.mounted) showApiError(context, e);
                    }
                  },
                ),
              ),
              const SizedBox(height: Esp.e2),
              Text(
                'Depois que alguém da equipe assume ou responde, o assistente fica em silêncio '
                'naquela conversa por ${takeoverLabel(s.humanTakeoverMinutes)} (altere no painel '
                'web).',
                style: TextStyle(color: t.suave, fontSize: 13),
              ),
              const SectionTitle('Horário dos corretores'),
              _HoursEditor(initial: s.hours),
            ],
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

class _HoursEditor extends ConsumerStatefulWidget {
  const _HoursEditor({required this.initial});
  final BrokerHours initial;
  @override
  ConsumerState<_HoursEditor> createState() => _HoursEditorState();
}

class _HoursEditorState extends ConsumerState<_HoursEditor> {
  late final Map<int, (TextEditingController, TextEditingController)> _c;
  late final Map<int, bool> _open;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _c = {
      for (var d = 0; d < 7; d++)
        d: (
          TextEditingController(text: widget.initial[d]?.firstOrNull?.$1 ?? '09:00'),
          TextEditingController(text: widget.initial[d]?.firstOrNull?.$2 ?? '18:00'),
        ),
    };
    _open = {for (var d = 0; d < 7; d++) d: widget.initial[d]?.isNotEmpty ?? false};
  }

  @override
  void dispose() {
    for (final (a, b) in _c.values) {
      a.dispose();
      b.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _saving = true);
    final hours = <int, List<(String, String)>>{
      for (var d = 0; d < 7; d++)
        d: _open[d]! ? [(_c[d]!.$1.text.trim(), _c[d]!.$2.text.trim())] : [],
    };
    try {
      await ref.read(apiProvider).saveHours(hours);
      ref.invalidate(settingsProvider);
      if (mounted) showOk(context, 'Horário salvo.');
    } on ApiException catch (e) {
      if (mounted) showApiError(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final readOnly = ref.watch(meProvider)?.readOnly ?? true;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(Esp.e3),
        child: Column(
          children: [
            for (var d = 0; d < 7; d++)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: Esp.e1),
                child: Row(
                  children: [
                    SizedBox(
                      width: 128,
                      child: Row(
                        children: [
                          Checkbox(
                            key: ValueKey('dia-aberto-$d'),
                            value: _open[d],
                            onChanged: readOnly
                                ? null
                                : (v) => setState(() => _open[d] = v ?? false),
                          ),
                          Flexible(child: Text(weekdayNames[d].split('-').first)),
                        ],
                      ),
                    ),
                    if (_open[d]!) ...[
                      Expanded(child: _time(_c[d]!.$1, 'Início', readOnly, ValueKey('inicio-$d'))),
                      const Padding(
                        padding: EdgeInsets.symmetric(horizontal: Esp.e2),
                        child: Text('às'),
                      ),
                      Expanded(child: _time(_c[d]!.$2, 'Fim', readOnly, ValueKey('fim-$d'))),
                    ] else
                      Expanded(
                        child: Text('Fechado', style: TextStyle(color: context.farol.suave)),
                      ),
                  ],
                ),
              ),
            const SizedBox(height: Esp.e3),
            Align(
              alignment: Alignment.centerRight,
              child: FilledButton(
                key: const Key('salvar-horario'),
                onPressed: readOnly || _saving ? null : _save,
                child: const Text('Salvar horário'),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _time(TextEditingController c, String label, bool readOnly, Key key) => TextField(
    key: key,
    controller: c,
    enabled: !readOnly,
    keyboardType: TextInputType.datetime,
    decoration: InputDecoration(labelText: label, isDense: true, hintText: 'HH:MM'),
  );
}
