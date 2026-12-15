# Candidato de staging com quatro módulos

O manifesto de staging versão 3 reúne as revisões fixadas e os digests imutáveis de CRM, frontend, processor e runtime. O CRM e seu Sidekiq usam a mesma imagem. Os demais serviços usam o baseline isolado de staging. O workflow exige que todos os builds e scans passem antes de solicitar o ciclo; a versão 3 exige também o probe sintético do runtime, o contrato, rollback e limpeza.

O executor seletivo de produção aceita somente o manifesto versão 2. O ensaio não promove imagens nem prova funcionamento em produção. O executor instalado na VPS deve ser atualizado de forma coordenada e verificada antes da ativação do novo workflow, pois uma versão antiga rejeita o manifesto novo. Essa atualização e o ensaio exigem autorização própria. Os quatro gitlinks identificam os candidatos. O workflow knowledge-candidate-images roda na branch codex/staging-four-modules sem acesso ao executor. Artefatos registrados antes do scan servem para diagnóstico. Somente a aprovação dos quatro scans permite seguir para o ensaio.


## Evidência de 14/12/2026

[Build e scan 49435690267](https://github.com/murilloimparavel/crcn-evocrm-community/actions/runs/49435690267) do agregador `6501e51284b7dbfd3373d2bb4f00d59dff4d7dd2`. O executor de staging foi atualizado com backup e 16 testes no host. O staging ficou livre e saudável. O ciclo de QA, autenticação, provedor e rollback não foi executado. Os quatro valores de latest do GHCR permaneceram iguais na comparação.

| Módulo | Origem | Digest | Scan |
| --- | --- | --- | --- |
| crm | `64a87b14c03b06d0894536bc21d3cac5d7933a5c` | `sha256:bd27527949c737af09f0e11566012957daadb2023abeb87c499c6e4c1f042dc8` | Passou |
| frontend | `c0f7679e0d7e7c61672a8a82c27fe849156a28dc` | `sha256:1b3636e92816bdd0df2ec259e0824090dbd42416ef2794fd92bfcbd2a3558fc8` | Passou |
| processor | `f588dc6344759f723b7889cb778245d817af94fd` | `sha256:2007506218d8697d864dab5566a40e5ff8445cebe20c7196369c2890093f314f` | Bloqueado |
| runtime | `5f52aff3e6db013807ac70d1032efeae5ea91e80` | `sha256:7d9596cd849291aa079b9f5bf19244945937a7f086252e536d882e0095a8ed8b` | Passou |

Processor com 78 ocorrências HIGH e zero CRITICAL. Foram 51 no Debian, 22 em Node, 3 em Python e 2 em uv/uvx. Os artefatos são evidência de diagnóstico. O conjunto não está aprovado.
