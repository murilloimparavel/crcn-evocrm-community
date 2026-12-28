"""Build private TOML candidates for Sofia post-sales prompt corrections."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any


POSVENDA_NAME = "subagent_posvenda_crcn"
BOOKING_NAME = "subagent_posvenda_booking_crcn"

POSVENDA_FIELD = ("triagem_obrigatoria", "bloqueio_checkout")
BOOKING_FIELD = ("checkout_booking", "sem_link")
BOOKING_TRANSFER_FIELD = ("transferencia", "mensagem")

POSVENDA_PRIORITY = (
    "Primeiro leia o estado atual em system-data. Transferência confirmada ou atendimento humano em curso "
    "prevalece sobre qualquer fala anterior de falha e sobre Fico aguardando. Nesse estado encerre sem "
    "ferramenta nem resposta. Somente enquanto a IA conduz sozinha, pedido explícito de atendente tem "
    "prioridade sobre triagem, reserva, código e voucher. Não peça dados nem consulte a reserva. Se já "
    "encaminhado com sucesso ou assumido, não repita. Com vínculo CRM válido em system-data, execute "
    "transfer_to_human uma vez para a fila sem escolher pessoa ou equipe. Somente após sucesso diga apenas Sua "
    "conversa entrou na fila de atendimento humano. Fico aguardando após falha explícita em turno anterior "
    "mantém esse pedido, tente uma vez no novo turno se ainda estiver com a IA e houver vínculo válido. Não "
    "repita no mesmo turno ou com resultado incerto. Sem vínculo ou em falha, diga somente Não consegui "
    "encaminhar sua conversa para a fila de atendimento humano agora. Nunca redirecione quem pediu atendimento "
    "para WhatsApp, telefone, site ou link, mesmo após erro ou se constarem no histórico. Não acrescente "
    "prazos, assuntos da reserva ou promessas."
)

POSVENDA_RULE = (
    "Prioridade sobre roteamento_booking para conferência de pagamento. Perguntar se o pagamento caiu não é "
    "pagamento confirmado. Sem vínculo CRM, não execute transfer_to_agent nem transfer_to_human. Com vínculo e "
    "após reconhecimento da reserva, se pagamento.status=indisponivel e pedirem conferir recebimento, pagar ou "
    "obter link, execute transfer_to_human para a fila, nunca transfer_to_agent. Preserve as exceções para "
    "cancelamento, segurança de URL e dúvida específica de cartão. Primeiro consulte a reserva atual e aguarde "
    "o reconhecimento do resumo. O sim isolado não basta. Retome o pedido original. Para pedido de pagamento ou"
    " link, checkout ausente, elegivel diferente de true, URL vazia ou pagamento.status indisponivel exigem "
    "conferência. Não transfira por dúvida informativa isolada. Sem vínculo CRM válido conforme system-data, "
    "não use ferramentas de CRM, informe que não conseguiu encaminhar. Com vínculo, quando o pagamento exigir "
    "conferência, inclusive na devolução do Booking, ou o cliente pedir retorno/conferência humana, não "
    "responda diretamente como se isso resolvesse o caso. Não devolva ao Booking. Use transfer_to_human uma "
    "única vez, somente para inserir a conversa atual na fila humana sem escolher atendente ou equipe. Após "
    "sucesso confirmado, responda somente 'Sua conversa entrou na fila de atendimento humano.' Não diga que "
    "alguém assumiu. Não prometa retorno. Informe no motivo se é conferência de pagamento ou pedido de retorno."
    " Antes de chamar, verifique no contexto se a mesma solicitação já foi encaminhada ou se uma pessoa já "
    "assumiu. Em caso de erro ou resultado incerto, não repita no turno. Só informe que houve encaminhamento "
    "após sucesso confirmado. Se a transferência falhar ou não puder ser confirmada, diga literalmente: 'Não "
    "consegui encaminhar', explique que a equipe ainda precisa assumir e não afirme sucesso. Não prometa prazo,"
    " pagamento, reserva ou retorno. Não gere, reenvie ou libere link enquanto houver bloqueio ou conferência "
    "pendente. Preserve reservas canceladas e as respectivas regras de verificação, exceções e continuidade. "
    "Checkout elegível segue integralmente o fluxo atual de pipeline, sem transferência adicional."
)

BOOKING_PRIORITY = (
    "Pedido explícito de atendente tem prioridade sobre triagem, reserva, código e voucher. Não peça dados nem "
    "consulte a reserva. Se já encaminhado com sucesso ou assumido, não repita. Com vínculo CRM válido em "
    "system-data, execute transfer_to_agent uma vez para subagent_posvenda_crcn realizar a transferência humana"
    " e pare sem anunciar sucesso. Fico aguardando após falha explícita em turno anterior mantém esse pedido, "
    "tente uma vez no novo turno se ainda estiver com a IA e houver vínculo válido. Não repita no mesmo turno "
    "ou com resultado incerto. Sem vínculo ou em falha, diga somente Não consegui encaminhar sua conversa para "
    "a fila de atendimento humano agora. Nunca redirecione quem pediu atendimento para WhatsApp, telefone, site"
    " ou link, mesmo após erro ou se constarem no histórico. Não acrescente prazos, assuntos da reserva ou "
    "promessas."
)

BOOKING_RULE = (
    "Se já pago, oriente a não pagar novamente. Sem contexto CRM válido, não transfira, explique a necessidade "
    "de conferência. Com vínculo e ação humana necessária, por falta de link elegível para pagamento, "
    "divergência de comprovante/prazo ou pedido do cliente para conferência/retorno humano, encaminhe o caso ao"
    " agente pai chamando transfer_to_agent apenas uma vez com agent_name=subagent_posvenda_crcn. Preserve o "
    "vínculo e inclua no contexto o motivo e os fatos já verificados. O agente pai deve então executar "
    "transfer_to_human uma vez, para a fila humana sem atribuir atendente ou equipe, e não deve devolver o caso"
    " ao Booking. Depois do sucesso de transfer_to_agent, pare o fluxo e não envie resposta final ao cliente. "
    "Não chame transfer_to_human diretamente neste subagente. Não repita transfer_to_agent no mesmo turno após "
    "erro, nem enquanto o resultado for incerto. Em novo turno, se a mensagem anterior disse Não consegui "
    "concluir o encaminhamento e o cliente disse Fico aguardando, com vínculo CRM e IA ainda ativa, chame "
    "transfer_to_agent para subagent_posvenda_crcn imediatamente, sem resposta textual. Nesse caso, diga Não "
    "consegui encaminhar. Só o agente pai pode confirmar encaminhamento após sucesso confirmado; se ele não "
    "conseguir encaminhar, deve dizer literalmente 'Não consegui encaminhar' e explicar que a equipe ainda "
    "precisa assumir. Não libere, gere ou reenvie link diante de bloqueio, divergência ou conferência pendente."
    " Não reinicie ou recalcule prazos nem prometa pagamento, reserva, voucher, reembolso ou prazo de retorno. "
    "Preserve reservas canceladas, verificação de pagamento e comprovantes, exceções e o fluxo atual de "
    "checkout elegível e pipeline."
)

RULES: dict[str, tuple[tuple[str, str], str]] = {
    POSVENDA_NAME: (POSVENDA_FIELD, POSVENDA_RULE),
    BOOKING_NAME: (BOOKING_FIELD, BOOKING_RULE),
}


class PromptPatchError(ValueError):
    """Raised when private source prompts cannot be patched safely."""


def _get_path(document: dict[str, Any], path: tuple[str, str]) -> Any:
    table, key = path
    try:
        return document[table][key]
    except (KeyError, TypeError) as error:
        raise PromptPatchError(f"Expected TOML field is missing: {table}.{key}") from error


def _replace_toml_string(source: str, path: tuple[str, str], replacement: str) -> str:
    table, key = path
    lines = source.splitlines(keepends=True)
    section = ""
    found: list[int] = []
    section_re = re.compile(r"^\s*\[([^]]+)\]\s*(?:#.*)?(?:\r?\n)?$")
    key_re = re.compile(rf"^(\s*{re.escape(key)}\s*=\s*)(.*?)(\r?\n)?$")
    for index, line in enumerate(lines):
        match = section_re.match(line)
        if match:
            section = match.group(1).strip()
            continue
        if section == table and key_re.match(line):
            found.append(index)
    if len(found) != 1:
        raise PromptPatchError(f"Expected one TOML field: {table}.{key}")

    index = found[0]
    match = key_re.match(lines[index])
    assert match is not None
    try:
        old_value = tomllib.loads(f"value = {match.group(2)}\n")["value"]
    except tomllib.TOMLDecodeError as error:
        raise PromptPatchError(f"Target TOML field is not a single-line value: {table}.{key}") from error
    if not isinstance(old_value, str):
        raise PromptPatchError(f"Target TOML field is not a string: {table}.{key}")
    ending = match.group(3) or ""
    lines[index] = f"{match.group(1)}{json.dumps(replacement, ensure_ascii=False)}{ending}"
    result = "".join(lines)
    try:
        tomllib.loads(result)
    except tomllib.TOMLDecodeError as error:
        raise PromptPatchError(f"Patched instruction is invalid TOML: {table}.{key}") from error
    return result


def patch_instruction(name: str, instruction: str) -> tuple[str, bool]:
    """Update queue priorities and the approved transfer and payment instructions."""
    if name not in RULES:
        raise PromptPatchError(f"Unsupported prompt name: {name!r}")
    try:
        original = tomllib.loads(instruction)
    except tomllib.TOMLDecodeError as error:
        raise PromptPatchError("Source instruction is invalid TOML") from error

    path, rule = RULES[name]
    current = _get_path(original, path)
    if not isinstance(current, str):
        raise PromptPatchError(f"Expected TOML string: {path[0]}.{path[1]}")


    patched = _replace_toml_string(instruction, path, rule)
    updated = tomllib.loads(patched)
    if updated != _replace_document_value(original, path, rule):
        raise PromptPatchError("Patch changed fields outside its declared TOML target")

    if name == BOOKING_NAME:
        # Preserve the parent handoff contract verbatim, including the rule to
        # call transfer_to_agent once and stop without returning to the client.
        before = _get_path(original, BOOKING_TRANSFER_FIELD)
        after = _get_path(updated, BOOKING_TRANSFER_FIELD)
        if before != after:
            raise PromptPatchError("Booking transfer.mensagem must remain unchanged")
    priority = BOOKING_PRIORITY if name == BOOKING_NAME else POSVENDA_PRIORITY
    if "prioridade_fila_humana" not in original:
        patched = "prioridade_fila_humana = " + json.dumps(priority, ensure_ascii=False) + "\n" + patched
    elif original["prioridade_fila_humana"] != priority:
        raise PromptPatchError("Review existing queue priority before replacing it")

    transfer = original.get("transferencia", {})
    if name == POSVENDA_NAME and "como_transferir" in transfer:
        value = transfer["como_transferir"].replace(
            "com o destino configurado e a etiquetagem aplicável", "somente para a fila compartilhada sem atribuição"
        ).replace(" e indique o canal oficial quando necessário", "")
        patched = _replace_toml_string(patched, ("transferencia", "como_transferir"), value)
    if name == BOOKING_NAME and "gatilhos" in transfer:
        trigger = "Fico aguardando após falha declarada no turno anterior"
        if trigger not in transfer["gatilhos"]:
            anchor = 'gatilhos = ["pedido explícito de humano",'
            if patched.count(anchor) != 1:
                raise PromptPatchError("Review Booking triggers")
            patched = patched.replace(anchor, anchor + ' "' + trigger + '",')
        message = transfer["mensagem"].replace(
            "Nos gatilhos acima, quando houver uma operação concreta a encaminhar e o contexto CRM estiver presente,",
            "O pedido de atendente já é uma operação concreta, mesmo sem reserva identificada. "
            "A frase Não consegui concluir o encaminhamento no histórico confirma falha anterior e não é resultado incerto. "
            "Fico aguardando renova o pedido no novo turno. Nos gatilhos acima, com contexto CRM e sem transferência "
            "confirmada ou atendimento humano em curso,"
        )
        patched = _replace_toml_string(patched, BOOKING_TRANSFER_FIELD, message)
    tomllib.loads(patched)
    return patched, patched != instruction


def _replace_document_value(
    document: dict[str, Any], path: tuple[str, str], value: str
) -> dict[str, Any]:
    result = json.loads(json.dumps(document))
    result[path[0]][path[1]] = value
    return result


def build_candidates(source_jsonl: Path, private_dir: Path) -> tuple[Path, Path]:
    """Write two chmod-0600 TOML candidates without changing the JSONL source."""
    records: dict[str, str] = {}
    for line_number, line in enumerate(source_jsonl.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise PromptPatchError(f"Invalid JSONL record at line {line_number}") from error
        name, instruction = record.get("name"), record.get("instruction")
        if name in RULES and isinstance(instruction, str):
            if name in records:
                raise PromptPatchError(f"Duplicate private prompt record for {name}")
            records[name] = instruction
    if set(records) != set(RULES):
        raise PromptPatchError("Private source must contain exactly the two expected prompt records")

    private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    outputs = []
    for name, filename in (
        (POSVENDA_NAME, "candidate-posvenda.toml"),
        (BOOKING_NAME, "candidate-booking.toml"),
    ):
        patched, _ = patch_instruction(name, records[name])
        output = private_dir / filename
        temporary = output.with_name(f".{output.name}.tmp")
        temporary.write_text(patched, encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(output)
        output.chmod(0o600)
        outputs.append(output)
    return outputs[0], outputs[1]
