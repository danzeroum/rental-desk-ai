/// Dados fictícios da demonstração (marcados como tal na tela de login). Horários relativos ao
/// relógio do servidor de demonstração, para a tela sempre parecer "de hoje".
library;

import '../../core/format.dart';
import '../models.dart';
import 'demo_server.dart';

const tenantRiviera = 'ten_riviera';
const tenantMare = 'ten_mare';

/// Contas da demonstração (senha `demo1234`, código do autenticador `123456`).
abstract final class DemoAccounts {
  static const gestor = 'rita@demo.assistentecerto.com.br';
  static const corretor = 'carlos@demo.assistentecerto.com.br';
  static const corretora2 = 'juliana@demo.assistentecerto.com.br';
  static const duasImobiliarias = 'ana@demo.assistentecerto.com.br';
  static const suspensa = 'bruno@demo.assistentecerto.com.br';
  static const operador = 'suporte@demo.assistentecerto.com.br';
}

void seedDemoData(DemoServer s) {
  final now = s.clock();
  DateTime ago(Duration d) => now.subtract(d);
  // Meia-noite de hoje em São Paulo, expressa em UTC (UTC−3 fixo).
  final spMidnight = saoPauloDate(now).add(const Duration(hours: 3));
  DateTime spAt(int dayOffset, int hour, [int minute = 0]) =>
      spMidnight.add(Duration(days: dayOffset, hours: hour, minutes: minute));
  final today = saoPauloDate(now);
  DateTime day(int offset) => today.add(Duration(days: offset));

  // --- imobiliárias
  s.tenants[tenantRiviera] =
      DemoTenant(
          tenantRiviera,
          'Imobiliária Demo Riviera',
          TenantStatus.active,
          assistantName: 'Clara',
        )
        ..datesUpdatedAt = ago(const Duration(hours: 3))
        ..channels = {
          Channel.whatsapp: ChannelHealth(
            channel: Channel.whatsapp,
            enabled: true,
            level: ChannelHealthLevel.ok,
            detail: 'Número conectado pela API oficial · qualidade alta',
            lastInboundAt: ago(const Duration(minutes: 12)),
            lastOutboundAt: ago(const Duration(minutes: 11)),
          ),
          Channel.telegram: ChannelHealth(
            channel: Channel.telegram,
            enabled: true,
            level: ChannelHealthLevel.ok,
            detail: 'Bot @DemoRivieraBot recebendo mensagens',
            lastInboundAt: ago(const Duration(minutes: 45)),
            lastOutboundAt: ago(const Duration(minutes: 44)),
          ),
          Channel.web: ChannelHealth(
            channel: Channel.web,
            enabled: true,
            level: ChannelHealthLevel.warning,
            detail: 'Chat do site sem mensagens há 3 dias. Confira se o código continua no site.',
            lastInboundAt: ago(const Duration(days: 3)),
          ),
        };
  s.tenants[tenantMare] = DemoTenant(tenantMare, 'Imobiliária Maré Alta', TenantStatus.suspended)
    ..datesUpdatedAt = ago(const Duration(days: 3))
    ..channels = {
      Channel.whatsapp: const ChannelHealth(
        channel: Channel.whatsapp,
        enabled: false,
        level: ChannelHealthLevel.off,
        detail: 'Atendimento suspenso pelo suporte',
      ),
    };

  // --- pessoas
  void user(String id, String name, String email, {bool op = false}) =>
      s.users[id] = DemoUser(id, name, email, isOperator: op);
  user('usr_rita', 'Rita Almeida', DemoAccounts.gestor);
  user('usr_carlos', 'Carlos Souza', DemoAccounts.corretor);
  user('usr_juliana', 'Juliana Lima', DemoAccounts.corretora2);
  user('usr_ana', 'Ana Prado', DemoAccounts.duasImobiliarias);
  user('usr_bruno', 'Bruno Reis', DemoAccounts.suspensa);
  user('usr_suporte', 'Suporte', DemoAccounts.operador, op: true);
  s.members.addAll([
    DemoMember('usr_rita', tenantRiviera, Role.gestor),
    DemoMember('usr_carlos', tenantRiviera, Role.corretor),
    DemoMember('usr_juliana', tenantRiviera, Role.corretor)..duty = DutyStatus.pausa,
    DemoMember('usr_ana', tenantRiviera, Role.corretor),
    DemoMember('usr_ana', tenantMare, Role.gestor),
    DemoMember('usr_bruno', tenantMare, Role.gestor),
  ]);

  // --- imóveis
  s.properties.addAll(const [
    DemoProperty(
      tenantId: tenantRiviera,
      code: 'CASA06',
      title:
          'Casa com piscina na Praia '
          'Grande',
      neighborhood: 'Praia Grande',
      typeLabel: 'Casa',
      bedrooms: 4,
      maxGuests: 12,
      dailyCents: 120000,
      hasPool: true,
      beachMeters: 150,
      notes: 'Churrasqueira e vaga para 3 carros.',
    ),
    DemoProperty(
      tenantId: tenantRiviera,
      code: 'CASA12',
      title: 'Sobrado perto do centro',
      neighborhood: 'Centro',
      typeLabel: 'Casa',
      bedrooms: 3,
      maxGuests: 8,
      dailyCents: 65000,
      acceptsPets: true,
    ),
    DemoProperty(
      tenantId: tenantRiviera,
      code: 'APTO03',
      title: 'Apartamento pé na areia',
      neighborhood: 'Itaguá',
      typeLabel: 'Apartamento',
      bedrooms: 2,
      maxGuests: 6,
      dailyCents: 48000,
      beachMeters: 30,
      address: 'Rua Guarani, 120, ap. 32',
      postalCode: '11680-000',
    ),
    DemoProperty(
      tenantId: tenantRiviera,
      code: 'APTO09',
      title:
          'Cobertura com vista para o '
          'mar',
      neighborhood: 'Toninhas',
      typeLabel: 'Apartamento',
      bedrooms: 3,
      maxGuests: 7,
      dailyCents: 89000,
      hasPool: true,
      beachMeters: 200,
    ),
    DemoProperty(
      tenantId: tenantRiviera,
      code: 'CASA21',
      title: 'Chalé na mata',
      neighborhood: 'Lázaro',
      typeLabel: 'Casa',
      bedrooms: 2,
      maxGuests: 5,
      dailyCents: 42000,
      acceptsPets: true,
      beachMeters: 600,
    ),
    DemoProperty(
      tenantId: tenantRiviera,
      code: 'RIVI1087',
      title:
          'Casa de condomínio com '
          'piscina',
      neighborhood: 'Praia Vermelha',
      typeLabel: 'Casa',
      bedrooms: 5,
      maxGuests: 14,
      dailyCents: 180000,
      hasPool: true,
      acceptsPets: true,
      beachMeters: 80,
    ),
    DemoProperty(
      tenantId: tenantMare,
      code: 'MARE01',
      title: 'Casa na Maré Alta',
      neighborhood: 'Perequê-Açu',
      typeLabel: 'Casa',
      bedrooms: 3,
      maxGuests: 8,
      dailyCents: 70000,
    ),
  ]);

  // --- datas (fim exclusivo)
  void block(String code, int from, int to, String source, [String? note, String? tenant]) {
    final id = s.newId('blk');
    s.blocks[id] = DemoBlock(
      id,
      tenant ?? tenantRiviera,
      code,
      day(from),
      day(to),
      source,
      note: note,
    );
  }

  block('CASA06', 10, 14, 'spreadsheet');
  block('CASA06', 20, 25, 'ical');
  block('APTO03', 3, 6, 'panel', 'Proprietário usando');
  block('RIVI1087', 1, 8, 'spreadsheet');
  block('MARE01', 2, 5, 'spreadsheet', null, tenantMare);

  // --- conversas e passagens
  DemoConversation conv(
    String id,
    Channel ch,
    String guest,
    String? contact, {
    String tenant = tenantRiviera,
    bool failSends = false,
  }) {
    return s.conversations[id] = DemoConversation(
      id: id,
      tenantId: tenant,
      channel: ch,
      guestName: guest,
      guestContact: contact,
      failSends: failSends,
    );
  }

  void lead(DemoConversation c, String text, DateTime at) {
    c.messages.add(
      ChatMessage(id: s.newId('msg'), sender: SenderType.lead, text: text, createdAt: at),
    );
    c.lastInboundAt = at;
  }

  void bot(DemoConversation c, String text, DateTime at) => c.messages.add(
    ChatMessage(
      id: s.newId('msg'),
      sender: SenderType.assistant,
      text: text,
      createdAt: at,
      delivery: DeliveryStatus.read,
    ),
  );

  void agent(DemoConversation c, String name, String text, DateTime at, {bool viaApp = false}) =>
      c.messages.add(
        ChatMessage(
          id: s.newId('msg'),
          sender: SenderType.agent,
          text: text,
          createdAt: at,
          senderName: name,
          delivery: DeliveryStatus.read,
          viaBusinessApp: viaApp,
        ),
      );

  void system(DemoConversation c, String text, DateTime at) => c.messages.add(
    ChatMessage(id: s.newId('msg'), sender: SenderType.system, text: text, createdAt: at),
  );

  DemoHandoff handoff(
    DemoConversation c,
    String reason,
    String summary,
    DateTime at, {
    String? by,
    DateTime? assumedAt,
    Outcome? outcome,
    HandoffOption? option,
  }) {
    final h = DemoHandoff(
      id: s.newId('hnd'),
      tenantId: c.tenantId,
      conversationId: c.id,
      reasonLabel: reason,
      summary: summary,
      createdAt: at,
      option: option,
    );
    if (by != null) {
      h
        ..status = HandoffStatus.assumed
        ..assumedBy = by
        ..assumedAt = assumedAt ?? at.add(const Duration(minutes: 6));
      c
        ..status = ConversationStatus.human
        ..mutedUntil = h.assumedAt!.add(const Duration(hours: 24));
    }
    if (outcome != null) {
      h.outcome = outcome;
      if (outcome != Outcome.pending) h.status = HandoffStatus.closed;
    }
    return s.handoffs[h.id] = h;
  }

  // 1. Marina — WhatsApp, aberta há 12 min, escolheu a CASA06.
  final marina = conv('conv_marina', Channel.whatsapp, 'Marina', '+55 11 95555-4444');
  lead(
    marina,
    'Oi! Procuro casa para 12 pessoas, de 28/12 a 02/01, com piscina.',
    ago(const Duration(minutes: 20)),
  );
  bot(
    marina,
    'Olá, Marina! Sou a Clara, assistente virtual da Imobiliária Demo Riviera. '
    'Encontrei estas opções para você:\n1. CASA06 · Casa com piscina na Praia Grande\n'
    '2. RIVI1087 · Casa de condomínio com piscina',
    ago(const Duration(minutes: 19)),
  );
  lead(marina, 'Gostei da 1! Dá pra fechar?', ago(const Duration(minutes: 13)));
  bot(
    marina,
    'Ótima escolha! Vou chamar alguém da equipe para confirmar os valores e a '
    'reserva com você.',
    ago(const Duration(minutes: 12)),
  );
  handoff(
    marina,
    'Escolheu um imóvel',
    '12 pessoas · 28/12 a 02/01 · piscina · escolheu CASA06',
    ago(const Duration(minutes: 12)),
    option: const HandoffOption(
      code: 'CASA06',
      title: 'Casa com piscina na Praia Grande',
      estimateLabel: r'R$ 6.000,00 por 5 noites',
    ),
  );

  // 2. João — Telegram, aberta há 45 min (espera longa), quer negociar.
  final joao = conv('conv_joao', Channel.telegram, 'João', 'Retorno: +55 21 98888-7777');
  lead(joao, 'Boa tarde. O APTO03 de 15 a 20/01 sai por quanto?', ago(const Duration(minutes: 52)));
  bot(
    joao,
    'Boa tarde, João! O APTO03 está livre nessas datas. O valor estimado é '
    r'R$ 2.400,00 por 5 noites, sujeito à confirmação do corretor.',
    ago(const Duration(minutes: 51)),
  );
  lead(joao, 'Consegue um desconto? Pago à vista.', ago(const Duration(minutes: 46)));
  handoff(
    joao,
    'Quer negociar o valor',
    '6 pessoas · 15/01 a 20/01 · APTO03',
    ago(const Duration(minutes: 45)),
  );

  // 3. Paula — WhatsApp, assumida pelo Carlos, janela de 24 h vencida.
  final paula = conv('conv_paula', Channel.whatsapp, 'Paula', '+55 12 99123-4567');
  lead(paula, 'Quero visitar o sobrado do centro amanhã de manhã.', ago(const Duration(hours: 27)));
  bot(
    paula,
    'Claro, Paula! Pré-agendei para amanhã às 10:00. Um corretor vai confirmar.',
    ago(const Duration(hours: 27)),
  );
  final hPaula = handoff(
    paula,
    'Quer agendar visita',
    'Visita · CASA12 · amanhã 10:00',
    ago(const Duration(hours: 26, minutes: 50)),
    by: 'usr_carlos',
    assumedAt: ago(const Duration(hours: 26, minutes: 40)),
  );
  system(paula, 'Carlos Souza assumiu a conversa.', ago(const Duration(hours: 26, minutes: 40)));
  agent(
    paula,
    'Carlos Souza',
    'Oi Paula, aqui é o Carlos. Te espero amanhã às 10h na frente do '
        'sobrado!',
    ago(const Duration(hours: 26, minutes: 30)),
  );

  // 4. Rafael — chat do site, assumida pela Rita, desfecho pendente.
  final rafael = conv('conv_rafael', Channel.web, 'Rafael', null);
  lead(
    rafael,
    'Vocês têm algo para o Carnaval com 5 quartos?',
    ago(const Duration(days: 1, hours: 2)),
  );
  bot(
    rafael,
    'Olá, Rafael! A RIVI1087 tem 5 quartos. Vou chamar a equipe para ver o pacote de '
    'Carnaval.',
    ago(const Duration(days: 1, hours: 2)),
  );
  handoff(
    rafael,
    'Pediu pacote especial',
    '14 pessoas · Carnaval · 5 quartos · RIVI1087',
    ago(const Duration(days: 1, hours: 2)),
    by: 'usr_rita',
    outcome: Outcome.pending,
  );
  agent(
    rafael,
    'Rita Almeida',
    'Rafael, o pacote de Carnaval sai em fevereiro. Te aviso!',
    ago(const Duration(days: 1, hours: 1)),
  );

  // 5. Lucas — fechou (Juliana).
  final lucas = conv('conv_lucas', Channel.whatsapp, 'Lucas', '+55 11 97777-1212');
  lead(lucas, 'Quero reservar o APTO09 no Réveillon.', ago(const Duration(days: 3, hours: 4)));
  handoff(
    lucas,
    'Escolheu um imóvel',
    '7 pessoas · Réveillon · APTO09',
    ago(const Duration(days: 3, hours: 4)),
    by: 'usr_juliana',
    outcome: Outcome.won,
  );
  agent(
    lucas,
    'Juliana Lima',
    'Reserva confirmada, Lucas! Enviei o contrato.',
    ago(const Duration(days: 3, hours: 2)),
    viaApp: true,
  );

  // 6. Bia — perdeu (Carlos).
  final bia = conv('conv_bia', Channel.whatsapp, 'Bia', '+55 19 98888-0000');
  lead(bia, 'Achei caro, vou pensar.', ago(const Duration(days: 5)));
  handoff(
    bia,
    'Quer negociar o valor',
    '4 pessoas · janeiro · CASA21',
    ago(const Duration(days: 5)),
    by: 'usr_carlos',
    outcome: Outcome.lost,
  );

  // 7. Pedro — Telegram, assumida pelo Carlos; o envio falha (bot bloqueado pelo cliente).
  final pedro = conv(
    'conv_pedro',
    Channel.telegram,
    'Pedro',
    'Telegram (sem telefone)',
    failSends: true,
  );
  lead(pedro, 'Ainda tem o APTO03 para hoje à tarde?', ago(const Duration(minutes: 40)));
  handoff(
    pedro,
    'Quer agendar visita',
    'Visita · APTO03 · hoje 17:30',
    ago(const Duration(minutes: 38)),
    by: 'usr_carlos',
    assumedAt: ago(const Duration(minutes: 30)),
  );

  // --- agenda
  void visit(
    String broker,
    DateTime at,
    String code,
    VisitStatus st, {
    DemoConversation? c,
    DemoHandoff? h,
    String tenant = tenantRiviera,
  }) {
    final id = s.newId('vis');
    s.visits[id] = DemoVisit(
      id: id,
      tenantId: tenant,
      brokerId: broker,
      startsAt: at,
      propertyCode: code,
      conversationId: c?.id,
      handoffId: h?.id,
      status: st,
    );
    if (h != null) h.visitId = id;
  }

  visit('usr_juliana', spAt(0, 15), 'APTO09', VisitStatus.confirmed, c: lucas);
  visit('usr_carlos', spAt(0, 17, 30), 'APTO03', VisitStatus.hold, c: pedro);
  visit('usr_carlos', spAt(1, 10), 'CASA12', VisitStatus.hold, c: paula, h: hPaula);
  visit('usr_rita', spAt(3, 16), 'RIVI1087', VisitStatus.hold, c: rafael);
  visit('usr_juliana', spAt(5, 11), 'CASA06', VisitStatus.confirmed);

  // --- Maré Alta (suspensa): só leitura.
  final mare = conv(
    'conv_mare',
    Channel.whatsapp,
    'Sérgio',
    '+55 12 98111-2222',
    tenant: tenantMare,
  );
  lead(mare, 'Tem casa para o feriado?', ago(const Duration(days: 4)));
  handoff(mare, 'Escolheu um imóvel', '8 pessoas · feriado · MARE01', ago(const Duration(days: 4)));
}

