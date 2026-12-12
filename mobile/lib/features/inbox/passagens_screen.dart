/// Passagens: abas Abertas / Sem desfecho / Todas com contadores em tempo real.
/// Celular: a conversa abre em tela cheia. Tela larga (Mac, iPad): lista à esquerda e conversa
/// à direita (master-detail, estilo WhatsApp Desktop).
library;

import 'dart:async';

import 'package:flutter/services.dart';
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
import 'dossier_panel.dart';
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
    // De volta à lista: a mesma notificação pode abrir a conversa outra vez.
    if (selected == null) _pushedFor = null;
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
    final dossier =
        selected != null &&
        MediaQuery.sizeOf(context).width >= dossierBreakpoint &&
        ref.watch(dossierOpenProvider);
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
        if (dossier) ...[
          const VerticalDivider(width: 1),
          SizedBox(
            width: dossierWidth,
            child: DossierPanel(key: ValueKey('dossie-$selected'), conversationId: selected),
          ),
        ],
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
    final local = ref.watch(handoffLocalFilterProvider);
    final page = ref.watch(handoffPageProvider);
    final shown = [...?page.value?.items.where(local.matches)];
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
          const _LocalFilters(),
          if (page.isLoading && page.hasValue) const LinearProgressIndicator(minHeight: 2),
          Expanded(
            child: switch (page) {
              AsyncValue(:final value?) => RefreshIndicator(
                onRefresh: () => ref.refresh(handoffPageProvider.future),
                child: value.items.isNotEmpty && shown.isEmpty
                    ? ListView(
                        children: [
                          const EmptyState(
                            icon: Icons.filter_alt_off_outlined,
                            title: 'Nenhuma passagem com esse filtro',
                            hint: 'Troque a busca ou os filtros acima.',
                          ),
                          Center(
                            child: TextButton(
                              key: const Key('limpar-filtros'),
                              onPressed: ref.read(handoffLocalFilterProvider.notifier).clear,
                              child: const Text('Limpar filtros'),
                            ),
                          ),
                        ],
                      )
                    : value.items.isEmpty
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
                        itemCount: shown.length,
                        separatorBuilder: (_, _) => const SizedBox(height: Esp.e3),
                        itemBuilder: (_, i) {
                          final h = shown[i];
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
              _ => const SkeletonList(),
            },
          ),
        ],
      ),
    );
  }
}

/// Busca local e filtros rápidos por canal e "Só minhas".
class _LocalFilters extends ConsumerStatefulWidget {
  const _LocalFilters();
  @override
  ConsumerState<_LocalFilters> createState() => _LocalFiltersState();
}

class _LocalFiltersState extends ConsumerState<_LocalFilters> {
  late final _search = TextEditingController(text: ref.read(handoffLocalFilterProvider).text);

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final f = ref.watch(handoffLocalFilterProvider);
    final ctrl = ref.read(handoffLocalFilterProvider.notifier);
    ref.listen(handoffLocalFilterProvider, (_, next) {
      if (next.text != _search.text) _search.text = next.text;
    });
    void haptic() => unawaited(HapticFeedback.selectionClick());
    return Padding(
      padding: const EdgeInsets.fromLTRB(Esp.e4, 0, Esp.e4, Esp.e2),
      child: Column(
        children: [
          TextField(
            key: const Key('busca-passagens'),
            controller: _search,
            onChanged: ctrl.search,
            textInputAction: TextInputAction.search,
            decoration: InputDecoration(
              isDense: true,
              prefixIcon: const Icon(Icons.search),
              hintText: 'Buscar por cliente, assunto ou código',
              suffixIcon: f.text.isEmpty
                  ? null
                  : IconButton(
                      tooltip: 'Limpar busca',
                      icon: const Icon(Icons.close),
                      onPressed: () => ctrl.search(''),
                    ),
            ),
          ),
          const SizedBox(height: Esp.e2),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                FilterChip(
                  key: const Key('filtro-minhas'),
                  label: const Text('Só minhas'),
                  selected: f.mineOnly,
                  onSelected: (_) {
                    haptic();
                    ctrl.toggleMine();
                  },
                ),
                for (final c in Channel.values) ...[
                  const SizedBox(width: Esp.e2),
                  FilterChip(
                    key: Key('filtro-canal-${c.name}'),
                    avatar: Icon(channelIcon(c), size: 18),
                    label: Text(c.label),
                    selected: f.channels.contains(c),
                    onSelected: (_) {
                      haptic();
                      ctrl.toggleChannel(c);
                    },
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}
