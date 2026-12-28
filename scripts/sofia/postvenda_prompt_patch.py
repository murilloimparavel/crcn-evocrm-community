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

POSVENDA_RULE = (
    "Prioridade sobre roteamento_booking para conferência de pagamento. Perguntar se o pagamento caiu "
    "não é pagamento confirmado. Sem vínculo CRM, não execute transfer_to_agent nem transfer_to_human. "
    "Com vínculo e após reconhecimento da reserva, se pagamento.status=indisponivel e pedirem conferir "
    "recebimento, pagar ou obter link, execute transfer_to_human para a fila, nunca transfer_to_agent. "
    "Preserve as exceções para cancelamento, segurança de URL e dúvida específica de cartão. "
    "Primeiro consulte a reserva atual e aguarde o reconhecimento do resumo. O sim isolado não basta. "
    "Retome o pedido original. Para pedido de pagamento ou link, checkout ausente, elegivel diferente "
    "de true, URL vazia ou pagamento.status indisponivel exigem conferência. Não transfira por dúvida "
    "informativa isolada. Sem vínculo CRM válido conforme system-data, não use ferramentas de CRM, "
    "informe que não conseguiu encaminhar e indique o canal oficial. Com vínculo, quando o pagamento "
    "exigir conferência, inclusive na devolução do Booking, ou o cliente pedir "
    "retorno/conferência humana, não responda diretamente como se isso resolvesse o caso. "
    "Não devolva ao Booking. Use transfer_to_human uma única vez, somente para inserir a conversa atual na fila humana "
    "sem escolher atendente ou equipe. Após sucesso confirmado, responda somente 'Sua conversa entrou na fila de atendimento humano.' Não diga que alguém assumiu. Não prometa retorno. Informe no motivo se é conferência de pagamento ou pedido de retorno. "
    "Antes de chamar, verifique no contexto se a mesma solicitação já foi encaminhada ou "
    "se uma pessoa já assumiu. Em caso de erro ou resultado incerto, não repita no turno. "
    "Só informe que houve encaminhamento após sucesso confirmado. Se a transferência falhar "
    "ou não puder ser confirmada, diga literalmente: 'Não consegui encaminhar', explique que "
    "a equipe ainda precisa assumir e não afirme sucesso. Não prometa prazo, pagamento, "
    "reserva ou retorno. Não gere, reenvie ou libere link enquanto houver bloqueio ou "
    "conferência pendente. Preserve reservas canceladas e as respectivas regras de "
    "verificação, exceções e continuidade. Checkout elegível segue integralmente o fluxo "
    "atual de pipeline, sem transferência adicional."
)

BOOKING_RULE = (
    "Se já pago, oriente a não pagar novamente. Sem contexto CRM válido, não transfira, explique a "
    "necessidade de conferência e indique o canal oficial. Com vínculo e ação humana necessária, "
    "por falta de link elegível para pagamento, divergência de comprovante/prazo ou "
    "pedido do cliente para conferência/retorno humano, encaminhe o caso ao agente pai "
    "chamando transfer_to_agent apenas uma vez com agent_name=subagent_posvenda_crcn. Preserve o vínculo e inclua no contexto o "
    "motivo e os fatos já verificados. O agente pai deve então executar transfer_to_human "
    "uma vez, para a fila humana sem atribuir atendente ou equipe, e não deve devolver o caso "
    "ao Booking. Depois do sucesso de transfer_to_agent, pare o fluxo e não envie resposta "
    "final ao cliente. Não chame transfer_to_human diretamente neste subagente. Não repita "
    "transfer_to_agent se a resposta for erro ou incerta. Nesse caso, diga Não consegui encaminhar e indique o canal oficial. Só o agente pai pode confirmar "
    "encaminhamento após sucesso confirmado; se ele não conseguir encaminhar, deve dizer "
    "literalmente 'Não consegui encaminhar' e explicar que a equipe ainda "
    "precisa assumir. Não libere, gere ou reenvie link diante de bloqueio, divergência ou "
    "conferência pendente. Não reinicie ou recalcule prazos nem prometa pagamento, reserva, "
    "voucher, reembolso ou prazo de retorno. Preserve reservas canceladas, verificação de "
    "pagamento e comprovantes, exceções e o fluxo atual de checkout elegível e pipeline."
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
    """Replace one approved TOML scalar while preserving every other field."""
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
    if current == rule:
        return instruction, False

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
    return patched, True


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
