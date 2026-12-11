/// Diálogo de bloqueio manual: entrada (inclusiva) e saída (exclusiva), como na planilha.
library;

import 'package:material_ui/material_ui.dart';

import '../../core/format.dart';
import '../../core/theme/farol.dart';

class BlockRequest {
  const BlockRequest(this.start, this.end, this.note);

  /// ISO "AAAA-MM-DD".
  final String start, end;
  final String? note;
}

final _brDate = RegExp(r'^(\d{2})/(\d{2})/(\d{4})$');

/// "28/12/2026" → data civil; `null` se inválida.
DateTime? parseBrDate(String text) {
  final m = _brDate.firstMatch(text.trim());
  if (m == null) return null;
  final d = int.parse(m[1]!), mo = int.parse(m[2]!), y = int.parse(m[3]!);
  final dt = DateTime.utc(y, mo, d);
  return (dt.day == d && dt.month == mo && dt.year == y) ? dt : null;
}

/// Validação pura do pedido (testada à parte). Devolve a mensagem de erro ou `null`.
String? validateBlock(DateTime? start, DateTime? end, DateTime today) {
  if (start == null || end == null) return 'Use datas no formato DD/MM/AAAA.';
  if (!start.isBefore(end)) return 'A saída precisa ser depois da entrada.';
  if (end.isBefore(today) || end == today) return 'Essas datas já passaram.';
  return null;
}

Future<BlockRequest?> showBlockDialog(BuildContext context, DateTime now) {
  return showDialog<BlockRequest>(
    context: context,
    builder: (_) => _BlockDialog(today: saoPauloDate(now)),
  );
}

class _BlockDialog extends StatefulWidget {
  const _BlockDialog({required this.today});
  final DateTime today;
  @override
  State<_BlockDialog> createState() => _BlockDialogState();
}

class _BlockDialogState extends State<_BlockDialog> {
  final _start = TextEditingController();
  final _end = TextEditingController();
  final _note = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _start.dispose();
    _end.dispose();
    _note.dispose();
    super.dispose();
  }

  Future<void> _pick(TextEditingController c) async {
    final picked = await showDatePicker(
      context: context,
      firstDate: widget.today,
      lastDate: widget.today.add(const Duration(days: 730)),
      initialDate: parseBrDate(c.text) ?? widget.today,
    );
    if (picked != null) c.text = dateBr(picked);
  }

  void _submit() {
    final s = parseBrDate(_start.text);
    final e = parseBrDate(_end.text);
    final error = validateBlock(s, e, widget.today);
    if (error != null) {
      setState(() => _error = error);
      return;
    }
    Navigator.pop(context, BlockRequest(isoDate(s!), isoDate(e!), _note.text.trim()));
  }

  Widget _field(String label, TextEditingController c, Key key) => TextField(
    key: key,
    controller: c,
    keyboardType: TextInputType.datetime,
    decoration: InputDecoration(
      labelText: label,
      hintText: 'DD/MM/AAAA',
      suffixIcon: IconButton(
        tooltip: 'Escolher no calendário',
        icon: const Icon(Icons.calendar_month),
        onPressed: () => _pick(c),
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Bloquear datas'),
      content: SizedBox(
        width: 360,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            _field('Entrada', _start, const Key('bloqueio-entrada')),
            const SizedBox(height: Esp.e3),
            _field('Saída', _end, const Key('bloqueio-saida')),
            const SizedBox(height: Esp.e1),
            Text(
              'A noite da saída fica livre (como na planilha).',
              style: TextStyle(color: context.farol.suave, fontSize: 12),
            ),
            const SizedBox(height: Esp.e3),
            TextField(
              controller: _note,
              maxLength: 120,
              decoration: const InputDecoration(labelText: 'Motivo (opcional)'),
            ),
            if (_error != null)
              Text(
                _error!,
                key: const Key('erro-bloqueio'),
                style: TextStyle(color: context.farol.erro),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancelar')),
        FilledButton(
          key: const Key('confirmar-bloqueio'),
          onPressed: _submit,
          child: const Text('Bloquear'),
        ),
      ],
    );
  }
}
