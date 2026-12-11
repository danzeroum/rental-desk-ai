/// Entrada em três passos, como o painel (SPEC seção 5: e-mail + senha + TOTP para todos):
/// 1) e-mail e senha; 2) código do autenticador; 3) imobiliária, se a pessoa tem mais de uma.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/providers.dart';
import '../../core/config.dart';
import '../../core/errors.dart';
import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import '../../data/demo/demo_seed.dart';
import '../../data/demo/demo_server.dart' show demoPassword, demoTotpCode;
import 'app_lock.dart';
import 'auth_controller.dart';

class _AuthFrame extends StatelessWidget {
  const _AuthFrame({required this.title, required this.children, this.subtitle});
  final String title;
  final String? subtitle;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final t = context.farol;
    return Scaffold(
      backgroundColor: t.lateralFundo,
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(Esp.e6),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 12,
                        height: 32,
                        decoration: BoxDecoration(
                          color: t.marca,
                          borderRadius: BorderRadius.circular(Esp.rSm),
                        ),
                      ),
                      const SizedBox(width: Esp.e3),
                      Flexible(
                        child: Text(
                          AppConfig.appName,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            color: t.lateralTexto,
                            fontSize: 22,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: Esp.e6),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(Esp.e6),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(title, style: Theme.of(context).textTheme.headlineSmall),
                          if (subtitle != null) ...[
                            const SizedBox(height: Esp.e2),
                            Text(subtitle!, style: TextStyle(color: t.suave)),
                          ],
                          const SizedBox(height: Esp.e4),
                          ...children,
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});
  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _email = TextEditingController();
  final _password = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_email.text.trim().isEmpty || _password.text.isEmpty) {
      setState(() => _error = 'Informe e-mail e senha.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(authControllerProvider.notifier).login(_email.text, _password.text);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _fill(String email) {
    _email.text = email;
    _password.text = demoPassword;
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(authControllerProvider);
    final notice = state is SignedOut ? state.message : null;
    final demo = ref.watch(configProvider).demoMode;
    return _AuthFrame(
      title: 'Entrar',
      subtitle: 'Use o mesmo e-mail e senha do painel da imobiliária.',
      children: [
        if (notice != null) ...[
          ClipRRect(
            borderRadius: BorderRadius.circular(Esp.rMd),
            child: Aviso(text: notice, tone: Tone.info, dense: true),
          ),
          const SizedBox(height: Esp.e3),
        ],
        TextField(
          key: const Key('email'),
          controller: _email,
          keyboardType: TextInputType.emailAddress,
          autofillHints: const [AutofillHints.username],
          decoration: const InputDecoration(labelText: 'E-mail'),
        ),
        const SizedBox(height: Esp.e3),
        TextField(
          key: const Key('senha'),
          controller: _password,
          obscureText: true,
          autofillHints: const [AutofillHints.password],
          decoration: const InputDecoration(labelText: 'Senha'),
          onSubmitted: (_) => _submit(),
        ),
        if (_error != null) ...[
          const SizedBox(height: Esp.e3),
          Text(
            _error!,
            key: const Key('erro-login'),
            style: TextStyle(color: context.farol.erro),
          ),
        ],
        const SizedBox(height: Esp.e4),
        FilledButton(
          key: const Key('entrar'),
          onPressed: _busy ? null : _submit,
          child: _busy
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Text('Continuar'),
        ),
        const SizedBox(height: Esp.e3),
        Text(
          'Esqueceu a senha? Recupere pelo painel web.',
          textAlign: TextAlign.center,
          style: TextStyle(color: context.farol.suave),
        ),
        if (demo) ...[
          const Divider(height: Esp.e8),
          Text(
            'Demonstração (dados fictícios) · senha $demoPassword · código $demoTotpCode',
            style: TextStyle(color: context.farol.suave, fontSize: 12),
          ),
          const SizedBox(height: Esp.e2),
          Wrap(
            spacing: Esp.e2,
            runSpacing: Esp.e2,
            children: [
              ActionChip(
                key: const Key('demo-gestor'),
                label: const Text('Rita (gestora)'),
                onPressed: () => _fill(DemoAccounts.gestor),
              ),
              ActionChip(
                key: const Key('demo-corretor'),
                label: const Text('Carlos (corretor)'),
                onPressed: () => _fill(DemoAccounts.corretor),
              ),
              ActionChip(
                label: const Text('Ana (2 imobiliárias)'),
                onPressed: () => _fill(DemoAccounts.duasImobiliarias),
              ),
              ActionChip(
                label: const Text('Bruno (suspensa)'),
                onPressed: () => _fill(DemoAccounts.suspensa),
              ),
            ],
          ),
        ],
      ],
    );
  }
}

