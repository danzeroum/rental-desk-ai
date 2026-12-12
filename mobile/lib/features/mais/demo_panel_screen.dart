/// Painel da demonstração comercial: trocar de pessoa (gestor, corretor…) e disparar cenários
/// ao vivo (nova passagem, mensagem e foto do cliente, queda do tempo real, suspensão).
///
/// Só existe no modo demonstração (sem `API_BASE_URL`): a rota nem é registrada em produção e
/// a guarda de rotas manda para "Mais" se alguém tentar o caminho (testado).
library;

import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/demo/demo_seed.dart';
import '../../data/demo/demo_server.dart';
import '../../data/models.dart';
import '../auth/auth_controller.dart';

/// Foto fictícia (desenho de uma casa, sem metadados) para o cenário "foto do cliente".
final demoGuestPhoto = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAGAAAABACAIAAABqVuVZAAACFklEQVR42u3QyU6UURDF8fNgPoRrn6ScZ3GeJ3QHiIiIiD1PNE1DjDHGEEKMcV1rN25cufg2nUCK/u6pu/hIJb/1rXP/kJoGA07XNBhwpq7BgLN1DQaca2gw4HxDgwEXmhoMuNjU4+Hf71MH8c/iUkuPgUPrFMiXcbmlVWfUKTCP40pbK+3IOoXk93G1rdU1ZZ1C2glc62h1lQqUdgLXO1pdpQKlncCNrlZXqUBpJzDT1eoqFSjtBG72tLpKBUo7gVs9zWFw8sQ0yCulAqWdwO2++poyzSTm3JR1kt/Hnb56SUgzKfnukXWYT+HuQElkl4MSNhh1yN/h3kCTuaeZVHbMoXWY3xVwf0PTZK1TSN7mCA82lPH3TxbkKkd4OFRGpkDkKkd4NFRGpkDkKkd4vKmMTIHIVY7wZFMZmQKRqxzh6UgZmQKRqxzh2UgZmQKRqxzh+ZYyMgUiVznCiy1lZApErnKEl2NlZApErnKE2bEyMgUiVznCq21lZApErnKE19vKyBSIXOUIv/rCyBSIXOUIP3vCyBSIXOUI+11hZApErnKEvY4wMgUiVznCbluCAT9aEgz43pRgwLeGBAO+1iUY8KUmwYCdzxIMGK9LMGD0SYIBwzUJBgw+SjCgtyrBgM4HCQa0ViQY0HgvwYDasgQD1t9JMGBtSYIBq28lGLCyKMGA5TcSDFhakGDA4rwEAxbmJBj+A7xT+FpaeJN3AAAAAElFTkSuQmCC',
);

class DemoPersona {
  const DemoPersona(this.email, this.name, this.role);
  final String email, name, role;
}

const demoPersonas = [
  DemoPersona(DemoAccounts.gestor, 'Rita', 'Gestora'),
  DemoPersona(DemoAccounts.corretor, 'Carlos', 'Corretor'),
  DemoPersona(DemoAccounts.corretora2, 'Juliana', 'Corretora'),
  DemoPersona(DemoAccounts.duasImobiliarias, 'Ana', 'Em duas imobiliárias'),
  DemoPersona(DemoAccounts.suspensa, 'Bruno', 'Imobiliária suspensa'),
];

/// Entra como outra pessoa da demonstração (sai da atual e passa pelo login de verdade).
/// Recebe o contêiner, não a tela: ao sair, a tela do painel deixa de existir.
Future<void> switchPersona(ProviderContainer container, String email) async {
  final auth = container.read(authControllerProvider.notifier);
  await auth.logout();
  await auth.login(email, demoPassword);
  await auth.verifyTotp(demoTotpCode);
  final state = container.read(authControllerProvider);
  if (state is ChoosingTenant) await auth.chooseTenant(state.tenants.first.id);
}

class DemoPanelScreen extends ConsumerWidget {
  const DemoPanelScreen({super.key});

