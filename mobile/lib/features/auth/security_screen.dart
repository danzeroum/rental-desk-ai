/// Segurança do app: liga/desliga o PIN pedido ao reabrir.
library;

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/theme/farol.dart';
import '../../core/widgets/common.dart';
import 'app_lock.dart';

class SecurityScreen extends ConsumerWidget {
  const SecurityScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final lock = ref.watch(appLockProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Segurança do app')),
      body: Readable(
        child: ListView(
          padding: const EdgeInsets.all(Esp.e4),
          children: [
            Card(
              child: SwitchListTile(
                key: const Key('pin-ativo'),
                title: const Text('Pedir PIN ao reabrir o app'),
                subtitle: const Text(
                  'Depois de 1 minuto fora do app. Cinco erros encerram a sessão.',
                ),
                value: lock.enabled,
                onChanged: (on) async {
                  if (!on) {
                    await ref.read(appLockProvider.notifier).disable();
                    if (context.mounted) showOk(context, 'PIN desligado.');
                    return;
                  }
                  final pin = await showDialog<String>(
                    context: context,
                    builder: (_) => const _NewPinDialog(),
                  );
                  if (pin == null) return;
                  await ref.read(appLockProvider.notifier).enable(pin);
                  if (context.mounted) showOk(context, 'PIN ligado.');
                },
              ),
            ),
            const SizedBox(height: Esp.e3),
            Text(
              'Conversas e telefones de clientes não ficam salvos no aparelho: o app busca do '
              'servidor a cada vez e apaga da memória ao sair.',
              style: TextStyle(color: context.farol.suave, fontSize: 13),
            ),
          ],
        ),
      ),
    );
  }
}

class _NewPinDialog extends StatefulWidget {
  const _NewPinDialog();
  @override
  State<_NewPinDialog> createState() => _NewPinDialogState();
}

class _NewPinDialogState extends State<_NewPinDialog> {
  final _pin = TextEditingController();
  final _again = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _pin.dispose();
    _again.dispose();
    super.dispose();
  }

  void _submit() {
    if (!pinFormat.hasMatch(_pin.text)) {
      setState(() => _error = 'O PIN precisa ter de 4 a 6 números.');
    } else if (_pin.text != _again.text) {
      setState(() => _error = 'Os dois PINs não são iguais.');
    } else {
      Navigator.pop(context, _pin.text);
    }
  }

  @override
  Widget build(BuildContext context) {
    InputDecoration deco(String l) => InputDecoration(labelText: l, counterText: '');
    return AlertDialog(
      title: const Text('Criar PIN'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            key: const Key('novo-pin'),
            controller: _pin,
            obscureText: true,
            maxLength: 6,
            keyboardType: TextInputType.number,
            decoration: deco('PIN (4 a 6 números)'),
          ),
          TextField(
            key: const Key('repetir-pin'),
            controller: _again,
            obscureText: true,
            maxLength: 6,
            keyboardType: TextInputType.number,
            decoration: deco('Repita o PIN'),
          ),
          if (_error != null) Text(_error!, style: TextStyle(color: context.farol.erro)),
        ],
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancelar')),
        FilledButton(key: const Key('salvar-pin'), onPressed: _submit, child: const Text('Salvar')),
      ],
    );
  }
}
