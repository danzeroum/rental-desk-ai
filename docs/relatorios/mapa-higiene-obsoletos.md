# Mapa de higiene técnica e obsoletos - rodada N+1

Data: rodada atual (branch feat/fase-n1-vitrine-dados-higiene).
Escopo: limpeza das inconsistências apontadas na auditoria pós-deploy v1.0.3 -
política zero-estimativa, higienização fiel dos catálogos (D101), coerência de
versão/commit e pacote de demonstração da rita-imoveis.

## Método

- Varredura de referências de todos os módulos Python (`app/**`), corpus de 839
  arquivos-fonte (código, documentação, templates, YAML e scripts):
  nenhum módulo órfão de verdade - apenas os `__init__.py`, que são marcadores de
  pacote. Conclusão: nada a deletar por órfandade; abaixo ficam os itens revistos
  por critério diferente (baixa referência ou comportamento corrigido).
- Verificação com ruff, shellcheck e suítes de testes em cada etapa; resultados
  consolidados ao final desta rodada.
- Nada foi removido sem rastro: todo comportamento alterado ganhou teste próprio.

## 1. Política zero-estimativa (fim dos IPTU/condomínio sintéticos)

Antes (convert.py): quando o catálogo não trazia condomínio/IPTU, o conversor
inventava valores - cerca de 0,11% do valor de venda para condomínio mensal e
0,4% do valor de venda ao ano dividido por 12 para IPTU - e entravam no rastro de
"valores estimados".

Depois:

- Campo ausente na origem fica nulo e é exibido como "Não informado" na Ficha Web
  (sharing._fees) e nas respostas do assistente (render._fees); nunca aparece um
  valor zerado enganoso.
- Valores literais da fonte permanecem exatamente como cadastrados (inclusive
  valores baixos, como cem reais).
- O rastro de estimativas passou a cobrir somente preços de aluguel/venda;
  encargos saíram de ESTIMADOS_CAMPOS.
- Divulgação social (post_completo/kit físico) mantém o comportamento editorial:
  encargos incompletos simplesmente não aparecem no anúncio.
- Rótulos de preço da busca/simulador seguem a mesma regra (mostram "Não informado"
  em vez de omitir ou inventar); ponto descoberto durante os testes desta rodada.

Arquivos tocados: app/importer/convert.py, app/domain/render.py,
app/domain/sharing.py, app/domain/divulgacao.py.
Testes: tests/unit/test_convert_higiene.py (atualizado), tests/unit/importer/test_convert.py
(atualizado), tests/unit/test_sharing.py (2 casos novos), tests/unit/domain/test_encargos_exibicao.py
(novo), tests/unit/test_divulgacao.py (preservado, passou sem alteração).

## 2. Higienização fiel do catálogo Hauz Riviera (D101)

