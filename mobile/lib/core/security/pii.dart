/// LGPD no aparelho: nada de dado pessoal em log ou relatório de erro (CLAUDE.md, regra 5).
///
/// [scrubPii] mascara CPF, cartão, e-mail, telefone e chave Pix aleatória. [AppLog] é o único
/// ponto de log do app: grava só evento + campos técnicos, sempre depois do mascaramento, e nunca
/// recebe corpo de mensagem ou nome de cliente (quem chama passa ids e códigos).
library;

import 'package:flutter/foundation.dart';

final _email = RegExp(r'[\w.+-]+@[\w-]+(\.[\w-]+)+');
final _cpf = RegExp(r'\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b');
final _card = RegExp(r'\b\d{4}([ -]?)\d{4}\1\d{4}\1\d{1,7}\b');
final _uuidPix = RegExp(
  r'\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b',
);
final _phone = RegExp(r'(\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}\b');
final _bearer = RegExp(r'(Bearer\s+)[A-Za-z0-9._~+/=-]+');

/// Texto qualquer → texto sem dados pessoais. Ordem importa: cartão antes de telefone.
String scrubPii(String input) {
  return input
      .replaceAllMapped(_bearer, (m) => '${m[1]}[token]')
      .replaceAll(_email, '[e-mail]')
      .replaceAll(_uuidPix, '[chave]')
      .replaceAll(_cpf, '[cpf]')
      .replaceAll(_card, '[cartao]')
      .replaceAll(_phone, '[telefone]');
}

/// Telefone para exibir a quem tem direito (gestor ou quem assumiu): "+55 11 9****-4444".
String maskPhoneForDisplay(String e164) {
  final digits = e164.replaceAll(RegExp(r'\D'), '');
  if (digits.length < 8) return '****';
  final tail = digits.substring(digits.length - 4);
  return '+${digits.substring(0, 2)} ${digits.substring(2, 4)} *****-$tail';
}

typedef LogSink = void Function(String line);

/// Log técnico do app. Sem PII por construção: aceita só evento e campos simples, e ainda
/// passa tudo por [scrubPii] (defesa em profundidade). Em produção, o mesmo sink alimentaria
/// um coletor de erros (ex.: Sentry com `sendDefaultPii: false`).
class AppLog {
  AppLog._();

  static LogSink sink = (line) {
    if (kDebugMode) debugPrint(line);
  };

  static void event(String name, [Map<String, Object?> fields = const {}]) {
    final parts = fields.entries.map((e) => '${e.key}=${e.value}').join(' ');
    sink(scrubPii('[app] $name${parts.isEmpty ? '' : ' $parts'}'));
  }

  static void error(String name, Object error, [StackTrace? stack]) {
    // Só o tipo do erro e o código; a mensagem pode carregar texto do usuário.
    final kind = error.runtimeType.toString();
    sink(scrubPii('[app] erro $name tipo=$kind'));
  }
}