const _simGuests = ['Helena', 'Gustavo', 'Larissa', 'Roberto', 'Camila', 'Diego'];

DemoHandoff seedSimulatedHandoff(DemoServer s, String tenantId) {
  final now = s.clock();
  final n = s.handoffs.length;
  final guest = _simGuests[n % _simGuests.length];
  final id = s.newId('conv');
  final c = s.conversations[id] = DemoConversation(
    id: id,
    tenantId: tenantId,
    channel: n.isEven ? Channel.whatsapp : Channel.telegram,
    guestName: guest,
    guestContact: n.isEven
        ? '+55 11 9${4000 + n}-${1000 + n}'
        : 'Retorno: +55 21 9${5000 + n}-0000',
  );
  c.messages
    ..add(
      ChatMessage(
        id: s.newId('msg'),
        sender: SenderType.lead,
        text: 'Olá! Quero falar com um corretor sobre a CASA12.',
        createdAt: now,
      ),
    )
    ..add(
      ChatMessage(
        id: s.newId('msg'),
        sender: SenderType.assistant,
        text: 'Claro! Vou chamar alguém da equipe agora mesmo.',
        createdAt: now,
        delivery: DeliveryStatus.delivered,
      ),
    );
  c.lastInboundAt = now;
  final h = DemoHandoff(
    id: s.newId('hnd'),
    tenantId: tenantId,
    conversationId: id,
    reasonLabel: 'Pediu para falar com alguém',
    summary: '4 pessoas · CASA12 · quer falar com corretor',
    createdAt: now,
  );
  return s.handoffs[h.id] = h;
}