Problema: a coluna de bairro vinha contaminada com logradouro, código interno do
site e módulo (ex.: "Passeio Maracá, Riviera de São Lourenço, Bertioga, SP /
16M4URB | Módulo 07"), enquanto a ficha pública precisava mostrar só o bairro real.

Solução (sem duplicar regex da regra de privacidade D101):

- Nova função pública limpar_frases_privadas em app/domain/privacidade.py:
  remove frases com forma privada (logradouro, módulo, lote, quadra...) junto com
  os descritores colados e normaliza separadores.
- Em app/importer/convert.py: _campo_limpo combina contaminação estrutural +
  ruídos cosméticos (UF/cidade repetida) e aplica cinto-e-suspensórios: se sobrar
  qualquer forma privada depois da limpeza, o campo some da exibição (fail-closed).
- Aplicado à conversão nos campos neighborhood e address.

Prévia reproduzível no catálogo real (script novo
scripts/preparar_higienizacao_hauz.py, modo dry-run, SEM tocar no banco):

- 1.036 imóveis lidos; bairros saneados: 1.036.
- Remoções por categoria (podem sobrepor): logradouro 1.033, módulo 984,
  código interno 315, UF/estado 348.
- Exemplos antes -> depois:
  - "Passeio Maracá, Riviera de São Lourenço, Bertioga, SP / 16M4URB | Módulo 07"
    -> "Riviera de São Lourenço, Bertioga"
  - "Alameda do Monjoleiro, Riviera | Módulo 07" -> "Riviera"
  - "Rua Largo do Maracai, Riviera de São Lourenço | Módulo 08" -> "Riviera de São Lourenço"
- Nomes legítimos preservados intactos: "Centro", "Maitinga", "Jardim Indaiá",
  "Praia da Enseada" (apenas normalização de espaços duplos quando houver).
- Códigos puros viram None (não exibir): "IVV14L" -> None; "AP00059" -> None.
- Saídas da prévia: tmp/diag/hauz_saneado/ (planilha espelhada com colunas
  _saneado + resumo.json).

## 3. Coerência de versão e commit (saúde mostrava 1.0.2 / e2eb946)

Problema: app/__init__.py tinha "1.0.2" gravado em pedra; /health e logs sempre
mostravam essa versão, mesmo com a tag da imagem mais nova; e o cockpit (D122)
dependia de APP_GIT_SHA preenchido manualmente no .env (ficou preso num commit
antigo).

Correção:

- app/__init__.py passa a ser a fonte única: a versão vem de APP_VERSION (mesmo
  valor que vai para a tag da imagem); o fallback local é "dev". Teste novo:
  tests/unit/test_app_version.py.
- Dockerfile: novo ARG APP_GIT_SHA, label OCI image.revision e ENV assando
  APP_VERSION/APP_GIT_SHA na runtime (útil também no debug pelo container).
- deploy/docker-compose.yml: build arg APP_GIT_SHA + variável APP_VERSION no
  ambiente x-app-env (mantém runtime igual à imagem).
- Novo deploy/stamp-git-sha.sh (com shellcheck limpo) grava o commit curto no .env;
  chamado automaticamente pelo alvo make up e disponível como make stamp-git-sha.
- docs/runbook.md atualizado no fluxo "Atualizar e voltar versão": o passo do
  registro automático do commit e a coerência versão/tag passam a ser garantidos.

Resultado esperado após o próximo deploy: /health informa a mesma versão da tag
(igual àquela registrada no .env) e o cockpit mostra o commit que realmente está
rodando.

## 4. Pacote de demonstração rita-imoveis (10 casos com foto)

Para o cenário de vitrine com fotos reais verificadas:

- 10 candidatos curados (tipos variados: casa, apartamento, comercial, terreno;
  venda e locação anual) com capas diretas img.kenlo.io validadas item a item:
  HTTP 200 e image/jpeg, inclusive sem cabeçalho Referer (hotlink funciona;
  referrerpolicy="no-referrer" continua seguro).
- Script reproduzível novo: scripts/montar_pacote_demo_rita.py gera
  tmp/diag/rita_demo/pacote.json e pacote.md (tabela de conferência humana).
- Observações de fidelidade: valores do extrator foram preservados como estão
  (alguns registros têm peculiaridades de cadastro, ex.: terreno com IPTU alto);
  isso é dado real, não bug - conferir seleção manualmente antes de usar como demo.
- Os caches usados (tmp/tenants/rita-imoveis) são locais e continuam fora do git.

## 5. Lixo técnico e pendências observadas (para próxima triagem)

Sem remoção destrutiva nesta rodada - tudo requer decisão de produto:

- Raiz do repositório com scripts soltos sem teste aparente:
  scripts/extrair_lindo_locacao.py, scripts/extrair_rita_imoveis.py,
  scripts/mesclar_lindo.py (utilitários de coleta; considerar mover para uma pasta
  própria com README ou ignorar).
- Pasta local _scratch/ (sem ignore registrado hoje; sugestão: adicionar ao
  .gitignore ou transformar em diretório versionado com exemplos).
- Módulos com menor número de referências externas (2 a 4) - revisão recomendada,
  não necessariamente remoção: app/api/app/gestao.py, app/domain/comercial/textos.py,
  app/domain/season.py, app/workers/team.py (muitos deles são pontos de entrada
  legítimos: __main__, rotas e pacotes).

## Resultado da verificação (consolidado ao fim da rodada)

- Ruff (lint): limpo em todo o escopo versionado; únicas pendências locais são os 3
  scripts soltos citados na seção 5 (arquivos pré-existentes, fora do controle).
- Ruff (formato): conformidade atingida (`ruff format --check`) nos arquivos tocados.
- Mapa do repositório: regenerado (`make mapa`) e o teste de consistência passa.
- Atlas BPM: regenerado (`make atlas`) porque a rodada mudou o estado do inventário;
  o teste volta a passar (impressão digital coerente).
- Suíte de unidade: 3884 testes passando, 4 pulados apenas por dependência opcional
  ausente neste ambiente (`jsonschema`, já era assim antes da rodada); nenhuma falha.
- Testes novos desta rodada: higiene do conversor (8 casos, incluindo saneamento
  Hauz Riviera e preservação de valores literais), Ficha Web "Não informado" (2
  casos) e fonte única de versão (2 casos) — todos verdes.
- Prévia do saneamento real: 1.036 imóveis lidos; 1.036 bairros saneados; remoções
  por categoria logradouro 1.033 / módulo 984 / código interno 315 / UF 348.
- Pacotes reproduzíveis: tmp/diag/hauz_saneado/ (planilha espelhada + resumo) e
  tmp/diag/rita_demo/ (pacote.json + pacote.md com os 10 casos e capas verificadas).
- Shellcheck: deploy/stamp-git-sha.sh aprovado.

Observação operacional: sempre que se mexer em catálogo/conversão, rodar
`make mapa` e `make atlas` junto, para não deixar inventário/documentação gerada
para trás — foi exatamente isso que esta rodada teve de corrigir.
