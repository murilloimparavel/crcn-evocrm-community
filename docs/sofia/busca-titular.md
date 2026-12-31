# Continuidade de reserva por titular

O convite de pré-reserva não atribui a conversa à equipe humana. Após aceite curto, Sofia pede o número da reserva ou o nome completo do titular. O CRM mantém a autoria original. O runtime interrompe o despacho de comentários internos inclusive na retomada de respostas, antes de segmentar o texto.

A busca por identificador continua disponível. Se a plataforma responder RESERVATION_NOT_FOUND, oferecer busca pelo nome do titular e pela entrada. Não tentar variações de código nem declarar que a reserva inexiste. Em uma sessão do CRM com contato e conversa correspondentes, a Sofia e o pós-venda usam a credencial já autorizada da consulta para POST /api/v1/reservations/by-holder. Requer Search API cf0be23 ou compatível, implantada separadamente.

A busca abrange canais diferentes da agência informada. O relatório de entrada da Stays precisa conter uma única reserva ativa compatível com o nome completo. Sem coincidência de telefone, pedir saída. A resposta não inclui valor, identificador, endereço ou voucher. A localização não autoriza divulgar dados, alterar reserva, cobrar nem emitir voucher. Falhas do provedor não equivalem a ausência de reserva.

## Verificação e reversão

Em ambiente isolado, testar convite, aceite, nome, entrada e saída. Conferir também código ausente, telefone divergente, homônimos, resposta atrasada após intervenção humana e ausência de postback para decisões internas. Acompanhar reservation.holder e sofia.internal_reply_blocked. Usar promoção seletiva integrada com ensaio de reversão e recibo. Se necessário, reverter primeiro os módulos integrados ao manifesto anterior e só depois a Search API à imagem anterior. Não reprocessar mensagens antigas.
