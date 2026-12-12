/// Paleta de comandos (Cmd+K no Mac, Ctrl+K no resto): ir para uma aba ou abrir uma passagem
/// digitando. Enter abre o primeiro resultado; Esc fecha. Busca só no que já está carregado.
library;

import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../core/theme/farol.dart';
import '../features/inbox/inbox_controllers.dart';

class PaletteItem {
  const PaletteItem({required this.key, required this.icon, required this.title, this.subtitle});
  final String key;
  final IconData icon;
  final String title;
  final String? subtitle;
}

/// Os atalhos que abrem a paleta.
const paletteShortcuts = [
  SingleActivator(LogicalKeyboardKey.keyK, meta: true),
  SingleActivator(LogicalKeyboardKey.keyK, control: true),
];

/// Devolve a chave do item escolhido: `aba:<índice>` ou `conversa:<id>`.
Future<String?> showCommandPalette(BuildContext context, {required List<String> tabs}) =>
    showDialog<String>(
      context: context,
      builder: (_) => _Palette(tabs: tabs),
    );

class _Palette extends ConsumerStatefulWidget {
  const _Palette({required this.tabs});
  final List<String> tabs;
  @override
  ConsumerState<_Palette> createState() => _PaletteState();
}

class _PaletteState extends ConsumerState<_Palette> {
  String _q = '';

  List<PaletteItem> _items(String query) {
    final handoffs = ref.read(handoffPageProvider).value?.items ?? const [];
    final all = [
      for (final (i, t) in widget.tabs.indexed)
        PaletteItem(key: 'aba:$i', icon: Icons.arrow_forward, title: 'Ir para $t'),
      for (final h in handoffs)
        PaletteItem(
          key: 'conversa:${h.conversationId}',
          icon: Icons.forum_outlined,
          title: h.summary,
          subtitle: '${h.guestName} · ${h.reasonLabel}',
        ),
    ];
    final q = fold(query.trim());
    if (q.isEmpty) return all;
    return [
      for (final it in all)
        if (fold('${it.title} ${it.subtitle ?? ''}').contains(q)) it,
    ];
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(handoffPageProvider);
    final items = _items(_q);
    return Dialog(
      key: const Key('paleta'),
      alignment: Alignment.topCenter,
      insetPadding: const EdgeInsets.fromLTRB(Esp.e4, Esp.e8 * 2, Esp.e4, Esp.e4),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 560, maxHeight: 480),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Padding(
              padding: const EdgeInsets.all(Esp.e3),
              child: TextField(
                key: const Key('busca-paleta'),
                autofocus: true,
                textInputAction: TextInputAction.go,
                decoration: const InputDecoration(
                  prefixIcon: Icon(Icons.search),
                  hintText: 'Ir para uma aba ou abrir uma passagem',
                ),
                onChanged: (v) => setState(() => _q = v),
                // Pelo texto submetido, não pelo da última pintura (digitar rápido + Enter).
                onSubmitted: (v) {
                  final found = _items(v);
                  if (found.isNotEmpty) Navigator.pop(context, found.first.key);
                },
              ),
            ),
            Flexible(
              child: items.isEmpty
                  ? const Padding(padding: EdgeInsets.all(Esp.e6), child: Text('Nada encontrado.'))
                  : ListView(
                      shrinkWrap: true,
                      children: [
                        for (final it in items)
                          ListTile(
                            key: Key('paleta-${it.key}'),
                            leading: Icon(it.icon),
                            title: Text(it.title, maxLines: 1, overflow: TextOverflow.ellipsis),
                            subtitle: it.subtitle == null
                                ? null
                                : Text(it.subtitle!, maxLines: 1, overflow: TextOverflow.ellipsis),
                            onTap: () => Navigator.pop(context, it.key),
                          ),
                      ],
                    ),
            ),
            Padding(
              padding: const EdgeInsets.all(Esp.e2),
              child: Text(
                'Enter abre · Esc fecha',
                style: TextStyle(fontSize: 12, color: context.farol.suave),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
