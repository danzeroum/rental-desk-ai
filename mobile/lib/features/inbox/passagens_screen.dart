/// Passagens: abas Abertas / Sem desfecho / Todas com contadores em tempo real.
/// Celular: a conversa abre em tela cheia. Tela larga (Mac, iPad): lista à esquerda e conversa
/// à direita (master-detail, estilo WhatsApp Desktop).
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/errors.dart';
import '../../core/routing/guards.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';
import '../auth/auth_controller.dart';
import 'conversation_pane.dart';
import 'handoff_card.dart';
import 'inbox_controllers.dart';

const splitBreakpoint = 960.0;

class PassagensScreen extends ConsumerStatefulWidget {
  const PassagensScreen({super.key, this.selectedConversationId});
  final String? selectedConversationId;

  @override
  ConsumerState<PassagensScreen> createState() => _PassagensScreenState();
}

class _PassagensScreenState extends ConsumerState<PassagensScreen> {
  String? _pushedFor;

  bool get _split => MediaQuery.sizeOf(context).width >= splitBreakpoint;

  void _open(String conversationId) {
    if (_split) {
      context.go(Paths.passagensCom(conversationId));
    } else {
      context.push(Paths.conversa(conversationId));
    }
  }

  Future<void> _assume(Handoff h) async {
    try {
      await ref.read(apiProvider).assume(h.id);
      ref.invalidate(handoffPageProvider);
      if (mounted) _open(h.conversationId);
    } on ApiException catch (e) {
      ref.invalidate(handoffPageProvider);
      if (mounted) showApiError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final selected = widget.selectedConversationId;
    // Deep link (push) no celular: abre a conversa por cima da lista uma vez.
    if (!_split && selected != null && _pushedFor != selected) {
      _pushedFor = selected;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        context.go(Paths.passagens);
        context.push(Paths.conversa(selected));
      });
    }
    final list = _HandoffList(
      selectedConversationId: _split ? selected : null,
      onOpen: _open,
      onAssume: _assume,
    );
    if (!_split) return list;
    return Row(
      children: [
        SizedBox(width: 400, child: list),
        const VerticalDivider(width: 1),
        Expanded(
          child: selected == null
              ? const EmptyState(
                  icon: Icons.forum_outlined,
                  title: 'Escolha uma passagem',
                  hint: 'A conversa com o cliente aparece aqui.',
                )
              : ConversationPane(key: ValueKey(selected), conversationId: selected, embedded: true),
        ),
      ],
    );
  }
}

class _HandoffList extends ConsumerWidget {
  const _HandoffList({
    required this.selectedConversationId,
    required this.onOpen,
    required this.onAssume,
  });

  final String? selectedConversationId;
  final void Function(String conversationId) onOpen;
  final void Function(Handoff h) onAssume;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final filter = ref.watch(handoffFilterProvider);
    final page = ref.watch(handoffPageProvider);
    final readOnly = ref.watch(meProvider)?.readOnly ?? true;
    final counts = page.value?.counts;
    return Scaffold(
      appBar: AppBar(title: const Text('Passagens')),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(Esp.e4, Esp.e2, Esp.e4, Esp.e2),
            child: SizedBox(
              width: double.infinity,
              child: SegmentedButton<HandoffFilter>(
                showSelectedIcon: false,
                segments: [
                  for (final f in HandoffFilter.values)
                    ButtonSegment(
                      value: f,
                      label: Text(
                        counts == null ? f.label : '${f.label} ${counts.of(f)}',
                        // Duas linhas no celular estreito em vez de cortar "Sem desfecho".
                        maxLines: 2,
                        textAlign: TextAlign.center,
                      ),
                    ),
                ],
                selected: {filter},
                onSelectionChanged: (s) => ref.read(handoffFilterProvider.notifier).select(s.first),
              ),
            ),
          ),
          if (page.isLoading && page.hasValue) const LinearProgressIndicator(minHeight: 2),
          Expanded(
            child: switch (page) {
              AsyncValue(:final value?) => RefreshIndicator(
                onRefresh: () => ref.refresh(handoffPageProvider.future),
                child: value.items.isEmpty
                    ? ListView(
                        children: [
                          EmptyState(
                            title: filter == HandoffFilter.abertas
                                ? 'Nenhuma passagem esperando'
                                : 'Nenhuma passagem aqui',
                            hint:
                                'Quando o assistente chamar alguém da equipe, ela aparece aqui '
                                'na hora.',
                          ),
                        ],
                      )
                    : ListView.separated(
                        padding: const EdgeInsets.all(Esp.e4),
                        itemCount: value.items.length,
                        separatorBuilder: (_, _) => const SizedBox(height: Esp.e3),
                        itemBuilder: (_, i) {
                          final h = value.items[i];
                          return HandoffCard(
                            handoff: h,
                            selected: h.conversationId == selectedConversationId,
                            onOpen: () => onOpen(h.conversationId),
                            onAssume: readOnly ? null : () => onAssume(h),
                          );
                        },
                      ),
              ),
              AsyncValue(:final error?) => ErrorView(
                error: error,
                onRetry: () => ref.invalidate(handoffPageProvider),
              ),
              _ => const Center(child: CircularProgressIndicator()),
            },
          ),
        ],
      ),
    );
  }
}
