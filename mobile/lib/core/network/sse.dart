/// Leitor de Server-Sent Events (`text/event-stream`) para o `GET /api/v1/app/stream`.
///
/// Implementa o essencial da especificação WHATWG: linhas `event:`, `data:` (várias se juntam
/// com `\n`), `id:`, comentários (`:` — o heartbeat do servidor) e evento despachado na linha
/// em branco. Puro: recebe pedaços de bytes já decodificados como texto.
library;

import 'dart:async';
import 'dart:convert';

class SseEvent {
  const SseEvent({required this.event, required this.data, this.id});
  final String event;
  final String data;
  final String? id;
}

class SseParser extends StreamTransformerBase<String, SseEvent> {
  const SseParser();

  @override
  Stream<SseEvent> bind(Stream<String> stream) {
    return Stream<SseEvent>.eventTransformed(
      stream.transform(const LineSplitter()),
      _SseSink.new,
    );
  }
}

class _SseSink implements EventSink<String> {
  _SseSink(this._out);

  final EventSink<SseEvent> _out;
  String _event = 'message';
  final List<String> _data = [];
  String? _id;

  @override
  void add(String line) {
    if (line.isEmpty) {
      _dispatch();
      return;
    }
    if (line.startsWith(':')) return; // comentário / heartbeat
    final idx = line.indexOf(':');
    final field = idx < 0 ? line : line.substring(0, idx);
    var value = idx < 0 ? '' : line.substring(idx + 1);
    if (value.startsWith(' ')) value = value.substring(1);
    switch (field) {
      case 'event':
        _event = value;
      case 'data':
        _data.add(value);
      case 'id':
        _id = value;
    }
  }

  void _dispatch() {
    if (_data.isNotEmpty) {
      _out.add(SseEvent(event: _event, data: _data.join('\n'), id: _id));
    }
    _event = 'message';
    _data.clear();
  }

  @override
  void addError(Object error, [StackTrace? stackTrace]) => _out.addError(error, stackTrace);

  @override
  void close() {
    _dispatch();
    _out.close();
  }
}