class TotpScreen extends ConsumerStatefulWidget {
  const TotpScreen({super.key});
  @override
  ConsumerState<TotpScreen> createState() => _TotpScreenState();
}

class _TotpScreenState extends ConsumerState<TotpScreen> {
  final _code = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final code = _code.text.trim();
    if (!RegExp(r'^\d{6}$').hasMatch(code)) {
      setState(() => _error = 'Digite os 6 números do autenticador.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(authControllerProvider.notifier).verifyTotp(code);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return _AuthFrame(
      title: 'Código do autenticador',
      subtitle: 'Abra o app autenticador do celular e digite o código de 6 números.',
      children: [
        TextField(
          key: const Key('codigo'),
          controller: _code,
          autofocus: true,
          keyboardType: TextInputType.number,
          maxLength: 6,
          autofillHints: const [AutofillHints.oneTimeCode],
          style: const TextStyle(fontSize: 24, letterSpacing: 8),
          textAlign: TextAlign.center,
          decoration: const InputDecoration(counterText: ''),
          onSubmitted: (_) => _submit(),
        ),
        if (_error != null)
          Text(
            _error!,
            key: const Key('erro-codigo'),
            style: TextStyle(color: context.farol.erro),
          ),
        const SizedBox(height: Esp.e4),
        FilledButton(
          key: const Key('confirmar-codigo'),
          onPressed: _busy ? null : _submit,
          child: const Text('Entrar'),
        ),
        TextButton(
          onPressed: () => ref.read(authControllerProvider.notifier).cancelLogin(),
          child: const Text('Voltar'),
        ),
      ],
    );
  }
}

class ChooseTenantScreen extends ConsumerWidget {
  const ChooseTenantScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(authControllerProvider);
    final tenants = state is ChoosingTenant ? state.tenants : const [];
    return _AuthFrame(
      title: 'Escolha a imobiliária',
      subtitle: 'Sua conta faz parte de mais de uma. Dá para trocar saindo e entrando de novo.',
      children: [
        for (final t in tenants)
          Card(
            child: ListTile(
              key: ValueKey('imobiliaria-${t.id}'),
              leading: const Icon(Icons.apartment),
              title: Text(t.name),
              subtitle: Text(t.role.label),
              trailing: const Icon(Icons.chevron_right),
              onTap: () async {
                try {
                  await ref.read(authControllerProvider.notifier).chooseTenant(t.id);
                } on ApiException catch (e) {
                  if (context.mounted) showApiError(context, e);
                }
              },
            ),
          ),
        TextButton(
          onPressed: () => ref.read(authControllerProvider.notifier).cancelLogin(),
          child: const Text('Voltar'),
        ),
      ],
    );
  }
}

class LockScreen extends ConsumerStatefulWidget {
  const LockScreen({super.key});
  @override
  ConsumerState<LockScreen> createState() => _LockScreenState();
}

class _LockScreenState extends ConsumerState<LockScreen> {
  final _pin = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _pin.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final ok = await ref.read(appLockProvider.notifier).unlock(_pin.text);
    if (!ok && mounted) {
      final left = ref.read(appLockProvider).attemptsLeft;
      setState(() => _error = 'PIN incorreto. Restam $left tentativas.');
      _pin.clear();
    }
  }

  @override
  Widget build(BuildContext context) {
    final me = ref.watch(meProvider);
    return _AuthFrame(
      title: 'App bloqueado',
      subtitle: me == null ? null : 'Olá, ${me.user.name.split(' ').first}. Digite seu PIN.',
      children: [
        TextField(
          key: const Key('pin'),
          controller: _pin,
          autofocus: true,
          obscureText: true,
          maxLength: 6,
          keyboardType: TextInputType.number,
          textAlign: TextAlign.center,
          style: const TextStyle(fontSize: 24, letterSpacing: 8),
          decoration: const InputDecoration(counterText: ''),
          onSubmitted: (_) => _submit(),
        ),
        if (_error != null)
          Text(
            _error!,
            key: const Key('erro-pin'),
            style: TextStyle(color: context.farol.erro),
          ),
        const SizedBox(height: Esp.e4),
        FilledButton(
          key: const Key('desbloquear'),
          onPressed: _submit,
          child: const Text('Desbloquear'),
        ),
        TextButton(
          onPressed: () => ref.read(authControllerProvider.notifier).logout(),
          child: const Text('Sair e entrar com senha'),
        ),
      ],
    );
  }
}

class SplashScreen extends StatelessWidget {
  const SplashScreen({super.key});
  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: context.farol.lateralFundo,
    body: const Center(child: CircularProgressIndicator()),
  );
}
