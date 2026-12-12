# Fluxo inicial de publicação do EvoCRM

## Fluxo proposto: staging de CRM e frontend

No branch desta proposta, `.github/workflows/auto-release.yml` valida
automaticamente CRM e frontend em staging. Após integração, ele não promoverá
serviços à produção nem deixará os containers temporários ligados após o
ensaio.

1. Um push em `main` precisa concluir `CI` com sucesso. Também é possível
   executar `workflow_dispatch` manualmente, somente a partir de `main`.
2. O workflow confere o checkout dos módulos e roda os testes dos controles de
   deploy. Usa exatamente as revisões de CRM e frontend fixadas como gitlinks
   no commit do agregador. Não exige que sejam iguais ao `main` mais recente
   dos repositórios de módulos.
3. Constrói apenas as imagens CRM e frontend, publica referências únicas por
   execução e registra seus digests, proveniência e SBOM. O scan de imagem é
   obrigatório. Tags `latest` e `teste` não são movidas.
4. Envia o manifesto ao dispatcher restrito do usuário de staging. O executor
   testa migrações, saúde e contrato, ensaia rollback e encerra os serviços
   isolados. O Actions confere que o recibo corresponde ao manifesto e que o
   status final read-only é `idle/healthy`.
5. Falhas do workflow podem gerar uma issue deduplicada. A issue registra a
   execução, mas não realiza rollback nem comprova recuperação.

O staging é um ciclo efêmero de QA, não uma URL de homologação persistente para
navegação. Testes de interface no browser devem ser executados localmente até
que exista um ambiente web de staging ativo e com URL confirmada.

## Estado e limites

O bloqueio observado em 11/12/2026 ocorria porque o workflow anterior exigia
que seis gitlinks acompanhassem os `main` dos módulos e tentava construir toda
a stack. Essa comparação foi removida do fluxo inicial: os builds usam somente
os dois gitlinks aprovados do agregador, CRM e frontend. Isso evita avançar
dependências não relacionadas em lote; cada gitlink continua sendo uma revisão
imutável que deve ser revisada antes de alterá-la.

O ciclo não é prova de deploy permanente nem de publicação em produção. O
workflow não tem job de produção ou acesso às credenciais de produção. Para
criar posteriormente um fluxo de produção, será necessário implementar e
revisar um caminho separado, testar o mesmo candidato no staging, confirmar
backup e rollback aplicáveis e obter autorização explícita para esse ambiente.
Não habilite flags ou use SSH/Coolify para contornar essa separação.

O monitor read-only de staging usa o dispatcher
`/usr/local/sbin/evocrm-staging-status-dispatch`. Após um ciclo concluído, o
estado esperado é `idle/healthy`; durante o ciclo, `cycle-in-progress` é normal.
Use o GH CLI para acompanhar run e jobs até estado terminal:

```bash
gh run list --repo murilloimparavel/crcn-evocrm-community \
  --workflow auto-release.yml --limit 10
gh run watch <run-id> --repo murilloimparavel/crcn-evocrm-community --exit-status
gh run view <run-id> --repo murilloimparavel/crcn-evocrm-community \
  --json status,conclusion,headSha,event,jobs,url
```

Não trate workflow enfileirado, imagens publicadas, um job verde parcial ou
container `running` como publicação concluída. Este fluxo informa apenas que
o ensaio efêmero de staging e seu rollback foram aprovados.

## Caminhos de produção

Os scripts e gates de executor de produção ainda existem no repositório, mas
não são chamados pelo fluxo automático desta etapa. Não os invoque diretamente
e não assuma que seus hooks ou configuração estão instalados e atuais na VPS.
Um eventual workflow de produção deve ser objeto de implementação, revisão e
autorização próprios.