  /// Conversa para os cenários: a que a pessoa atende, ou a primeira aberta.
  static String? _conversationFor(DemoServer server, Me me) {
    final mine = server.handoffs.values.where(
      (h) => h.tenantId == me.tenant.id && h.assumedBy == me.user.id,
    );
    final open = server.handoffs.values.where(
      (h) => h.tenantId == me.tenant.id && h.status == HandoffStatus.open,
    );
    return (mine.firstOrNull ?? open.firstOrNull)?.conversationId;
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final me = ref.watch(meProvider);
    if (me == null || !ref.watch(configProvider).demoMode) return const SizedBox.shrink();
    final server = ref.read(demoServerProvider);
    final t = context.farol;

    void scenario(String ok, void Function() run) {
      run();
      showOk(context, ok);
    }

    void withConversation(String ok, void Function(String conversationId) run) {
      final conv = _conversationFor(server, me);
      if (conv == null) {
        showOk(context, 'Crie uma passagem antes (Nova passagem).');
        return;
      }
      scenario(ok, () => run(conv));
    }

    final suspended = server.tenants[me.tenant.id]?.status != TenantStatus.active;
    return Scaffold(
      appBar: AppBar(title: const Text('Painel da demonstração')),
      body: Readable(
        child: ListView(
          key: const Key('painel-demo'),
          children: [
            Padding(
              padding: const EdgeInsets.all(Esp.e4),
              child: Text(
                'Dados fictícios, só neste aparelho. Nada sai para clientes reais.',
                style: TextStyle(color: t.suave),
              ),
            ),
            const SectionTitle('Entrar como'),
            for (final p in demoPersonas)
              ListTile(
                key: Key('persona-${p.name.toLowerCase()}'),
                leading: CircleAvatar(child: Text(p.name.characters.first)),
                title: Text(p.name),
                subtitle: Text(p.role),
                trailing: me.user.email == p.email ? const Selo('Agora', tone: Tone.ok) : null,
                onTap: me.user.email == p.email
                    ? null
                    : () =>
                          switchPersona(ProviderScope.containerOf(context, listen: false), p.email),
              ),
            const SectionTitle('Cenários ao vivo'),
            ListTile(
              key: const Key('simular-passagem'),
              leading: const Icon(Icons.forum_outlined),
              title: const Text('Nova passagem'),
              subtitle: const Text('Como se um cliente tivesse pedido um corretor agora.'),
              onTap: () => scenario(
                'Nova passagem criada (dados fictícios).',
                () => server.simulateNewHandoff(me.tenant.id),
              ),
            ),
            ListTile(
              key: const Key('simular-mensagem'),
              leading: const Icon(Icons.chat_bubble_outline),
              title: const Text('Mensagem do cliente'),
              subtitle: const Text('Chega na conversa que você atende (ou na primeira aberta).'),
              onTap: () => withConversation(
                'Mensagem do cliente enviada.',
                (c) => server.simulateGuestMessage(c, 'Oi! Ainda está disponível?'),
              ),
            ),
            ListTile(
              key: const Key('simular-foto'),
              leading: const Icon(Icons.image_outlined),
              title: const Text('Foto do cliente'),
              subtitle: const Text('Imagem já sem localização, como o servidor entrega.'),
              onTap: () => withConversation(
                'Foto do cliente enviada.',
                (c) => server.simulateGuestImage(c, demoGuestPhoto, caption: 'Olha a fachada'),
              ),
            ),
            ListTile(
              key: const Key('simular-queda'),
              leading: const Icon(Icons.cloud_off_outlined),
              title: const Text('Queda da conexão em tempo real'),
              subtitle: const Text('Mostra a faixa "Tentar agora".'),
              onTap: () => scenario(
                'Conexão em tempo real caiu (simulado).',
                () => server.simulateLinkDrop(me.tenant.id),
              ),
            ),
            ListTile(
              key: const Key('simular-suspensao'),
              leading: const Icon(Icons.lock_outline),
              title: Text(suspended ? 'Reativar a imobiliária' : 'Suspender a imobiliária'),
              subtitle: const Text('Mostra o modo somente leitura (fora de serviço).'),
              onTap: () => server.setTenantStatus(
                me.tenant.id,
                suspended ? TenantStatus.active : TenantStatus.suspended,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
