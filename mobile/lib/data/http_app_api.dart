/// Implementação HTTP do contrato (`Dio`), com renovação automática do access token.
///
/// - Access token (15 min) só em memória; refresh token (rotativo) no [SecureStore].
/// - 401 numa chamada autenticada → uma renovação (single-flight: várias chamadas esperam a
///   mesma) e nova tentativa. Renovação recusada (`REFRESH_REUSED`, `SESSION_REVOKED`…) →
///   tokens apagados e [onSessionEnded] avisa o app para voltar ao login.
/// - `tenant_id` e papel nunca saem do app: vêm só dos claims assinados do servidor.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:dio/dio.dart';

import '../core/config.dart';
import '../core/errors.dart';
import '../core/media.dart';
import '../core/network/sse.dart';
import '../core/security/pii.dart';
import '../core/storage/secure_store.dart';
import 'app_api.dart';
import 'models.dart';

class TokenStore {
  TokenStore(this._store);

  final SecureStore _store;
  String? access;

  Future<String?> refresh() => _store.read(StoreKeys.refreshToken);

  Future<void> save(TokenPair pair) async {
    access = pair.accessToken;
    await _store.write(StoreKeys.refreshToken, pair.refreshToken);
  }

  Future<void> clear() async {
    access = null;
    await _store.delete(StoreKeys.refreshToken);
  }
}

ApiException toApiException(Object error) {
  if (error is ApiException) return error;
  if (error is DioException) {
    final response = error.response;
    if (response == null) {
      return ApiException(ErrorCodes.network, defaultMessageFor(ErrorCodes.network));
    }
    final status = response.statusCode ?? 0;
    final body = response.data;
    if (body is Map && body['error'] is Map) {
      final e = body['error'] as Map;
      final code = e['code'] as String? ?? ErrorCodes.server;
      return ApiException(code, e['message'] as String? ?? defaultMessageFor(code), status: status);
    }
    final code = switch (status) {
      401 => ErrorCodes.unauthenticated,
      403 => ErrorCodes.forbidden,
      404 => ErrorCodes.notFound,
      409 => ErrorCodes.conflict,
      410 => ErrorCodes.mediaPurged,
      413 => ErrorCodes.mediaTooLarge,
      415 => ErrorCodes.mediaUnsupportedType,
      422 => ErrorCodes.validation,
      _ => ErrorCodes.server,
    };
    return ApiException(code, defaultMessageFor(code), status: status);
  }
  return ApiException(ErrorCodes.server, defaultMessageFor(ErrorCodes.server));
}

