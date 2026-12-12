/// Casca adaptativa: barra inferior no celular (< 768 px) e trilho lateral navy em telas largas
/// (Mac, iPad), como a barra lateral do painel. Faixas globais: fora de serviço (só leitura),
/// assistente pausado e canal com problema. Avisos em tempo real de novas passagens.
library;

import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../core/config.dart';
import '../core/routing/guards.dart';
import '../core/theme/farol.dart';
import '../core/widgets/common.dart';
import '../data/models.dart';
import '../features/auth/auth_controller.dart';
import '../features/inbox/inbox_controllers.dart';
import '../features/inbox/passagens_screen.dart' show splitBreakpoint;
import 'command_palette.dart';
import 'realtime.dart';

const railBreakpoint = 768.0;

class _Dest {
  const _Dest(this.label, this.icon, this.selectedIcon);
  final String label;
  final IconData icon, selectedIcon;
}

const _dests = [
  _Dest('Passagens', Icons.forum_outlined, Icons.forum),
  _Dest('Agenda', Icons.event_outlined, Icons.event),
  _Dest('Imóveis', Icons.home_work_outlined, Icons.home_work),
  _Dest('Resultados', Icons.insights_outlined, Icons.insights),
  _Dest('Mais', Icons.menu, Icons.menu_open),
];

class AdaptiveShell extends ConsumerStatefulWidget {
  const AdaptiveShell({super.key, required this.shell});
  final StatefulNavigationShell shell;

  @override
  ConsumerState<AdaptiveShell> createState() => _AdaptiveShellState();
}

class _AdaptiveShellState extends ConsumerState<AdaptiveShell> {
  StreamSubscription<AppEvent>? _events;

  @override
  void initState() {
    super.initState();
    _events = ref.read(realtimeProvider).stream.listen(_onEvent);
  }

  @override
  void dispose() {
    _events?.cancel();
    super.dispose();
  }

