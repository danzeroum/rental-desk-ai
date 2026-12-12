/// Folhas de ação da conversa: desfecho, template (janela fechada), reatribuir e ficha.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';
import '../catalogo/catalog_controllers.dart';
import 'inbox_controllers.dart';

/// Devolve (desfecho, observação) ou `null` se cancelou.
Future<(Outcome, String?)?> showOutcomeSheet(BuildContext context, {Outcome? current}) {
  return showModalBottomSheet<(Outcome, String?)>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (_) => _OutcomeSheet(current: current),
  );
}

class _OutcomeSheet extends StatefulWidget {
  const _OutcomeSheet({this.current});
  final Outcome? current;
  @override
  State<_OutcomeSheet> createState() => _OutcomeSheetState();
}

class _OutcomeSheetState extends State<_OutcomeSheet> {
  late Outcome? _value = widget.current;
  final _notes = TextEditingController();

  @override
  void dispose() {
    _notes.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(
        Esp.e4,
        0,
        Esp.e4,
        MediaQuery.viewInsetsOf(context).bottom + Esp.e4,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Como terminou?', style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: Esp.e3),
          SegmentedButton<Outcome>(
            emptySelectionAllowed: true,
            showSelectedIcon: false,
            segments: [
              for (final o in Outcome.values) ButtonSegment(value: o, label: Text(o.label)),
            ],
            selected: {?_value},
            onSelectionChanged: (s) => setState(() => _value = s.firstOrNull),
          ),
          const SizedBox(height: Esp.e2),
          Text(
            'Fechou e Perdeu encerram a passagem. Pendente mantém com você.',
            style: TextStyle(color: context.farol.suave, fontSize: 13),
          ),
          const SizedBox(height: Esp.e3),
          TextField(
            controller: _notes,
            maxLength: 500,
            maxLines: 3,
            decoration: const InputDecoration(
              labelText: 'Observação (opcional)',
              helperText: 'Não escreva CPF, cartão ou dados do cliente.',
            ),
          ),
          const SizedBox(height: Esp.e3),
          SizedBox(
            width: double.infinity,
            child: FilledButton(
              key: const Key('salvar-desfecho'),
              onPressed: _value == null
                  ? null
                  : () => Navigator.pop(context, (_value!, _notes.text)),
              child: const Text('Salvar desfecho'),
            ),
          ),
        ],
      ),
    );
  }
}