class HttpAppApi implements AppApi {
  HttpAppApi({required AppConfig config, required this.tokens, Dio? dio, this.onSessionEnded})
    : _dio = dio ?? Dio() {
    _dio.options
      ..baseUrl = '${config.apiBaseUrl}${AppConfig.apiPrefix}'
      ..connectTimeout = const Duration(seconds: 10)
      ..receiveTimeout = const Duration(seconds: 20)
      ..headers['Accept'] = 'application/json';
    _dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) {
          final token = tokens.access;
          if (token != null && options.extra['public'] != true) {
            options.headers['Authorization'] = 'Bearer $token';
          }
          handler.next(options);
        },
        onError: (error, handler) async {
          final request = error.requestOptions;
          final retriable =
              error.response?.statusCode == 401 &&
              request.extra['public'] != true &&
              request.extra['retried'] != true;
          if (!retriable) return handler.next(error);
          try {
            await _refreshOnce();
            request.extra['retried'] = true;
            request.headers['Authorization'] = 'Bearer ${tokens.access}';
            // Multipart (imagem) não pode ser enviado duas vezes: o reenvio leva uma cópia.
            if (request.data is FormData) request.data = (request.data as FormData).clone();
            handler.resolve(await _dio.fetch<dynamic>(request));
          } on ApiException {
            handler.next(error);
          } on DioException catch (e) {
            handler.next(e);
          }
        },
      ),
    );
  }

  final Dio _dio;
  final TokenStore tokens;

  /// Sessão encerrada pelo servidor (revogada, refresh reutilizado ou vencido).
  void Function()? onSessionEnded;
  Future<void>? _refreshing;

  static Options get _public => Options(extra: {'public': true});

  Future<void> _refreshOnce() => _refreshing ??= _doRefresh().whenComplete(() {
    _refreshing = null;
  });

  Future<void> _doRefresh() async {
    final refresh = await tokens.refresh();
    if (refresh == null) {
      throw const ApiException(ErrorCodes.unauthenticated, 'Entre de novo.', status: 401);
    }
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        '/auth/refresh',
        data: {'refresh_token': refresh},
        options: _public,
      );
      await tokens.save(TokenPair.fromJson(res.data!));
    } catch (e) {
      final ex = toApiException(e);
      if (ex.isAuth || ex.status == 401) {
        AppLog.event('sessao_encerrada', {'codigo': ex.code});
        await tokens.clear();
        onSessionEnded?.call();
      }
      throw ex;
    }
  }

  Future<T> _call<T>(Future<Response<dynamic>> Function() run, T Function(dynamic) parse) async {
    try {
      final res = await run();
      return parse(res.data);
    } catch (e) {
      throw toApiException(e);
    }
  }

  Map<String, dynamic> _map(dynamic d) => d as Map<String, dynamic>;

  // --- autenticação

  @override
  Future<LoginStep> login({required String email, required String password}) => _call(
    () => _dio.post<dynamic>(
      '/auth/login',
      data: {'email': email, 'password': password},
      options: _public,
    ),
    (d) => LoginStep.fromJson(_map(d)),
  ).then(_keep);

  @override
  Future<LoginStep> verifyTotp({required String mfaToken, required String code}) => _call(
    () => _dio.post<dynamic>(
      '/auth/totp',
      data: {'mfa_token': mfaToken, 'code': code},
      options: _public,
    ),
    (d) => LoginStep.fromJson(_map(d)),
  ).then(_keep);

  @override
  Future<TokenPair> chooseTenant({required String choiceToken, required String tenantId}) =>
      _call(
        () => _dio.post<dynamic>(
          '/auth/escolher',
          data: {'choice_token': choiceToken, 'tenant_id': tenantId},
          options: _public,
        ),
        (d) => TokenPair.fromJson(_map(d)),
      ).then((p) async {
        await tokens.save(p);
        return p;
      });

  Future<LoginStep> _keep(LoginStep step) async {
    if (step is TokenPair) await tokens.save(step);
    return step;
  }

  @override
  Future<Me> restoreSession() async {
    await _refreshOnce();
    return me();
  }

  @override
  Future<Me> me() => _call(() => _dio.get<dynamic>('/auth/me'), (d) => Me.fromJson(_map(d)));

  @override
  Future<void> logout() async {
    final refresh = await tokens.refresh();
    try {
      await _dio.post<dynamic>('/auth/logout', data: {'refresh_token': refresh});
    } catch (_) {
      // Sair funciona mesmo offline: os tokens locais somem de qualquer jeito.
    } finally {
      await tokens.clear();
    }
  }

  // --- push

  @override
  Future<void> registerDevice({required String platform, required String token}) => _call(
    () => _dio.post<dynamic>('/devices', data: {'platform': platform, 'token': token}),
    (_) {},
  );

  /// O token vai no corpo, não no caminho: não aparece em log de acesso.
  @override
  Future<void> unregisterDevice(String token) =>
      _call(() => _dio.delete<dynamic>('/devices', data: {'token': token}), (_) {});

  // --- passagens e conversa

  @override
  Future<HandoffPage> handoffs(HandoffFilter filter, {String? cursor}) => _call(
    () => _dio.get<dynamic>(
      '/passagens',
      queryParameters: {'filtro': filter.wire, 'cursor': ?cursor},
    ),
    (d) => HandoffPage.fromJson(_map(d)),
  );

  Future<Handoff> _handoffPost(String path, [Object? data]) =>
      _call(() => _dio.post<dynamic>(path, data: data), (d) => Handoff.fromJson(_map(d)));

  @override
  Future<Handoff> assume(String handoffId) => _handoffPost('/passagens/$handoffId/assumir');

  @override
  Future<Handoff> reassign(String handoffId, String userId) =>
      _handoffPost('/passagens/$handoffId/reatribuir', {'user_id': userId});

  @override
  Future<Handoff> setOutcome(String handoffId, Outcome outcome, {String? notes}) =>
      _handoffPost('/passagens/$handoffId/desfecho', {'outcome': outcome.name, 'notes': notes});

  @override
  Future<ConversationDetail> conversation(String conversationId) => _call(
    () => _dio.get<dynamic>('/conversas/$conversationId'),
    (d) => ConversationDetail.fromJson(_map(d)),
  );

  @override
  Future<MessagePage> messages(String conversationId, {String? beforeId}) => _call(
    () => _dio.get<dynamic>(
      '/conversas/$conversationId/mensagens',
      queryParameters: {'before_id': ?beforeId},
    ),
    (d) => MessagePage.fromJson(_map(d)),
  );

  Future<ChatMessage> _send(String conversationId, Map<String, dynamic> body) => _call(
    () => _dio.post<dynamic>('/conversas/$conversationId/mensagens', data: body),
    (d) => ChatMessage.fromJson(_map(d)),
  );

  @override
  Future<ChatMessage> sendText(String conversationId, String text, {required String clientId}) =>
      _send(conversationId, {'text': text, 'client_id': clientId});

  @override
  Future<ChatMessage> sendTemplate(String conversationId, String templateName) =>
      _send(conversationId, {'template': templateName});

  @override
  Future<ChatMessage> sendPropertyCard(String conversationId, String propertyCode) => _call(
    () => _dio.post<dynamic>(
      '/conversas/$conversationId/fichas',
      data: {'property_code': propertyCode},
    ),
    (d) => ChatMessage.fromJson(_map(d)),
  );

  @override
  Future<ChatMessage> sendImage(
    String conversationId,
    Uint8List bytes, {
    required String clientId,
    String? caption,
  }) {
    final mime = sniffImage(bytes) ?? 'application/octet-stream';
    final name = 'imagem.${mime.split('/').last}';
    return _call(
      () => _dio.post<dynamic>(
        '/conversas/$conversationId/mensagens/imagem',
        data: FormData.fromMap({
          'client_id': clientId,
          if (caption != null && caption.trim().isNotEmpty) 'caption': caption.trim(),
          'file': MultipartFile.fromBytes(
            bytes,
            filename: name,
            contentType: DioMediaType.parse(mime),
          ),
        }),
        options: Options(sendTimeout: const Duration(seconds: 60)),
      ),
      (d) => ChatMessage.fromJson(_map(d)),
    );
  }

  /// Só pelo id, dentro da API (nunca seguimos uma URL de fora). Dio não tem cache em disco:
  /// os bytes vivem só na memória de quem os mostra.
  @override
  Future<Uint8List> imageBytes(String imageId) => _call(
    () => _dio.get<List<int>>(
      '/midias/${Uri.encodeComponent(imageId)}',
      options: Options(
        responseType: ResponseType.bytes,
        headers: {'Cache-Control': 'no-store'},
        receiveTimeout: const Duration(seconds: 60),
      ),
    ),
    (d) => Uint8List.fromList(d as List<int>),
  );

  @override
  Future<List<MessageTemplate>> templates(String conversationId) => _call(
    () => _dio.get<dynamic>('/conversas/$conversationId/templates'),
    (d) => (d as List).map((e) => MessageTemplate.fromJson(_map(e))).toList(),
  );

  @override
  Future<ConversationDetail> returnToAssistant(String conversationId) => _call(
    () => _dio.post<dynamic>('/conversas/$conversationId/devolver-ia'),
    (d) => ConversationDetail.fromJson(_map(d)),
  );

  // --- agenda

  @override
  Future<List<Visit>> visits(VisitPeriod period, {required bool mineOnly}) => _call(
    () => _dio.get<dynamic>(
      '/visitas',
      queryParameters: {'periodo': period.name, 'escopo': mineOnly ? 'minhas' : 'todas'},
    ),
    (d) => (d as List).map((e) => Visit.fromJson(_map(e))).toList(),
  );

  @override
  Future<Visit> confirmVisit(String visitId) => _call(
    () => _dio.post<dynamic>('/visitas/$visitId/confirmar'),
    (d) => Visit.fromJson(_map(d)),
  );

  @override
  Future<Visit> declineVisit(String visitId) =>
      _call(() => _dio.post<dynamic>('/visitas/$visitId/recusar'), (d) => Visit.fromJson(_map(d)));

  // --- catálogo e datas

  @override
  Future<CatalogPage> searchProperties(CatalogQuery query) => _call(
    () => _dio.get<dynamic>('/imoveis', queryParameters: query.toQuery()),
    (d) => CatalogPage.fromJson(_map(d)),
  );

  @override
  Future<PropertyDetail> property(String code) => _call(
    () => _dio.get<dynamic>('/imoveis/${Uri.encodeComponent(code)}'),
    (d) => PropertyDetail.fromJson(_map(d)),
  );

  @override
  Future<Availability> availability(String code, String month) => _call(
    () => _dio.get<dynamic>(
      '/imoveis/${Uri.encodeComponent(code)}/disponibilidade',
      queryParameters: {'mes': month},
    ),
    (d) => Availability.fromJson(_map(d)),
  );

  @override
  Future<DateBlock> createBlock(String code, String startDate, String endDate, {String? note}) =>
      _call(
        () => _dio.post<dynamic>(
          '/imoveis/${Uri.encodeComponent(code)}/bloqueios',
          data: {'start_date': startDate, 'end_date': endDate, 'note': note},
        ),
        (d) => DateBlock.fromJson(_map(d)),
      );

  @override
  Future<void> removeBlock(String blockId) =>
      _call(() => _dio.delete<dynamic>('/bloqueios/$blockId'), (_) {});

  @override
  Future<void> confirmDates() => _call(() => _dio.post<dynamic>('/datas/confirmar'), (_) {});

  // --- resultados e gestão

  @override
  Future<Results> results(ResultsPeriod period) => _call(
    () => _dio.get<dynamic>('/resultados', queryParameters: {'periodo': period.wire}),
    (d) => Results.fromJson(_map(d)),
  );

  @override
  Future<List<TeamMember>> team() => _call(
    () => _dio.get<dynamic>('/equipe'),
    (d) => (d as List).map((e) => TeamMember.fromJson(_map(e))).toList(),
  );

  @override
  Future<TeamMember> invite({required String name, required String email, required Role role}) =>
      _call(
        () =>
            _dio.post<dynamic>('/equipe', data: {'name': name, 'email': email, 'role': role.name}),
        (d) => TeamMember.fromJson(_map(d)),
      );

  @override
  Future<void> removeMember(String userId) =>
      _call(() => _dio.delete<dynamic>('/equipe/$userId'), (_) {});

  @override
  Future<void> revokeSessions(String userId) =>
      _call(() => _dio.post<dynamic>('/equipe/$userId/sessoes/revogar'), (_) {});

  @override
  Future<TeamMember> setMemberDuty(String userId, DutyStatus status) => _call(
    () => _dio.put<dynamic>('/equipe/$userId/plantao', data: {'status': status.name}),
    (d) => TeamMember.fromJson(_map(d)),
  );

  @override
  Future<Me> setMyDuty(DutyStatus status) => _call(
    () => _dio.put<dynamic>('/me/plantao', data: {'status': status.name}),
    (d) => Me.fromJson(_map(d)),
  );

  @override
  Future<TenantSettings> settings() =>
      _call(() => _dio.get<dynamic>('/configuracoes'), (d) => TenantSettings.fromJson(_map(d)));

  @override
  Future<TenantSettings> setAssistantPaused(bool paused) => _call(
    () => _dio.post<dynamic>('/assistente/pausa', data: {'paused': paused}),
    (d) => TenantSettings.fromJson(_map(d)),
  );

  @override
  Future<TenantSettings> saveHours(BrokerHours hours) => _call(
    () => _dio.put<dynamic>(
      '/configuracoes/horario',
      data: {'broker_hours': brokerHoursToJson(hours)},
    ),
    (d) => TenantSettings.fromJson(_map(d)),
  );

  // --- tempo real

  @override
  Stream<AppEvent> events() {
    late StreamController<AppEvent> controller;
    var active = true;
    CancelToken? cancel;

    Future<void> loop() async {
      var attempt = 0;
      while (active) {
        cancel = CancelToken();
        try {
          final res = await _dio.get<ResponseBody>(
            '/stream',
            options: Options(
              responseType: ResponseType.stream,
              receiveTimeout: Duration.zero,
              headers: {'Accept': 'text/event-stream', 'Cache-Control': 'no-cache'},
            ),
            cancelToken: cancel,
          );
          attempt = 0;
          controller.add(const AppEvent(AppEvent.linkUp, {}));
          await for (final ev
              in res.data!.stream
                  .cast<List<int>>()
                  .transform(utf8.decoder)
                  .transform(const SseParser())) {
            if (!active) break;
            final data = ev.data.isEmpty ? <String, dynamic>{} : jsonDecode(ev.data);
            controller.add(AppEvent(ev.event, data as Map<String, dynamic>));
          }
        } catch (e) {
          if (!active) break;
          final ex = toApiException(e);
          if (ex.isAuth && tokens.access == null) break;
          AppLog.event('stream_reconectando', {'tentativa': attempt});
        }
        if (!active) break;
        controller.add(const AppEvent(AppEvent.linkDown, {}));
        attempt++;
        await Future<void>.delayed(Duration(seconds: min(30, 1 << min(attempt, 5))));
      }
    }

    controller = StreamController<AppEvent>.broadcast(
      onListen: () {
        active = true;
        unawaited(loop());
      },
      onCancel: () {
        active = false;
        cancel?.cancel();
      },
    );
    return controller.stream;
  }
}