  void _onEvent(AppEvent e) {
    if (!mounted) return;
    final conv = e.conversationId;
    // A conversa no celular é uma rota empilhada por cima da casca: olhar a rota do topo.
    final config = GoRouter.of(context).routerDelegate.currentConfiguration;
    final here = config.isEmpty ? '' : '${config.uri} ${config.last.matchedLocation}';
    String? text;
    if (e.type == AppEvent.handoffCreated) {
      text = 'Nova passagem para a equipe.';
    } else if (e.type == AppEvent.messageNew &&
        e.data['from'] == 'lead' &&
        conv != null &&
        !here.contains(conv)) {
      text = 'Nova mensagem de cliente.';
    }
    if (text == null) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text(text),
          action: conv == null
              ? null
              : SnackBarAction(
                  label: 'Abrir',
                  onPressed: () => context.go(Paths.passagensCom(conv)),
                ),
        ),
      );
  }

  void _go(int i) => widget.shell.goBranch(i, initialLocation: i == widget.shell.currentIndex);

  bool _paletteOpen = false;

  Future<void> _openPalette() async {
    if (_paletteOpen) return;
    _paletteOpen = true;
    final key = await showCommandPalette(context, tabs: [for (final d in _dests) d.label]);
    _paletteOpen = false;
    if (key == null || !mounted) return;
    if (key.startsWith('aba:')) return _go(int.parse(key.substring(4)));
    final id = key.substring('conversa:'.length);
    if (MediaQuery.sizeOf(context).width >= splitBreakpoint) {
      context.go(Paths.passagensCom(id));
    } else {
      unawaited(context.push(Paths.conversa(id)));
    }
  }

  /// Atalhos de teclado da casca (Mac e teclado físico): Cmd/Ctrl+K abre a paleta.
  Widget _withShortcuts(Widget child) => CallbackShortcuts(
    bindings: {for (final a in paletteShortcuts) a: _openPalette},
    child: Focus(autofocus: true, child: child),
  );

  @override
  Widget build(BuildContext context) {
    final me = ref.watch(meProvider);
    final open = ref.watch(openCountProvider);
    final wide = MediaQuery.sizeOf(context).width >= railBreakpoint;
    final t = context.farol;

    Widget icon(int i, {required bool selected}) {
      final d = _dests[i];
      final ic = Icon(selected ? d.selectedIcon : d.icon);
      if (i == 0 && open > 0) return Badge(label: Text('$open'), child: ic);
      return ic;
    }

    final banners = <Widget>[
      if (me?.readOnly ?? false)
        Aviso(
          key: const Key('faixa-fora-de-servico'),
          tone: Tone.erro,
          icon: Icons.lock_outline,
          text:
              'Imobiliária ${me!.tenant.status.label.toLowerCase()}: o app está em modo '
              'somente leitura. Fale com o suporte do ${AppConfig.appName}.',
        ),
      if (me != null && !me.readOnly && me.tenant.assistantPaused)
        const Aviso(
          key: Key('faixa-pausado'),
          tone: Tone.info,
          icon: Icons.pause_circle_outline,
          text: 'Assistente pausado: a equipe atende todas as conversas.',
          dense: true,
        ),
      if (me?.tenant.channelAlert != null)
        Aviso(key: const Key('faixa-canal'), text: me!.tenant.channelAlert!, dense: true),
    ];

    final body = Column(
      children: [
        const _LinkBar(),
        ...banners,
        Expanded(child: widget.shell),
      ],
    );

    if (!wide) {
      return _withShortcuts(
        Scaffold(
          body: SafeArea(bottom: false, child: body),
          bottomNavigationBar: NavigationBar(
            selectedIndex: widget.shell.currentIndex,
            onDestinationSelected: _go,
            destinations: [
              for (var i = 0; i < _dests.length; i++)
                NavigationDestination(
                  icon: icon(i, selected: false),
                  selectedIcon: icon(i, selected: true),
                  label: _dests[i].label,
                ),
            ],
          ),
        ),
      );
    }
    return _withShortcuts(
      Scaffold(
        body: Row(
          children: [
            NavigationRail(
              selectedIndex: widget.shell.currentIndex,
              onDestinationSelected: _go,
              labelType: NavigationRailLabelType.all,
              leading: Padding(
                padding: const EdgeInsets.symmetric(vertical: Esp.e4),
                child: Column(
                  children: [
                    Container(
                      width: 8,
                      height: 28,
                      decoration: BoxDecoration(
                        color: t.marca,
                        borderRadius: BorderRadius.circular(Esp.rSm),
                      ),
                    ),
                    const SizedBox(height: Esp.e2),
                    SizedBox(
                      width: 80,
                      child: Text(
                        me?.tenant.name ?? '',
                        textAlign: TextAlign.center,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(color: t.lateralSuave, fontSize: 11),
                      ),
                    ),
                  ],
                ),
              ),
              destinations: [
                for (var i = 0; i < _dests.length; i++)
                  NavigationRailDestination(
                    icon: icon(i, selected: false),
                    selectedIcon: icon(i, selected: true),
                    label: Text(_dests[i].label),
                  ),
              ],
            ),
            Expanded(child: SafeArea(left: false, child: body)),
          ],
        ),
      ),
    );
  }
}

/// Faixa fina quando o tempo real caiu: o app segue funcionando (puxar para atualizar), mas as
/// novidades não chegam sozinhas até reconectar. "Tentar agora" reconecta na hora.
class _LinkBar extends ConsumerWidget {
  const _LinkBar();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final hub = ref.watch(realtimeProvider);
    return ValueListenableBuilder<LinkStatus>(
      valueListenable: hub.status,
      builder: (context, status, _) => AnimatedSize(
        duration: const Duration(milliseconds: 200),
        child: status == LinkStatus.online
            ? const SizedBox(width: double.infinity)
            : Aviso(
                key: const Key('faixa-conexao'),
                dense: true,
                icon: Icons.cloud_off_outlined,
                text: 'Sem conexão em tempo real. Tentando de novo…',
                action: 'Tentar agora',
                onAction: hub.retryNow,
              ),
      ),
    );
  }
}
