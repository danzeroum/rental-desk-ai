/// Equipe e plantão (só gestor): disponibilidade de cada pessoa, convite por e-mail,
/// encerrar sessões (efeito imediato) e remover da equipe.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/errors.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/models.dart';

final teamProvider = FutureProvider.autoDispose<List<TeamMember>>((ref) {
  return ref.watch(apiProvider).team();
});

enum _MemberAction { revoke, remove }

class EquipeScreen extends ConsumerWidget {
  const EquipeScreen({super.key});

  Future<void> _run(
    BuildContext context,
    WidgetRef ref,
    Future<void> Function() action,
    String ok,
  ) async {
    try {
      await action();
      ref.invalidate(teamProvider);
      if (context.mounted) showOk(context, ok);
    } on ApiException catch (e) {
      if (context.mounted) showApiError(context, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(teamProvider);
    final api = ref.read(apiProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Equipe e plantão')),
      floatingActionButton: FloatingActionButton.extended(
        key: const Key('convidar'),
        onPressed: () async {
          final r = await showDialog<(String, String, Role)>(
            context: context,
            builder: (_) => const _InviteDialog(),
          );
          if (r != null && context.mounted) {
            await _run(
              context,
              ref,
              () => api.invite(name: r.$1, email: r.$2, role: r.$3),
              'Convite enviado para ${r.$2}.',
            );
          }
        },
        icon: const Icon(Icons.person_add_alt),
        label: const Text('Convidar'),
      ),
      body: switch (async) {
        AsyncValue(value: final team?) => Readable(
          child: ListView(
            padding: const EdgeInsets.only(bottom: 96),
            children: [
              Padding(
                padding: const EdgeInsets.all(Esp.e4),
                child: Text(
                  'Quem está em pausa não entra no rodízio de avisos de passagem. Convidados '
                  'criam senha e autenticador pelo link do e-mail.',
                  style: TextStyle(color: context.farol.suave),
                ),
              ),
              for (final m in team)
                ListTile(
                  key: ValueKey('membro-${m.id}'),
                  leading: CircleAvatar(child: Text(m.name.characters.first)),
                  title: Text(m.isMe ? '${m.name} (você)' : m.name),
                  subtitle: Text(
                    m.pendingInvite
                        ? '${m.role.label} · convite pendente'
                        : '${m.role.label} · ${m.duty.label}',
                  ),
                  trailing: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (!m.pendingInvite)
                        Switch(
                          key: ValueKey('plantao-${m.id}'),
                          value: m.duty == DutyStatus.online,
                          onChanged: (on) => _run(
                            context,
                            ref,
                            () =>
                                api.setMemberDuty(m.id, on ? DutyStatus.online : DutyStatus.pausa),
                            on ? '${m.name} está disponível.' : '${m.name} está em pausa.',
                          ),
                        ),
                      if (!m.isMe)
                        PopupMenuButton<_MemberAction>(
                          key: ValueKey('acoes-${m.id}'),
                          onSelected: (a) async {
                            if (a == _MemberAction.revoke) {
                              final ok = await confirm(
                                context,
                                title: 'Encerrar sessões de ${m.name}?',
                                message:
                                    'O app e o painel dessa pessoa saem na hora. Ela pode '
                                    'entrar de novo com senha e autenticador.',
                                confirmLabel: 'Encerrar sessões',
                              );
                              if (ok && context.mounted) {
                                await _run(
                                  context,
                                  ref,
                                  () => api.revokeSessions(m.id),
                                  'Sessões de ${m.name} encerradas.',
                                );
                              }
                            } else {
                              final ok = await confirm(
                                context,
                                title: 'Remover ${m.name} da equipe?',
                                message:
                                    'O acesso termina na hora em todos os aparelhos e os '
                                    'avisos de passagem param.',
                                confirmLabel: 'Remover',
                                danger: true,
                              );
                              if (ok && context.mounted) {
                                await _run(
                                  context,
                                  ref,
                                  () => api.removeMember(m.id),
                                  '${m.name} saiu da equipe.',
                                );
                              }
                            }
                          },
                          itemBuilder: (_) => const [
                            PopupMenuItem(
                              value: _MemberAction.revoke,
                              child: Text('Encerrar sessões'),
                            ),
                            PopupMenuItem(
                              value: _MemberAction.remove,
                              child: Text('Remover da equipe'),
                            ),
                          ],
                        ),
                    ],
                  ),
                ),
            ],
          ),
        ),
        AsyncValue(:final error?) => ErrorView(
          error: error,
          onRetry: () => ref.invalidate(teamProvider),
        ),
        _ => const Center(child: CircularProgressIndicator()),
      },
    );
  }
}

class _InviteDialog extends StatefulWidget {
  const _InviteDialog();
  @override
  State<_InviteDialog> createState() => _InviteDialogState();
}

class _InviteDialogState extends State<_InviteDialog> {
  final _name = TextEditingController();
  final _email = TextEditingController();
  Role _role = Role.corretor;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _email.dispose();
    super.dispose();
  }

  void _submit() {
    final email = _email.text.trim().toLowerCase();
    if (_name.text.trim().isEmpty || !RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(email)) {
      setState(() => _error = 'Informe nome e um e-mail válido.');
      return;
    }
    Navigator.pop(context, (_name.text.trim(), email, _role));
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Convidar para a equipe'),
      content: SizedBox(
        width: 380,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              key: const Key('convite-nome'),
              controller: _name,
              textCapitalization: TextCapitalization.words,
              decoration: const InputDecoration(labelText: 'Nome'),
            ),
            const SizedBox(height: Esp.e3),
            TextField(
              key: const Key('convite-email'),
              controller: _email,
              keyboardType: TextInputType.emailAddress,
              decoration: const InputDecoration(labelText: 'E-mail'),
            ),
            const SizedBox(height: Esp.e3),
            SegmentedButton<Role>(
              showSelectedIcon: false,
              segments: [
                for (final r in Role.values) ButtonSegment(value: r, label: Text(r.label)),
              ],
              selected: {_role},
              onSelectionChanged: (s) => setState(() => _role = s.first),
            ),
            if (_error != null) ...[
              const SizedBox(height: Esp.e2),
              Text(_error!, style: TextStyle(color: context.farol.erro)),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancelar')),
        FilledButton(
          key: const Key('enviar-convite'),
          onPressed: _submit,
          child: const Text('Convidar'),
        ),
      ],
    );
  }
}
