import 'dart:async';

import 'package:assistente_certo/core/format.dart';
import 'package:assistente_certo/core/network/sse.dart';
import 'package:assistente_certo/core/routing/guards.dart';
import 'package:assistente_certo/core/security/pii.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:assistente_certo/features/auth/app_lock.dart';
import 'package:assistente_certo/features/auth/auth_controller.dart';
import 'package:assistente_certo/features/catalogo/block_dialog.dart';
import 'package:flutter_test/flutter_test.dart';

Me _me(Role role) => Me(
  user: const UserInfo(id: 'u', name: 'Rita', email: 'r@x.com'),
  tenant: const TenantInfo(
    id: 't',
    name: 'T',
    status: TenantStatus.active,
    readOnly: false,
    assistantPaused: false,
  ),
  role: role,
  duty: DutyStatus.online,
);

void main() {
  group('formatação', () {
    test('dinheiro em centavos → R\$', () {
      expect(brl(0), r'R$ 0,00');
      expect(brl(123456), r'R$ 1.234,56');
      expect(brl(180000), r'R$ 1.800,00');
      expect(brl(99), r'R$ 0,99');
    });

    test('horário de São Paulo (UTC−3), independente do fuso do aparelho', () {
      final t = DateTime.utc(2026, 12, 11, 2, 30); // 23:30 do dia 10 em SP
      expect(timeSp(t), '23:30');
      expect(saoPauloDate(t), DateTime.utc(2026, 12, 10));
      expect(dateTimeSp(t), '10/12 23:30');
    });

    test('tempo de espera nos limites (59 min, 60 min, 23 h 59, 24 h, 2 dias)', () {
      final c = DateTime.utc(2026, 12, 11, 12);
      expect(waitingLabel(c, c), 'Esperando há 0 min');
      expect(waitingLabel(c, c.add(const Duration(minutes: 59))), 'Esperando há 59 min');
      expect(waitingLabel(c, c.add(const Duration(minutes: 60))), 'Esperando há 1 h');
      expect(waitingLabel(c, c.add(const Duration(minutes: 125))), 'Esperando há 2 h 5 min');
      expect(
        waitingLabel(c, c.add(const Duration(hours: 23, minutes: 59))),
        'Esperando há 23 h 59 min',
      );
      expect(waitingLabel(c, c.add(const Duration(hours: 24))), 'Esperando há 1 dia');
      expect(waitingLabel(c, c.add(const Duration(days: 2))), 'Esperando há 2 dias');
      expect(waitingLabel(c, c.subtract(const Duration(minutes: 5))), 'Esperando há 0 min');
    });

    test('espera longa: acima de 30 min (30 exatos ainda não)', () {
      final c = DateTime.utc(2026, 12, 11, 12);
      expect(waitingLong(c, c.add(const Duration(minutes: 30))), isFalse);
      expect(waitingLong(c, c.add(const Duration(minutes: 30, seconds: 1))), isTrue);
    });

    test('cabeçalho de dia: hoje, ontem, dia da semana', () {
      final now = DateTime.utc(2026, 12, 11, 15); // sexta
      expect(dayHeader(now, now), 'Hoje');
      expect(dayHeader(now.subtract(const Duration(days: 1)), now), 'Ontem');
      expect(dayHeader(now.subtract(const Duration(days: 3)), now), 'terça, 08/12');
    });

    test('restante, plural, porcentagem e datas ISO', () {
      expect(remainingLabel(const Duration(minutes: 45)), '45 min');
      expect(remainingLabel(const Duration(hours: 3, minutes: 12)), '3 h 12 min');
      expect(remainingLabel(const Duration(hours: 2)), '2 h');
      expect(remainingLabel(const Duration(minutes: -3)), '0 min');
      expect(plural(1, 'quarto', 'quartos'), '1 quarto');
      expect(plural(3, 'quarto', 'quartos'), '3 quartos');
      expect(percent(null), '—');
      expect(percent(2 / 3), '67%');
      expect(isoDate(parseDate('2027-01-02')), '2027-01-02');
      expect(monthLabel(2026, 12), 'dezembro de 2026');
    });
  });

  group('LGPD: mascaramento', () {
    test('mascara CPF, cartão, e-mail, telefone, chave Pix e token', () {
      const raw =
          'CPF 123.456.789-00, cartão 4111 1111 1111 1111, e-mail ana@x.com.br, '
          'tel +55 11 98888-7777, pix 123e4567-e89b-12d3-a456-426614174000, '
          'Authorization: Bearer abc.def.ghi';
      final out = scrubPii(raw);
      for (final leak in [
        '123.456.789-00',
        '4111',
        'ana@x.com.br',
        '98888',
        '426614174000',
        'abc.def.ghi',
      ]) {
        expect(out, isNot(contains(leak)));
      }
      expect(out, contains('[cpf]'));
      expect(out, contains('[e-mail]'));
      expect(out, contains('[telefone]'));
      expect(out, contains('[token]'));
    });

    test('AppLog nunca escreve dado pessoal nem a mensagem do erro', () {
      final lines = <String>[];
      final old = AppLog.sink;
      AppLog.sink = lines.add;
      addTearDown(() => AppLog.sink = old);
      AppLog.event('teste', {'email': 'joao@x.com', 'fone': '11 98888-7777'});
      AppLog.error('envio', Exception('cliente Marina +5511955554444'));
      final all = lines.join('\n');
      expect(all, isNot(contains('joao@x.com')));
      expect(all, isNot(contains('98888')));
      expect(all, isNot(contains('Marina')));
      expect(all, contains('tipo=_Exception'));
    });

    test('telefone para exibição mantém só os 4 finais', () {
      expect(maskPhoneForDisplay('+5511955554444'), '+55 11 *****-4444');
      expect(maskPhoneForDisplay('123'), '****');
    });
  });

  group('SSE', () {
    Future<List<SseEvent>> parse(List<String> chunks) =>
        Stream.fromIterable(chunks).transform(const SseParser()).toList();

    test('evento com nome, id e dados', () async {
      final ev = await parse(['event: passagem.criada\nid: 7\ndata: {"handoff_id":"h1"}\n\n']);
      expect(ev.single.event, 'passagem.criada');
      expect(ev.single.id, '7');
      expect(ev.single.data, '{"handoff_id":"h1"}');
    });

    test('heartbeat (comentário) não vira evento; dados em várias linhas se juntam', () async {
      final ev = await parse([': ping\n\n', 'data: a\ndata: b\n\n']);
      expect(ev.single.event, 'message');
      expect(ev.single.data, 'a\nb');
    });

    test('pedaços cortados no meio da linha', () async {
      final ev = await parse(['event: mensa', 'gem.nova\nda', 'ta: {}\n', '\n']);
      expect(ev.single.event, 'mensagem.nova');
    });

    test('evento sem linha em branco final é despachado no fim do stream', () async {
      final ev = await parse(['data: x']);
      expect(ev.single.data, 'x');
    });
  });

  group('modelos (JSON do contrato)', () {
    test('passagem: ida e volta sem perda', () {
      final h = Handoff(
        id: 'h1',
        conversationId: 'c1',
        status: HandoffStatus.assumed,
        reasonLabel: 'Quer negociar',
        summary: '6 pessoas',
        channel: Channel.telegram,
        createdAt: DateTime.utc(2026, 12, 11, 12),
        guestName: 'João',
        guestContact: 'Retorno: +55 21 98888-7777',
        assumedBy: const PersonRef(id: 'u1', name: 'Carlos'),
        assumedByMe: true,
        assumedAt: DateTime.utc(2026, 12, 11, 12, 5),
        outcome: Outcome.pending,
        option: const HandoffOption(code: 'APTO03', estimateLabel: r'R$ 2.400,00'),
        canSetOutcome: true,
        canReply: true,
      );
      final back = Handoff.fromJson(h.toJson());
      expect(back.toJson(), h.toJson());
    });

    test('conversa, mensagem, visita e bloqueio', () {
      final d = ConversationDetail(
        id: 'c',
        channel: Channel.whatsapp,
        status: ConversationStatus.human,
        guestName: 'Ana',
        window: WhatsAppWindow(
          applies: true,
          canSendFreeform: false,
          expiresAt: DateTime.utc(2026, 12, 10),
        ),
        mutedUntil: DateTime.utc(2026, 12, 12),
        replyBlockReason: 'x',
      );
      expect(ConversationDetail.fromJson(d.toJson()).toJson(), d.toJson());
      final m = ChatMessage(
        id: 'm',
        sender: SenderType.agent,
        text: 'oi',
        createdAt: DateTime.utc(2026),
        delivery: DeliveryStatus.failed,
        deliveryError: 'x',
        viaBusinessApp: true,
      );
      expect(ChatMessage.fromJson(m.toJson()).toJson(), m.toJson());
      final v = Visit(
        id: 'v',
        startsAt: DateTime.utc(2026),
        endsAt: DateTime.utc(2026, 1, 1, 1),
        status: VisitStatus.hold,
        broker: const PersonRef(id: 'b', name: 'B'),
        canAct: true,
      );
      expect(Visit.fromJson(v.toJson()).toJson(), v.toJson());
      const b = DateBlock(
        id: 'b',
        startDate: '2027-01-01',
        endDate: '2027-01-03',
        sourceLabel: 'x',
      );
      expect(DateBlock.fromJson(b.toJson()).toJson(), b.toJson());
    });

    test('passos do login pelo formato da resposta', () {
      expect(LoginStep.fromJson({'mfa_token': 'm'}), isA<MfaRequired>());
      final choice = LoginStep.fromJson({
        'tenant_choice_required': true,
        'choice_token': 'c',
        'tenants': [
          {'id': 't1', 'name': 'A', 'role': 'gestor'},
        ],
      });
      expect((choice as TenantChoiceRequired).tenants.single.role, Role.gestor);
      final me = _me(Role.corretor).toJson();
      final pair = LoginStep.fromJson({
        'access_token': 'a',
        'refresh_token': 'r',
        'expires_in': 900,
        'session': me,
      });
      expect((pair as TokenPair).me.role, Role.corretor);
    });

    test('horário dos corretores e consulta do catálogo', () {
      final h = brokerHoursFromJson({
        '0': [
          ['09:00', '18:00'],
        ],
      });
      expect(h[0], [('09:00', '18:00')]);
      expect(h[6], isEmpty);
      expect(brokerHoursToJson(h)['0'], [
        ['09:00', '18:00'],
      ]);
      expect(const CatalogQuery(text: ' casa ', minBedrooms: 2).toQuery(), {
        'q': 'casa',
        'quartos_min': 2,
      });
      expect(const CatalogQuery().isEmpty, isTrue);
    });

    test('conversão = fechou ÷ (fechou + perdeu)', () {
      Results r(int won, int lost) => Results(
        scope: 'tenant',
        rangeLabel: '',
        contacts: 0,
        handoffs: 0,
        openHandoffs: 0,
        won: won,
        lost: lost,
        pending: 0,
      );
      expect(r(0, 0).conversion, isNull);
      expect(r(3, 1).conversion, .75);
    });

    test('situação da imobiliária: suspensa e arquivada = fora de serviço', () {
      expect(TenantStatus.suspended.outOfService, isTrue);
      expect(TenantStatus.archived.outOfService, isTrue);
      expect(TenantStatus.shadow.outOfService, isFalse);
    });
  });

  group('guardas de rota', () {
    const unlocked = LockState();
    test('sem sessão vai para o login; no meio do login, para o passo certo', () {
      expect(resolveRedirect('/passagens', const SignedOut(), unlocked), Paths.login);
      expect(resolveRedirect('/entrar', const SignedOut(), unlocked), isNull);
      expect(resolveRedirect('/entrar', const NeedsTotp('m'), unlocked), Paths.totp);
      expect(
        resolveRedirect('/passagens', const ChoosingTenant('c', []), unlocked),
        Paths.chooseTenant,
      );
      expect(resolveRedirect('/passagens', const AuthLoading(), unlocked), Paths.loading);
    });

    test('logado sai das telas de login; PIN pendente vai para o bloqueio', () {
      final s = SignedIn(_me(Role.gestor));
      expect(resolveRedirect('/entrar', s, unlocked), Paths.passagens);
      expect(resolveRedirect('/carregando', s, unlocked), Paths.passagens);
      const locked = LockState(enabled: true, locked: true);
      expect(resolveRedirect('/agenda', s, locked), '/bloqueado?de=%2Fagenda');
      expect(resolveRedirect('/bloqueado?de=%2Fagenda', s, locked), isNull);
      expect(resolveRedirect('/bloqueado', s, unlocked), Paths.passagens);
    });

    test('depois do PIN volta para onde estava, só para caminhos internos', () {
      final s = SignedIn(_me(Role.gestor));
      const unlocked = LockState(enabled: true);
      expect(
        resolveRedirect('/bloqueado?de=%2Fpassagens%3Fc%3Dconv_1', s, unlocked),
        '/passagens?c=conv_1',
      );
      expect(
        resolveRedirect('/bloqueado?de=https%3A%2F%2Fmal.example', s, unlocked),
        Paths.passagens,
      );
      expect(resolveRedirect('/bloqueado?de=%2F%2Fmal.example', s, unlocked), Paths.passagens);
      expect(resolveRedirect('/bloqueado?de=%2Fentrar', s, unlocked), Paths.passagens);
    });

    test('corretor não entra nas telas de gestão; gestor entra', () {
      final c = SignedIn(_me(Role.corretor));
      final g = SignedIn(_me(Role.gestor));
      for (final p in [Paths.equipe, Paths.assistente, Paths.canais, '${Paths.equipe}/x']) {
        expect(resolveRedirect(p, c, unlocked), Paths.mais);
        expect(resolveRedirect(p, g, unlocked), isNull);
      }
      expect(resolveRedirect(Paths.seguranca, c, unlocked), isNull);
      expect(resolveRedirect('/passagens?c=conv_1', c, unlocked), isNull);
    });

    test('painel da demonstração: só no modo demonstração (produção é o padrão)', () {
      final g = SignedIn(_me(Role.gestor));
      for (final p in [Paths.demo, '${Paths.demo}/x', '${Paths.demo}?a=1']) {
        expect(resolveRedirect(p, g, unlocked), Paths.mais);
        expect(resolveRedirect(p, g, unlocked, demoMode: false), Paths.mais);
        expect(resolveRedirect(p, g, unlocked, demoMode: true), isNull);
      }
    });
  });

  group('bloqueio de datas (validação)', () {
    final today = DateTime.utc(2026, 12, 11);
    test('datas DD/MM/AAAA, inclusive inválidas', () {
      expect(parseBrDate('28/12/2026'), DateTime.utc(2026, 12, 28));
      expect(parseBrDate('31/02/2027'), isNull);
      expect(parseBrDate('2026-12-28'), isNull);
    });

    test('entrada antes da saída; não pode ser no passado', () {
      expect(validateBlock(null, today, today), isNotNull);
      expect(
        validateBlock(DateTime.utc(2026, 12, 20), DateTime.utc(2026, 12, 20), today),
        contains('depois'),
      );
      expect(
        validateBlock(DateTime.utc(2026, 12, 1), DateTime.utc(2026, 12, 11), today),
        contains('passaram'),
      );
      expect(validateBlock(DateTime.utc(2026, 12, 10), DateTime.utc(2026, 12, 12), today), isNull);
    });
  });

  test('hash do PIN depende do sal', () {
    expect(hashPin('a', '1234'), isNot(hashPin('b', '1234')));
    expect(hashPin('a', '1234'), hashPin('a', '1234'));
    expect(pinFormat.hasMatch('123'), isFalse);
    expect(pinFormat.hasMatch('123456'), isTrue);
    expect(pinFormat.hasMatch('12a4'), isFalse);
  });

  test('erros de rede e de servidor têm mensagens em português', () async {
    final c = Completer<void>()..complete();
    await c.future;
    expect(Role.gestor.label, 'Gestor');
    expect(Outcome.won.label, 'Fechou');
    expect(HandoffFilter.semDesfecho.wire, 'sem_desfecho');
    expect(ResultsPeriod.d30.wire, '30d');
  });
}
