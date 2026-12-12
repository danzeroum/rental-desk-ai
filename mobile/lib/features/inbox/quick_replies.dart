/// Respostas rápidas da equipe: frases prontas que **preenchem** o campo da conversa (nunca
/// enviam sozinhas). Só aparecem quando o campo livre existe, então respeitam a janela de 24 h
/// do WhatsApp, o PARAR e a imobiliária fora de serviço do mesmo jeito que o texto digitado.
///
/// Sem números, valores, datas ou códigos (regra 1 do produto): isso vem da ficha e do
/// servidor, não de texto pronto.
library;

import 'package:material_ui/material_ui.dart';

import '../../core/theme/farol.dart';

class QuickReply {
  const QuickReply(this.label, this.text);
  final String label, text;
}

const quickReplies = [
  QuickReply('Apresentação', 'Olá! Sou da equipe e vou continuar o seu atendimento por aqui.'),
  QuickReply('Um momento', 'Um momento, por favor: estou conferindo isso para você.'),
  QuickReply(
    'Confirmar com o proprietário',
    'Vou confirmar a disponibilidade com o proprietário e já te retorno.',
  ),
  QuickReply('Ligar', 'Posso te ligar para combinarmos os detalhes?'),
  QuickReply('Enviar a ficha', 'Vou te enviar a ficha do imóvel com as informações completas.'),
  QuickReply('Agradecimento', 'Obrigado pelo contato! Qualquer dúvida, é só chamar.'),
];

/// Folha com as respostas. Devolve o texto escolhido ou `null`.
Future<String?> showQuickReplies(BuildContext context) => showModalBottomSheet<String>(
  context: context,
  showDragHandle: true,
  isScrollControlled: true,
  builder: (sheet) => SafeArea(
    child: ListView(
      shrinkWrap: true,
      children: [
        ListTile(
          title: const Text('Respostas rápidas', style: TextStyle(fontWeight: FontWeight.w700)),
          subtitle: Text(
            'Preenche o campo; você revisa antes de enviar. Dica: digite / no campo vazio.',
            style: TextStyle(color: sheet.farol.suave),
          ),
        ),
        for (final (i, r) in quickReplies.indexed)
          ListTile(
            key: Key('resposta-rapida-$i'),
            leading: const Icon(Icons.bolt_outlined),
            title: Text(r.label),
            subtitle: Text(r.text),
            onTap: () => Navigator.pop(sheet, r.text),
          ),
        const SizedBox(height: Esp.e4),
      ],
    ),
  ),
);
