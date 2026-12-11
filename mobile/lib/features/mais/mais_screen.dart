/// "Mais": perfil, minha disponibilidade, gestão (só gestor), segurança e sair.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../app/providers.dart';
import '../../core/config.dart';
import '../../core/errors.dart';
import '../../core/routing/guards.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/demo/demo_seed.dart';
import '../../data/models.dart';
import '../auth/auth_controller.dart';

class MaisScreen extends ConsumerWidget {
  const MaisScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final me = ref.watch(meProvider);
    if (me == null) return const SizedBox.shrink();
    final t = context.farol;
    final demo = ref.watch(configProvider).demoMode;
    return Scaffold(
      appBar: AppBar(title: const Text('Mais')),
      body: Readable(
        child: ListView(
          children: [
            ListTile(
              leading: CircleAvatar(child: Text(me.user.name.characters.first)),
              title: Text(me.user.name),
              subtitle: Text('${me.role.label} · ${me.tenant.name}'),
            ),
            SwitchListTile(
              key: const Key('minha-disponibilidade'),
              secondary: Icon(
                me.duty == DutyStatus.online
                    ? Icons.notifications_active_outlined
                    : Icons.notifications_paused_outlined,
              ),
              title: Text('Minha disponibilidade: ${me.duty.label}'),
              subtitle: const Text('Em pausa, você não recebe avisos de novas passagens.'),
              value: me.duty == DutyStatus.online,
              onChanged: me.readOnly
                  ? null
                  : (on) async {
                      try {
                        final updated = await ref
                            .read(apiProvider)
                            .setMyDuty(on ? DutyStatus.online : DutyStatus.pausa);
                        ref.read(authControllerProvider.notifier).updateMe(updated);
                      } on ApiException catch (e) {
                        if (context.mounted) showApiError(context, e);
                      }
                    },
            ),
            if (me.isGestor) ...[
              const SectionTitle('Gestão'),
              ListTile(
                key: const Key('ir-equipe'),
                leading: const Icon(Icons.groups_outlined),
                title: const Text('Equipe e plantão'),
                onTap: () => context.push(Paths.equipe),
              ),
              ListTile(
                key: const Key('ir-assistente'),
                leading: const Icon(Icons.smart_toy_outlined),
                title: const Text('Assistente e horário'),
                subtitle: Text(me.tenant.assistantPaused ? 'Assistente pausado' : 'Atendendo'),
                onTap: () => context.push(Paths.assistente),
              ),
              ListTile(
                key: const Key('ir-canais'),
                leading: const Icon(Icons.hub_outlined),
                title: const Text('Canais'),
                onTap: () => context.push(Paths.canais),
              ),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: Esp.e4),
                child: Text(
                  'Planilha, Privacidade e Implantação ficam no painel web.',
                  style: TextStyle(color: t.suave, fontSize: 13),
                ),
              ),
            ],
            const SectionTitle('Conta'),
            ListTile(
              key: const Key('ir-seguranca'),
              leading: const Icon(Icons.lock_outline),
              title: const Text('Segurança do app'),
              subtitle: const Text('PIN ao reabrir'),
              onTap: () => context.push(Paths.seguranca),
            ),
            ListTile(
              leading: const Icon(Icons.privacy_tip_outlined),
              title: const Text('Política de privacidade'),
              onTap: () => launchUrl(
                Uri.parse(AppConfig.privacyPolicyUrl),
                mode: LaunchMode.externalApplication,
              ),
            ),
            if (demo && me.isGestor) ...[
              const SectionTitle('Demonstração'),
              ListTile(
                key: const Key('simular-passagem'),
                leading: const Icon(Icons.science_outlined),
                title: const Text('Simular nova passagem'),
                subtitle: const Text('Como se um cliente tivesse pedido um corretor agora.'),
                onTap: () {
                  ref.read(demoServerProvider).simulateNewHandoff(me.tenant.id);
                  showOk(context, 'Nova passagem criada (dados fictícios).');
                },
              ),
              ListTile(
                leading: const Icon(Icons.science_outlined),
                title: const Text('Simular suspensão da imobiliária'),
                subtitle: const Text('Mostra o modo somente leitura (fora de serviço).'),
                onTap: () {
                  final server = ref.read(demoServerProvider);
                  final status = server.tenants[me.tenant.id]!.status == TenantStatus.active
                      ? TenantStatus.suspended
                      : TenantStatus.active;
                  server.setTenantStatus(me.tenant.id, status);
                },
              ),
            ],
            const Divider(),
            ListTile(
              key: const Key('sair'),
              leading: Icon(Icons.logout, color: t.erro),
              title: Text('Sair', style: TextStyle(color: t.erro)),
              onTap: () async {
                final ok = await confirm(
                  context,
                  title: 'Sair do app?',
                  message: 'Você deixa de receber avisos de passagem neste aparelho.',
                  confirmLabel: 'Sair',
                );
                if (ok) await ref.read(authControllerProvider.notifier).logout();
              },
            ),
            Padding(
              padding: const EdgeInsets.all(Esp.e4),
              child: Text(
                '${AppConfig.appName} · versão 0.1.0${demo ? ' · demonstração com dados fictícios '
                          '(${DemoAccounts.gestor.split('@').last})' : ''}',
                style: TextStyle(color: t.suave, fontSize: 12),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
