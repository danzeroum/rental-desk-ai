/// Regras do contrato exercitadas no servidor de demonstração: são as mesmas que o backend
/// real precisa cumprir (ver `mobile/docs/contrato-api.md`, critérios da Fase 0).
library;

import 'package:assistente_certo/core/errors.dart';
import 'package:assistente_certo/data/demo/demo_seed.dart';
import 'package:assistente_certo/data/demo/demo_server.dart';
import 'package:assistente_certo/data/models.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers.dart';

TypeMatcher<ApiException> apiError(String code, [int? status]) => isA<ApiException>()
    .having((e) => e.code, 'code', code)
    .having((e) => e.status, 'status', status ?? anything);

late TestClock clock;
late DemoServer s;

TokenPair signIn(String email, {String? tenant}) {
  final mfa = s.login(email, demoPassword) as MfaRequired;
  final step = s.verifyTotp(mfa.mfaToken, demoTotpCode);
  if (step is TokenPair) return step;
  final choice = step as TenantChoiceRequired;
  return s.chooseTenant(choice.choiceToken, tenant ?? choice.tenants.first.id);
}

String handoffOf(String conversationId) =>
    s.handoffs.values.firstWhere((h) => h.conversationId == conversationId).id;

void main() {
  setUp(() {
    clock = TestClock();
    s = DemoServer(clock: clock.call);
  });

  group('login (senha + TOTP obrigatório)', () {
    test('senha errada → 401 INVALID_CREDENTIALS', () {
      expect(
        () => s.login(gestor, 'errada'),
        throwsA(apiError(ErrorCodes.invalidCredentials, 401)),
      );
    });

    test('e-mail desconhecido tem a mesma resposta (não revela contas)', () {
      expect(
        () => s.login('ninguem@x.com', demoPassword),
        throwsA(apiError(ErrorCodes.invalidCredentials, 401)),
      );
    });

    test('5 erros seguidos bloqueiam a conta (423), mesmo com a senha certa depois', () {
      for (var i = 0; i < maxFailedLogins; i++) {
        expect(() => s.login(gestor, 'x'), throwsA(isA<ApiException>()));
      }
      expect(() => s.login(gestor, demoPassword), throwsA(apiError(ErrorCodes.accountLocked, 423)));
    });

    test('e-mail com maiúsculas e espaços funciona', () {
      expect(s.login('  RITA@demo.assistentecerto.com.br ', demoPassword), isA<MfaRequired>());
    });

    test('operador global não entra no app (403)', () {
      expect(
        () => s.login(operador, demoPassword),
        throwsA(apiError(ErrorCodes.operatorNotAllowed, 403)),
      );
    });

    test('senha certa ainda não dá token: exige o código', () {
      expect(s.login(gestor, demoPassword), isA<MfaRequired>());
    });

    test('código errado → 401 INVALID_TOTP; o mesmo desafio aceita o certo depois', () {
      final mfa = s.login(gestor, demoPassword) as MfaRequired;
      expect(() => s.verifyTotp(mfa.mfaToken, '000000'), throwsA(apiError(ErrorCodes.invalidTotp)));
      expect(s.verifyTotp(mfa.mfaToken, demoTotpCode), isA<TokenPair>());
    });

    test('desafio vence em 5 min (exatos 5 min ainda vale; 5 min e 1 s não)', () {
      final a = s.login(gestor, demoPassword) as MfaRequired;
      clock.advance(mfaTtl);
      expect(s.verifyTotp(a.mfaToken, demoTotpCode), isA<TokenPair>());
      final b = s.login(gestor, demoPassword) as MfaRequired;
      clock.advance(mfaTtl + const Duration(seconds: 1));
      expect(
        () => s.verifyTotp(b.mfaToken, demoTotpCode),
        throwsA(apiError(ErrorCodes.mfaExpired)),
      );
    });

    test('desafio só vale uma vez', () {
      final mfa = s.login(gestor, demoPassword) as MfaRequired;
      s.verifyTotp(mfa.mfaToken, demoTotpCode);
      expect(
        () => s.verifyTotp(mfa.mfaToken, demoTotpCode),
        throwsA(apiError(ErrorCodes.mfaExpired)),
      );
    });

    test('conta em duas imobiliárias escolhe uma; papel vem do vínculo', () {
      final mfa = s.login(duasImobiliarias, demoPassword) as MfaRequired;
      final step = s.verifyTotp(mfa.mfaToken, demoTotpCode) as TenantChoiceRequired;
      expect(
        step.tenants.map((t) => t.name),
        containsAll(['Imobiliária Demo Riviera', 'Imobiliária Maré Alta']),
      );
      final pair = s.chooseTenant(step.choiceToken, tenantMare);
      expect(pair.me.tenant.id, tenantMare);
      expect(pair.me.role, Role.gestor);
    });

    test('não escolhe imobiliária da qual não faz parte', () {
      final mfa = s.login(duasImobiliarias, demoPassword) as MfaRequired;
      final step = s.verifyTotp(mfa.mfaToken, demoTotpCode) as TenantChoiceRequired;
      expect(
        () => s.chooseTenant(step.choiceToken, 'ten_outra'),
        throwsA(apiError(ErrorCodes.forbidden, 403)),
      );
    });
  });

  group('tokens (access 15 min, refresh rotativo)', () {
    test('access vence em 15 min: 401 UNAUTHENTICATED', () {
      final p = signIn(gestor);
      clock.advance(accessTtl);
      expect(s.me(p.accessToken).role, Role.gestor);
      clock.advance(const Duration(seconds: 1));
      expect(() => s.me(p.accessToken), throwsA(apiError(ErrorCodes.unauthenticated, 401)));
    });

    test('refresh gira: o novo par funciona e o antigo refresh não serve mais', () {
      final p1 = signIn(gestor);
      final p2 = s.refresh(p1.refreshToken);
      expect(p2.refreshToken, isNot(p1.refreshToken));
      expect(s.me(p2.accessToken).user.email, gestor);
    });

    test('reuso de refresh já girado revoga a família inteira (replay)', () {
      final p1 = signIn(gestor);
      final p2 = s.refresh(p1.refreshToken);
      expect(() => s.refresh(p1.refreshToken), throwsA(apiError(ErrorCodes.refreshReused, 401)));
      expect(() => s.me(p2.accessToken), throwsA(apiError(ErrorCodes.sessionRevoked, 401)));
      expect(() => s.refresh(p2.refreshToken), throwsA(apiError(ErrorCodes.sessionRevoked, 401)));
    });

    test('replay de uma família não derruba outro aparelho da mesma pessoa', () {
      final celular = signIn(gestor);
      final mac = signIn(gestor);
      s.refresh(celular.refreshToken);
      expect(() => s.refresh(celular.refreshToken), throwsA(isA<ApiException>()));
      expect(s.me(mac.accessToken).user.email, gestor);
    });

    test('refresh vence em 30 dias', () {
      final p = signIn(gestor);
      clock.advance(refreshTtl + const Duration(seconds: 1));
      expect(() => s.refresh(p.refreshToken), throwsA(apiError(ErrorCodes.refreshInvalid, 401)));
    });

    test('logout revoga a família', () {
      final p = signIn(gestor);
      s.logout(p.accessToken, p.refreshToken);
      expect(() => s.refresh(p.refreshToken), throwsA(apiError(ErrorCodes.sessionRevoked)));
    });

    test('sem token → 401', () {
      expect(() => s.me(null), throwsA(apiError(ErrorCodes.unauthenticated, 401)));
    });
  });

  group('isolamento entre imobiliárias (como o RLS)', () {
    test('gestor da Maré Alta não lê conversa da Riviera (404, sem vazar existência)', () {
      final mare = signIn(suspensa);
      expect(
        () => s.conversation(mare.accessToken, 'conv_marina'),
        throwsA(apiError(ErrorCodes.notFound, 404)),
      );
      expect(
        () => s.messages(mare.accessToken, 'conv_marina'),
        throwsA(apiError(ErrorCodes.notFound, 404)),
      );
    });

    test('lista de passagens só traz as da própria imobiliária', () {
      final mare = signIn(suspensa);
      final page = s.listHandoffs(mare.accessToken, HandoffFilter.todas);
      expect(page.items.map((h) => h.conversationId), ['conv_mare']);
    });

    test('não assume nem responde passagem de outra imobiliária', () {
      final ana = signIn(duasImobiliarias, tenant: tenantMare);
      expect(
        () => s.assume(ana.accessToken, handoffOf('conv_marina')),
        throwsA(isA<ApiException>()),
      );
      expect(
        () => s.sendText(ana.accessToken, 'conv_paula', 'oi', 'c1'),
        throwsA(isA<ApiException>()),
      );
    });

    test('catálogo, agenda e equipe também isolados', () {
      final mare = signIn(suspensa);
      expect(s.search(mare.accessToken, const CatalogQuery()).items.map((p) => p.code), ['MARE01']);
      expect(() => s.property(mare.accessToken, 'CASA06'), throwsA(apiError(ErrorCodes.notFound)));
      expect(s.team(mare.accessToken).map((m) => m.email), isNot(contains(gestor)));
    });

    test('stream de eventos não entrega eventos de outra imobiliária', () async {
      final mare = signIn(suspensa);
      final events = <AppEvent>[];
      final sub = s.events(mare.accessToken).listen(events.add);
      s.simulateNewHandoff(tenantRiviera);
      await Future<void>.delayed(Duration.zero);
      expect(events, isEmpty);
      await sub.cancel();
    });
  });

  group('papéis: gestor × corretor', () {
    test('corretor recebe 403 nas rotas de gestor', () {
      final c = signIn(corretor).accessToken;
      final h = handoffOf('conv_paula');
      for (final call in <void Function()>[
        () => s.reassign(c, h, 'usr_juliana'),
        () => s.team(c),
        () => s.settings(c),
        () => s.setPaused(c, true),
        () => s.saveHours(c, const {}),
        () => s.invite(c, 'X', 'x@x.com', Role.corretor),
        () => s.revokeSessions(c, 'usr_juliana'),
        () => s.removeMember(c, 'usr_juliana'),
        () => s.setMemberDuty(c, 'usr_juliana', DutyStatus.online),
        () => s.createBlock(c, 'CASA06', '2027-03-01', '2027-03-03', null),
        () => s.confirmDates(c),
      ]) {
        expect(call, throwsA(apiError(ErrorCodes.forbidden, 403)));
      }
    });

    test('corretor vê a fila aberta e as próprias, não as assumidas por outros', () {
      final page = s.listHandoffs(signIn(corretor).accessToken, HandoffFilter.todas);
      final convs = page.items.map((h) => h.conversationId).toSet();
      expect(convs, containsAll(['conv_marina', 'conv_joao', 'conv_paula', 'conv_bia']));
      expect(convs, isNot(contains('conv_rafael'))); // da Rita
      expect(convs, isNot(contains('conv_lucas'))); // da Juliana
    });

    test('gestor vê todas', () {
      final page = s.listHandoffs(signIn(gestor).accessToken, HandoffFilter.todas);
      expect(page.items, hasLength(7));
    });

    test('contato do cliente só para o gestor ou quem assumiu', () {
      final c = signIn(corretor).accessToken;
      final aberta = s
          .listHandoffs(c, HandoffFilter.abertas)
          .items
          .firstWhere((h) => h.conversationId == 'conv_marina');
      expect(aberta.guestContact, isNull);
      final minha = s.conversation(c, 'conv_paula');
      expect(minha.guestContact, isNotNull);
      final g = s
          .listHandoffs(signIn(gestor).accessToken, HandoffFilter.abertas)
          .items
          .firstWhere((h) => h.conversationId == 'conv_marina');
      expect(g.guestContact, '+55 11 95555-4444');
    });

    test('corretor não abre conversa assumida por outra pessoa (403)', () {
      expect(
        () => s.conversation(signIn(corretor).accessToken, 'conv_rafael'),
        throwsA(apiError(ErrorCodes.forbidden, 403)),
      );
    });

    test('desfecho: corretor só no que assumiu; gestor em qualquer um', () {
      final c = signIn(corretor).accessToken;
      final g = signIn(gestor).accessToken;
      final rafael = handoffOf('conv_rafael');
      expect(() => s.setOutcome(c, rafael, Outcome.won, null), throwsA(isA<ApiException>()));
      expect(s.setOutcome(g, rafael, Outcome.won, 'ok').outcome, Outcome.won);
      expect(
        s.setOutcome(c, handoffOf('conv_paula'), Outcome.pending, null).outcome,
        Outcome.pending,
      );
    });

    test('desfecho exige passagem assumida (409)', () {
      expect(
        () => s.setOutcome(signIn(gestor).accessToken, handoffOf('conv_marina'), Outcome.won, null),
        throwsA(apiError(ErrorCodes.handoffNotAssumed, 409)),
      );
    });

    test('Fechou/Perdeu encerram; Pendente mantém assumida (sai de "sem desfecho")', () {
      final g = signIn(gestor).accessToken;
      final h = s.setOutcome(g, handoffOf('conv_paula'), Outcome.pending, null);
      expect(h.status, HandoffStatus.assumed);
      expect(
        s.listHandoffs(g, HandoffFilter.semDesfecho).items.map((x) => x.id),
        isNot(contains(h.id)),
      );
      expect(s.setOutcome(g, h.id, Outcome.lost, null).status, HandoffStatus.closed);
    });

    test('gestor reatribui para alguém ativo; convite pendente não pode', () {
      final g = signIn(gestor).accessToken;
      final h = s.reassign(g, handoffOf('conv_marina'), 'usr_juliana');
      expect(h.assumedBy?.name, 'Juliana Lima');
      final invited = s.invite(g, 'Nova', 'nova@x.com', Role.corretor);
      expect(() => s.reassign(g, h.id, invited.id), throwsA(apiError(ErrorCodes.validation, 422)));
    });

    test('corretor confirma só as próprias visitas', () {
      final c = signIn(corretor).accessToken;
      final daJuliana = s.visits.values.firstWhere((v) => v.brokerId == 'usr_juliana');
      final doCarlos = s.visits.values.firstWhere((v) => v.brokerId == 'usr_carlos');
      expect(() => s.confirmVisit(c, daJuliana.id), throwsA(apiError(ErrorCodes.forbidden, 403)));
      expect(s.confirmVisit(c, doCarlos.id).status, VisitStatus.confirmed);
      expect(() => s.confirmVisit(c, doCarlos.id), throwsA(apiError(ErrorCodes.conflict, 409)));
    });

    test('agenda: corretor sempre vê só as próprias, mesmo pedindo todas', () {
      final list = s.listVisits(signIn(corretor).accessToken, VisitPeriod.semana, mineOnly: false);
      expect(list.every((v) => v.broker.id == 'usr_carlos'), isTrue);
      final all = s.listVisits(signIn(gestor).accessToken, VisitPeriod.semana, mineOnly: false);
      expect(all.map((v) => v.broker.id).toSet(), containsAll(['usr_carlos', 'usr_juliana']));
    });

    test('agenda "hoje" respeita o dia de São Paulo', () {
      final hoje = s.listVisits(signIn(gestor).accessToken, VisitPeriod.hoje, mineOnly: false);
      expect(hoje.map((v) => v.propertyCode), ['APTO09', 'APTO03']);
    });

    test('resultados: gestor = imobiliária + ranking; corretor = só os seus', () {
      final g = s.results(signIn(gestor).accessToken, ResultsPeriod.d7);
      expect(g.scope, 'tenant');
      expect(g.team, isNotEmpty);
      final c = s.results(signIn(corretor).accessToken, ResultsPeriod.d7);
      expect(c.scope, 'me');
      expect(c.team, isEmpty);
      expect(c.lost, 1); // Bia
    });

    test('disponibilidade: corretor consulta mas não bloqueia nem remove', () {
      final a = s.availability(signIn(corretor).accessToken, 'APTO03', '2026-12');
      expect(a.canBlock, isFalse);
      expect(a.blocks.every((b) => !b.canRemove), isTrue);
    });
  });

  group('assumir (atômico)', () {
    test('o segundo a assumir recebe 409 com o nome de quem pegou', () {
      final carlos = signIn(corretor).accessToken;
      final juliana = signIn(corretora2).accessToken;
      final h = handoffOf('conv_marina');
      s.assume(carlos, h);
      expect(
        () => s.assume(juliana, h),
        throwsA(
          apiError(
            ErrorCodes.handoffAlreadyAssumed,
            409,
          ).having((e) => e.message, 'message', contains('Carlos')),
        ),
      );
    });

    test('assumir de novo a própria é idempotente', () {
      final c = signIn(corretor).accessToken;
      final h = handoffOf('conv_marina');
      s.assume(c, h);
      expect(s.assume(c, h).assumedByMe, isTrue);
    });

    test('assumir silencia o assistente pelo prazo da imobiliária e grava trilha', () {
      final c = signIn(corretor).accessToken;
      s.assume(c, handoffOf('conv_marina'));
      final d = s.conversation(c, 'conv_marina');
      expect(d.status, ConversationStatus.human);
      expect(d.mutedUntil, clock.now.add(const Duration(minutes: 1440)));
      expect(s.audit.last['event'], 'handoff_assumed');
    });
  });

  group('envio pela conversa', () {
    test('responder exige passagem assumida (409)', () {
      expect(
        () => s.sendText(signIn(gestor).accessToken, 'conv_marina', 'oi', 'c1'),
        throwsA(apiError(ErrorCodes.handoffNotAssumed, 409)),
      );
    });

    test('corretor não responde conversa de outro (403); gestor responde qualquer assumida', () {
      expect(
        () => s.sendText(signIn(corretora2).accessToken, 'conv_paula', 'oi', 'c1'),
        throwsA(isA<ApiException>()),
      );
      final g = signIn(gestor).accessToken;
      s.assume(signIn(corretor).accessToken, handoffOf('conv_marina'));
      expect(s.sendText(g, 'conv_marina', 'Oi Marina!', 'c2').sender, SenderType.agent);
    });

    test(
      'WhatsApp: 24 h exatas ainda é texto livre; 24 h e 1 min → 422 WHATSAPP_WINDOW_EXPIRED',
      () {
        final c = signIn(corretor).accessToken;
        s.assume(c, handoffOf('conv_marina'));
        final last = s.conversations['conv_marina']!.lastInboundAt!;
        clock.now = last.add(whatsappWindow).subtract(const Duration(seconds: 1));
        final c2 = signIn(corretor).accessToken;
        expect(s.sendText(c2, 'conv_marina', 'ainda dá', 'a').delivery, DeliveryStatus.sent);
        clock.now = last.add(whatsappWindow + const Duration(minutes: 1));
        final c3 = signIn(corretor).accessToken;
        expect(s.conversation(c3, 'conv_marina').window.canSendFreeform, isFalse);
        expect(
          () => s.sendText(c3, 'conv_marina', 'tarde', 'b'),
          throwsA(apiError(ErrorCodes.whatsappWindowExpired, 422)),
        );
      },
    );

    test('janela vencida aceita template aprovado; resposta do cliente reabre a janela', () {
      final c = signIn(corretor).accessToken;
      expect(s.conversation(c, 'conv_paula').window.canSendFreeform, isFalse);
      final tpl = s.templates(c, 'conv_paula').first;
      final m = s.sendTemplate(c, 'conv_paula', tpl.name);
      expect(m.kind, 'template');
      expect(
        () => s.sendTemplate(c, 'conv_paula', 'inventado'),
        throwsA(apiError(ErrorCodes.validation, 422)),
      );
      s.simulateGuestMessage('conv_paula', 'Oi, pode falar');
      expect(s.conversation(c, 'conv_paula').window.canSendFreeform, isTrue);
      expect(s.sendText(c, 'conv_paula', 'Que bom!', 'z').text, 'Que bom!');
    });

    test('Telegram e chat do site não têm janela de 24 h', () {
      final g = signIn(gestor).accessToken;
      final d = s.conversation(g, 'conv_rafael');
      expect(d.window.applies, isFalse);
      clock.advance(const Duration(days: 3));
      final g2 = signIn(gestor).accessToken;
      expect(s.sendText(g2, 'conv_rafael', 'Oi Rafael', 'x').text, 'Oi Rafael');
    });

    test('falha no canal fica registrada na mensagem (rastreável), sem exceção', () {
      final m = s.sendText(signIn(corretor).accessToken, 'conv_pedro', 'Oi Pedro', 'p1');
      expect(m.delivery, DeliveryStatus.failed);
      expect(m.deliveryError, contains('bloqueou'));
      expect(s.audit.last['delivery'], 'failed');
    });

    test('mesmo client_id não duplica (rede instável)', () {
      final c = signIn(corretor).accessToken;
      final a = s.sendText(c, 'conv_pedro', 'x', 'same');
      clock.advance(const Duration(seconds: 1));
      final b = s.sendText(c, 'conv_pedro', 'x', 'same');
      expect(b.id, a.id);
    });

    test('texto vazio e longo demais → 422', () {
      final g = signIn(gestor).accessToken;
      s.assume(g, handoffOf('conv_joao'));
      expect(
        () => s.sendText(g, 'conv_joao', '   ', '1'),
        throwsA(apiError(ErrorCodes.validation)),
      );
      expect(
        () => s.sendText(g, 'conv_joao', 'a' * (maxMessageLength + 1), '2'),
        throwsA(apiError(ErrorCodes.validation)),
      );
      expect(s.sendText(g, 'conv_joao', 'a' * maxMessageLength, '3').text.length, maxMessageLength);
    });

    test('ficha do imóvel sai pelo template, com o aviso de confirmação', () {
      final g = signIn(gestor).accessToken;
      final m = s.sendPropertyCard(g, 'conv_rafael', 'RIVI1087');
      expect(m.kind, 'text'); // como no servidor: a ficha vai ao cliente como texto
      expect(m.text, contains(r'R$ 1.800,00'));
      expect(m.text, contains('sujeitos à confirmação do corretor'));
      expect(
        () => s.sendPropertyCard(g, 'conv_rafael', 'NAOEXISTE'),
        throwsA(apiError(ErrorCodes.notFound)),
      );
    });

    test('PARAR: nada sai para o cliente, nem texto nem ficha (regra do painel)', () {
      final g = signIn(gestor).accessToken;
      s.conversations['conv_rafael']!.optedOut = true;
      expect(
        () => s.sendText(g, 'conv_rafael', 'Oi', 'parar-1'),
        throwsA(apiError(ErrorCodes.conflict, 409)),
      );
      expect(
        () => s.sendPropertyCard(g, 'conv_rafael', 'RIVI1087'),
        throwsA(apiError(ErrorCodes.conflict, 409)),
      );
      final detail = s.conversation(g, 'conv_rafael');
      expect(detail.canReply, isFalse);
      expect(detail.replyBlockReason, contains('PARAR'));
    });

    test('devolver à IA: quem assumiu ou gestor; o assistente volta a atender', () {
      expect(
        () => s.returnToAssistant(signIn(corretora2).accessToken, 'conv_paula'),
        throwsA(isA<ApiException>()),
      );
      final d = s.returnToAssistant(signIn(corretor).accessToken, 'conv_paula');
      expect(d.status, ConversationStatus.assistant);
      expect(d.mutedUntil, isNull);
      expect(s.audit.last['event'], 'assistant_resumed');
    });

    test('imobiliária em implantação/sombra: não envia pelo app (409 TENANT_NOT_ACTIVE)', () {
      final c = signIn(corretor).accessToken;
      s.tenants[tenantRiviera]!.status = TenantStatus.shadow;
      expect(
        () => s.sendText(c, 'conv_paula', 'oi', 'q'),
        throwsA(apiError(ErrorCodes.tenantNotActive, 409)),
      );
      expect(s.conversation(c, 'conv_paula').replyBlockReason, contains('ainda não foi ativado'));
    });
  });

  group('fora de serviço (D097): suspensa ou arquivada', () {
    test('leitura funciona e marca read_only', () {
      final b = signIn(suspensa).accessToken;
      expect(s.me(b).readOnly, isTrue);
      expect(s.listHandoffs(b, HandoffFilter.todas).items, isNotEmpty);
      expect(s.conversation(b, 'conv_mare').canReply, isFalse);
    });

    test('toda mutação → 403 TENANT_OUT_OF_SERVICE', () {
      final b = signIn(suspensa).accessToken;
      final h = handoffOf('conv_mare');
      for (final call in <void Function()>[
        () => s.assume(b, h),
        () => s.setOutcome(b, h, Outcome.won, null),
        () => s.sendText(b, 'conv_mare', 'oi', '1'),
        () => s.returnToAssistant(b, 'conv_mare'),
        () => s.setMyDuty(b, DutyStatus.pausa),
        () => s.setPaused(b, true),
        () => s.createBlock(b, 'MARE01', '2027-01-10', '2027-01-12', null),
      ]) {
        expect(call, throwsA(apiError(ErrorCodes.tenantOutOfService, 403)));
      }
    });

    test('arquivada tem o mesmo isolamento', () {
      s.tenants[tenantMare]!.status = TenantStatus.archived;
      final b = signIn(suspensa).accessToken;
      expect(s.me(b).readOnly, isTrue);
      expect(
        () => s.assume(b, handoffOf('conv_mare')),
        throwsA(apiError(ErrorCodes.tenantOutOfService, 403)),
      );
    });

    test('suspender emite evento para o app recarregar a sessão', () async {
      final g = signIn(gestor).accessToken;
      final got = <String>[];
      final sub = s.events(g).listen((e) => got.add(e.type));
      s.setTenantStatus(tenantRiviera, TenantStatus.suspended);
      await Future<void>.delayed(Duration.zero);
      expect(got, [AppEvent.tenantStatus]);
      expect(s.me(g).readOnly, isTrue);
      await sub.cancel();
    });
  });

  group('equipe e revogação', () {
    test('remover alguém derruba as sessões na hora (próxima requisição)', () {
      final carlos = signIn(corretor);
      s.removeMember(signIn(gestor).accessToken, 'usr_carlos');
      expect(() => s.me(carlos.accessToken), throwsA(apiError(ErrorCodes.sessionRevoked, 401)));
      expect(
        () => s.refresh(carlos.refreshToken),
        throwsA(apiError(ErrorCodes.sessionRevoked, 401)),
      );
    });

    test('encerrar sessões mantém a pessoa na equipe (pode entrar de novo)', () {
      final carlos = signIn(corretor);
      s.revokeSessions(signIn(gestor).accessToken, 'usr_carlos');
      expect(() => s.me(carlos.accessToken), throwsA(apiError(ErrorCodes.sessionRevoked)));
      expect(signIn(corretor).me.user.email, corretor);
    });

    test('revogação apaga os tokens de push da pessoa', () {
      final carlos = signIn(corretor);
      s.registerDevice(carlos.accessToken, 'android', 'tok-carlos');
      s.revokeSessions(signIn(gestor).accessToken, 'usr_carlos');
      expect(s.devices, isNot(contains('tok-carlos')));
      expect(s.audit.last, containsPair('devices', 1));
      expect(s.audit.last.toString(), isNot(contains('tok-carlos'))); // trilha só com a contagem
    });

    test('encerrar sessões numa imobiliária preserva a outra (pessoa em duas)', () {
      final riviera = signIn(DemoAccounts.duasImobiliarias, tenant: tenantRiviera);
      s.registerDevice(riviera.accessToken, 'android', 'tok-ana-riviera');
      final mare = signIn(DemoAccounts.duasImobiliarias, tenant: tenantMare);
      s.registerDevice(mare.accessToken, 'ios', 'tok-ana-mare');
      s.revokeSessions(signIn(gestor).accessToken, 'usr_ana');
      expect(s.devices.keys, ['tok-ana-mare']);
      expect(() => s.me(riviera.accessToken), throwsA(apiError(ErrorCodes.sessionRevoked)));
      expect(s.me(mare.accessToken).tenant.id, tenantMare);
    });

    test('replay sem outra sessão ativa apaga os aparelhos; com outra, preserva', () {
      final old = signIn(corretor);
      final current = signIn(corretor);
      s.registerDevice(current.accessToken, 'android', 'tok-carlos');
      s.refresh(old.refreshToken);
      expect(() => s.refresh(old.refreshToken), throwsA(apiError(ErrorCodes.refreshReused)));
      expect(s.devices, contains('tok-carlos')); // a sessão atual segue viva
      s.logout(current.accessToken, null);
      expect(s.devices, isEmpty); // última sessão encerrada: sem push órfão
    });

    test('replay da única sessão apaga os aparelhos', () {
      final p1 = signIn(corretor);
      s.registerDevice(p1.accessToken, 'android', 'tok-carlos');
      s.refresh(p1.refreshToken);
      expect(() => s.refresh(p1.refreshToken), throwsA(apiError(ErrorCodes.refreshReused)));
      expect(s.devices, isEmpty);
    });

    test('depois de encerrado, entrar de novo registra o aparelho normalmente', () {
      final carlos = signIn(corretor);
      s.registerDevice(carlos.accessToken, 'android', 'tok-carlos');
      s.revokeSessions(signIn(gestor).accessToken, 'usr_carlos');
      final back = signIn(corretor);
      s.registerDevice(back.accessToken, 'android', 'tok-carlos');
      expect(s.devices['tok-carlos']?.$1, 'usr_carlos');
    });

    test('evento sessao.revogada vai só para a pessoa revogada', () async {
      final carlos = signIn(corretor).accessToken;
      final juliana = signIn(corretora2).accessToken;
      final a = <String>[];
      final b = <String>[];
      final s1 = s.events(carlos).listen((e) => a.add(e.type));
      final s2 = s.events(juliana).listen((e) => b.add(e.type));
      s.revokeSessions(signIn(gestor).accessToken, 'usr_carlos');
      await Future<void>.delayed(Duration.zero);
      expect(a, [AppEvent.sessionRevoked]);
      expect(b, isEmpty);
      await s1.cancel();
      await s2.cancel();
    });

    test('gestor não remove a si mesmo', () {
      expect(
        () => s.removeMember(signIn(gestor).accessToken, 'usr_rita'),
        throwsA(apiError(ErrorCodes.validation, 422)),
      );
    });

    test('convite: e-mail inválido 422; repetido 409; novo fica pendente', () {
      final g = signIn(gestor).accessToken;
      expect(
        () => s.invite(g, 'X', 'sem-arroba', Role.corretor),
        throwsA(apiError(ErrorCodes.validation)),
      );
      expect(
        () => s.invite(g, 'Carlos', corretor, Role.corretor),
        throwsA(apiError(ErrorCodes.conflict, 409)),
      );
      final m = s.invite(g, 'Nova Pessoa', 'Nova@Exemplo.com', Role.corretor);
      expect(m.pendingInvite, isTrue);
      expect(m.email, 'nova@exemplo.com');
    });

    test('plantão: gestor muda de qualquer um; cada um muda o seu', () {
      final g = signIn(gestor).accessToken;
      expect(s.setMemberDuty(g, 'usr_carlos', DutyStatus.pausa).duty, DutyStatus.pausa);
      expect(s.setMyDuty(signIn(corretor).accessToken, DutyStatus.online).duty, DutyStatus.online);
    });
  });

  group('configurações e datas', () {
    test('pausa do assistente aparece na sessão de todos', () {
      s.setPaused(signIn(gestor).accessToken, true);
      expect(s.me(signIn(corretor).accessToken).tenant.assistantPaused, isTrue);
    });

    test('horário: HH:MM e fim depois do início', () {
      final g = signIn(gestor).accessToken;
      expect(
        () => s.saveHours(g, {
          0: [('18:00', '09:00')],
        }),
        throwsA(apiError(ErrorCodes.validation)),
      );
      expect(
        () => s.saveHours(g, {
          0: [('9h', '18:00')],
        }),
        throwsA(apiError(ErrorCodes.validation)),
      );
      final saved = s.saveHours(g, {
        0: [('08:00', '12:00')],
        6: [],
      });
      expect(saved.hours[0], [('08:00', '12:00')]);
      expect(saved.hours[6], isEmpty);
      expect(saved.hours[3], isEmpty);
    });

    test('bloqueio: saída exclusiva; check-in = check-out é inválido', () {
      final g = signIn(gestor).accessToken;
      expect(
        () => s.createBlock(g, 'CASA12', '2027-01-10', '2027-01-10', null),
        throwsA(apiError(ErrorCodes.validation)),
      );
      s.createBlock(g, 'CASA12', '2027-01-10', '2027-01-12', 'negociação');
      final a = s.availability(g, 'CASA12', '2027-01');
      expect(a.days['2027-01-10'], DayStatus.blocked);
      expect(a.days['2027-01-11'], DayStatus.blocked);
      expect(a.days['2027-01-12'], DayStatus.free); // noite da saída livre
    });

    test('bloqueio sobreposto → 409; encostado (saída = entrada) é permitido', () {
      final g = signIn(gestor).accessToken;
      s.createBlock(g, 'CASA12', '2027-02-01', '2027-02-05', null);
      expect(
        () => s.createBlock(g, 'CASA12', '2027-02-04', '2027-02-06', null),
        throwsA(apiError(ErrorCodes.conflict, 409)),
      );
      expect(s.createBlock(g, 'CASA12', '2027-02-05', '2027-02-07', null).startDate, '2027-02-05');
    });

    test('só remove bloqueio manual; planilha e iCal mudam na origem', () {
      final g = signIn(gestor).accessToken;
      final planilha = s.blocks.values.firstWhere((b) => b.source == 'spreadsheet').id;
      final manual = s.blocks.values.firstWhere((b) => b.source == 'panel').id;
      expect(() => s.removeBlock(g, planilha), throwsA(apiError(ErrorCodes.conflict, 409)));
      s.removeBlock(g, manual);
      expect(s.blocks, isNot(contains(manual)));
    });

    test('datas vencidas: mais de 24 h sem conferir (24 h exatas ainda valem)', () {
      final g = signIn(gestor).accessToken;
      s.tenants[tenantRiviera]!.datesUpdatedAt = clock.now.subtract(const Duration(hours: 24));
      expect(s.availability(g, 'CASA06', '2026-12').stale, isFalse);
      s.tenants[tenantRiviera]!.datesUpdatedAt = clock.now.subtract(
        const Duration(hours: 24, minutes: 1),
      );
      expect(s.availability(g, 'CASA06', '2026-12').stale, isTrue);
      s.confirmDates(g);
      expect(s.availability(g, 'CASA06', '2026-12').stale, isFalse);
    });

    test('busca ignora acento e maiúscula; filtros combinam', () {
      final g = signIn(gestor).accessToken;
      expect(s.search(g, const CatalogQuery(text: 'rivi1087')).items.single.code, 'RIVI1087');
      expect(s.search(g, const CatalogQuery(text: 'lazaro')).items.single.code, 'CASA21');
      final r = s.search(g, const CatalogQuery(minBedrooms: 3, maxPriceCents: 120000)).items;
      expect(r.map((p) => p.code), ['APTO09', 'CASA06', 'CASA12']);
    });

    test('dispositivo de push: plataforma válida; só o dono remove', () {
      final c = signIn(corretor).accessToken;
      expect(() => s.registerDevice(c, 'windows', 't'), throwsA(apiError(ErrorCodes.validation)));
      s.registerDevice(c, 'ios', 'tok');
      s.unregisterDevice(signIn(corretora2).accessToken, 'tok');
      expect(s.devices, contains('tok'));
      s.unregisterDevice(c, 'tok');
      expect(s.devices, isNot(contains('tok')));
    });
  });

  group('tempo real por escopo', () {
    test('corretor não recebe evento de conversa assumida por outra pessoa', () async {
      final carlos = signIn(corretor).accessToken;
      final got = <String?>[];
      final sub = s.events(carlos).listen((e) => got.add(e.conversationId));
      s.simulateGuestMessage('conv_rafael', 'oi'); // da Rita
      s.simulateGuestMessage('conv_paula', 'oi'); // do Carlos
      s.simulateNewHandoff(tenantRiviera); // fila aberta: todos veem
      await Future<void>.delayed(Duration.zero);
      expect(got, hasLength(2));
      expect(got, isNot(contains('conv_rafael')));
      await sub.cancel();
    });

    test('eventos levam só ids (sem nome, telefone ou texto)', () async {
      final g = signIn(gestor).accessToken;
      final got = <AppEvent>[];
      final sub = s.events(g).listen(got.add);
      s.simulateGuestMessage('conv_marina', 'Meu CPF é 123.456.789-00');
      await Future<void>.delayed(Duration.zero);
      final payload = got.single.data.toString();
      expect(payload, isNot(contains('CPF')));
      expect(payload, isNot(contains('Marina')));
      await sub.cancel();
    });
  });
}