/// Template aprovado pela Meta para quando a janela de 24 h fechou. Devolve o nome.
Future<String?> showTemplateSheet(BuildContext context, String conversationId) {
  return showModalBottomSheet<String>(
    context: context,
    showDragHandle: true,
    builder: (_) => Consumer(
      builder: (context, ref, _) {
        final async = ref.watch(templatesProvider(conversationId));
        return switch (async) {
          AsyncValue(value: final list?) => ListView(
            shrinkWrap: true,
            children: [
              const ListTile(
                title: Text('Mensagens aprovadas', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text('Fora da janela de 24 h, o WhatsApp só aceita estes textos.'),
              ),
              if (list.isEmpty)
                const ListTile(title: Text('Nenhum template aprovado para este canal.')),
              for (final t in list)
                ListTile(
                  key: ValueKey('tpl-${t.name}'),
                  leading: const Icon(Icons.mark_chat_read_outlined),
                  title: Text(t.label),
                  subtitle: Text(t.preview),
                  onTap: () => Navigator.pop(context, t.name),
                ),
              const SizedBox(height: Esp.e4),
            ],
          ),
          AsyncValue(:final error?) => ErrorView(
            error: error,
            onRetry: () => ref.invalidate(templatesProvider(conversationId)),
          ),
          _ => const Padding(
            padding: EdgeInsets.all(Esp.e8),
            child: Center(child: CircularProgressIndicator()),
          ),
        };
      },
    ),
  );
}

/// Gestor: escolhe para quem passar a conversa. Devolve o `user_id`.
Future<String?> showReassignSheet(BuildContext context, {String? exceptUserId}) {
  return showModalBottomSheet<String>(
    context: context,
    showDragHandle: true,
    builder: (_) => Consumer(
      builder: (context, ref, _) {
        return FutureBuilder<List<TeamMember>>(
          future: ref.read(apiProvider).team(),
          builder: (context, snap) {
            if (snap.hasError) {
              return Padding(
                padding: const EdgeInsets.all(Esp.e6),
                child: Text(
                  'Não foi possível carregar a equipe.',
                  style: TextStyle(color: context.farol.erro),
                ),
              );
            }
            if (!snap.hasData) {
              return const Padding(
                padding: EdgeInsets.all(Esp.e8),
                child: Center(child: CircularProgressIndicator()),
              );
            }
            final people = snap.data!.where((m) => m.active && m.id != exceptUserId).toList();
            return ListView(
              shrinkWrap: true,
              children: [
                const ListTile(
                  title: Text('Passar para', style: TextStyle(fontWeight: FontWeight.w700)),
                ),
                for (final m in people)
                  ListTile(
                    key: ValueKey('reatribuir-${m.id}'),
                    leading: const Icon(Icons.person_outline),
                    title: Text(m.name),
                    subtitle: Text('${m.role.label} · ${m.duty.label}'),
                    onTap: () => Navigator.pop(context, m.id),
                  ),
                const SizedBox(height: Esp.e4),
              ],
            );
          },
        );
      },
    ),
  );
}

/// Busca rápida de imóvel para enviar a ficha. Devolve o código. [interest]: imóveis que o
/// cliente já viu com o assistente (a opção da passagem), mostrados no topo.
Future<String?> showPropertyPicker(
  BuildContext context, {
  List<HandoffOption> interest = const [],
}) {
  return showModalBottomSheet<String>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (_) =>
        FractionallySizedBox(heightFactor: .85, child: _PropertyPicker(interest: interest)),
  );
}

class _PropertyPicker extends ConsumerStatefulWidget {
  const _PropertyPicker({required this.interest});
  final List<HandoffOption> interest;
  @override
  ConsumerState<_PropertyPicker> createState() => _PropertyPickerState();
}

class _PropertyPickerState extends ConsumerState<_PropertyPicker> {
  String _q = '';

  @override
  Widget build(BuildContext context) {
    final async = ref.watch(catalogSearchProvider(CatalogQuery(text: _q)));
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: Esp.e4),
          child: TextField(
            key: const Key('busca-ficha'),
            autofocus: true,
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.search),
              hintText: 'Código, bairro ou nome do imóvel',
            ),
            onChanged: (v) => setState(() => _q = v),
          ),
        ),
        const SizedBox(height: Esp.e2),
        Text(
          'A ficha sai com os dados da planilha aprovada e o aviso de confirmação do corretor.',
          style: TextStyle(color: context.farol.suave, fontSize: 12),
        ),
        Expanded(
          child: switch (async) {
            AsyncValue(value: final page?) => ListView(
              children: [
                if (_q.isEmpty && widget.interest.isNotEmpty) ...[
                  const SectionTitle('Do interesse do cliente'),
                  for (final o in widget.interest)
                    ListTile(
                      key: ValueKey('interesse-${o.code}'),
                      leading: const Icon(Icons.star_outline),
                      title: Text([o.code, ?o.title].join(' · ')),
                      subtitle: const Text('Conversado com o assistente'),
                      trailing: const Icon(Icons.send),
                      onTap: () => Navigator.pop(context, o.code),
                    ),
                  const SectionTitle('Catálogo'),
                ],
                for (final p in page.items)
                  ListTile(
                    key: ValueKey('ficha-${p.code}'),
                    title: Text('${p.code} · ${p.title}'),
                    subtitle: Text([?p.neighborhood, ?p.priceLabel].join(' · ')),
                    trailing: const Icon(Icons.send),
                    onTap: () => Navigator.pop(context, p.code),
                  ),
              ],
            ),
            AsyncValue(:final error?) => ErrorView(error: error, onRetry: () => setState(() {})),
            _ => const Center(child: CircularProgressIndicator()),
          },
        ),
      ],
    );
  }
}
