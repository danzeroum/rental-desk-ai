/// Imagem no chat (D101): as mesmas regras do servidor (`app/domain/media.py`), checadas no
/// aparelho só para avisar antes de subir. Quem decide é o servidor: ele confere os magic bytes
/// de novo, tira EXIF/GPS/câmera e recusa com 413/415.
library;

import 'dart:typed_data';

/// 5 MB, como no servidor.
const maxImageBytes = 5 * 1024 * 1024;

/// Legenda vai como legenda do WhatsApp/Telegram (limite de 1.024 caracteres).
const maxCaptionLength = 1024;

/// Aviso no lugar da imagem expurgada pela retenção (90 dias por padrão).
const purgedImageNotice = 'Imagem removida pela política de retenção';

/// D102: imagem do cliente ainda sendo baixada pelo servidor (o canal manda só a referência).
const pendingImageNotice = 'Recebendo a imagem do cliente…';

/// D102: a imagem do cliente não chegou (arquivo inválido, acima de 5 MB ou indisponível).
const notReceivedImageNotice =
    'Imagem do cliente não recebida: arquivo inválido, acima de 5 MB ou indisponível no canal.';

/// D102: vídeo, documento, figurinha ou localização: o sistema não baixa nem mostra.
const unsupportedMediaNotice =
    'O cliente mandou um arquivo que o sistema não abre (vídeo, documento, figurinha ou '
    'localização). Peça para descrever por texto.';

/// O aviso no lugar da mídia, com as mesmas regras do servidor (`image_status` e `kind`).
String? mediaNotice({required String kind, String? imageStatus}) {
  if (kind == 'media') return unsupportedMediaNotice;
  if (kind != 'image') return null;
  return switch (imageStatus) {
    'pending' => pendingImageNotice,
    'not_received' => notReceivedImageNotice,
    _ => null,
  };
}

/// Tipo pelos primeiros bytes (nunca pela extensão ou pelo que o seletor diz).
String? sniffImage(Uint8List bytes) {
  bool startsWith(List<int> prefix, [int offset = 0]) {
    if (bytes.length < offset + prefix.length) return false;
    for (var i = 0; i < prefix.length; i++) {
      if (bytes[offset + i] != prefix[i]) return false;
    }
    return true;
  }

  if (startsWith(const [0xFF, 0xD8, 0xFF])) return 'image/jpeg';
  if (startsWith(const [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])) return 'image/png';
  if (startsWith('RIFF'.codeUnits) && startsWith('WEBP'.codeUnits, 8)) return 'image/webp';
  return null;
}

/// Problema da imagem escolhida, em português, ou `null` se pode enviar.
String? imageProblem(Uint8List bytes) {
  if (bytes.isEmpty) return 'A imagem está vazia.';
  if (bytes.length > maxImageBytes) return 'A imagem passa de 5 MB. Escolha uma menor.';
  if (sniffImage(bytes) == null) return 'Envie uma foto JPEG, PNG ou WebP.';
  return null;
}
