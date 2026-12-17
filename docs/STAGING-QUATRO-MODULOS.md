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

## Resultado atualizado

[Build e scan 49436510425](https://github.com/murilloimparavel/crcn-evocrm-community/actions/runs/49436510425) do agregador `9346a117e177f4fd6995892e159996e3ffe5201e`. O conjunto continua bloqueado. O Processor registra 51 ocorrências HIGH no Debian e 22 em Node, sem CRITICAL. Não houve QA integrado, validação de autenticação real e provedor ou rollback.

| Módulo | Origem | Digest | Scan |
| --- | --- | --- | --- |
| crm | `64a87b14c03b06d0894536bc21d3cac5d7933a5c` | `sha256:097f052f0b8ca92d7f3f4091cb0d82ec35fec4625da4667ae159c204035d005b` | Passou |
| frontend | `c0f7679e0d7e7c61672a8a82c27fe849156a28dc` | `sha256:06f63f79cd2b0844b8048a1d04eb3a8fcd933f39374993011928d9aa55e2a017` | Passou |
| processor | `8ec6d820941d880a70823fabac98f7081b8777ad` | `sha256:98ee745ee670f298dd64fabcc3ae7f65e58ee2332b676032cd5c133e7381461b` | Bloqueado |
| runtime | `5f52aff3e6db013807ac70d1032efeae5ea91e80` | `sha256:f4dc8ac3ee440114d4ab87a3e99910b21f79a51a421416a07afa5b71284a5bda` | Passou |

## Ensaio oficial aprovado em 16/12/2026

O [run 49870056395](https://github.com/murilloimparavel/crcn-evocrm-community/actions/runs/49870056395) validou o agregador 79519ec64353a60f079487f7288c3bad65b9d23f com o manifesto 6ab9436eb94e8d9fb598907e8404c6ade3d7740e429d36d745831984628d935d. A segunda tentativa passou após corrigir a seleção do Processor por labels do Compose. Os quatro scans, o contrato, a sonda sintética do Runtime, o rollback e a limpeza passaram. Staging ocioso e saudável.

| Componente | Digest SHA-256 |
| --- | --- |
| CRM | 93a0dc2f7aa2695ed3a0990dda6b5d54249e7534d8def744057cf6e033e61249 |
| Frontend | 328b6d9710bf7d55fb7fca7739e66eebdef13600d56b0bdebe84d6cddfc2cba8 |
| Processor | cac169c821b7e25e30360589d0569eff78f674f04f883562319f18a7567b2419 |
| Runtime | 06673ef7817661b51a85c3286c932ac4d17505a1642b7b8715af5c61ee575752 |

O ensaio sintético não cobre o provedor real. A promoção permanece bloqueada até comprovação de backup externo restaurável do candidato, compatibilidade de migrações e recuperação segura dos eventos do Runtime. O host de produção continua com o executor v2.
