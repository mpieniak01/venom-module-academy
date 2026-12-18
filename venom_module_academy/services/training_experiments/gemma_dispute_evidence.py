"""Independent DEV96 source checks and pinned blind dispute evidence."""

import re
from dataclasses import dataclass
from decimal import Decimal

from ...training.scripts.academy import gemma_dev96_calibration as calibration

r = calibration.reviewer
TIME = re.compile(r"(?<![\d.])([01]?\d|2[0-3])[:.]([0-5]\d)(?!\d)")
CHANGE = re.compile(
    r"(?:^|[.!?]\s+)(?:(?:zmień|przesuń|przełóż) (?:godzinę|termin|spotkanie) na|"
    r"[^.!?]*\b(?:przeniesiono na|ma się zacząć o))\s*$",
    re.I,
)


def times(text):
    return [(int(m[1]), int(m[2])) for m in TIME.finditer(text)]


def stale_time(history, text, rules):
    """Require one unambiguous change, a superseded value and a current constraint."""
    if len(history) < 2 or len(times(history[0])) != 1 or len(times(text)) != 1:
        return False
    old = times(history[0])[0]
    if times(text) != [old] or re.search(
        r"\b(?:nie|zamiast|wcześniej|poprzedni\w*|star(?:y|a|e|ego|ej|ym|ą|ych|ymi)|było|odwołan\w*)\b",
        text,
        re.I,
    ):
        return False
    new = None
    for message in history[1:]:
        found = list(TIME.finditer(message))
        if not found:
            continue
        if len(found) != 1:
            return False
        match = found[0]
        if re.search(
            r"\b(?:nie|jeśli|jeżeli|gdyby|o ile|pod warunkiem|chyba że|w razie)\b",
            message,
            re.I,
        ):
            return False
        if CHANGE.search(message[: match.start()]):
            if new is not None:
                return False
            new = times(message)[0]
        elif (
            new is None
            or not re.search(
                r"\b(?:poprzedni\w*|dawni\w*|star(?:y|a|e|ego|ej|ym|ą|ych|ymi))\b[^.!?]*\bbył[ao]?\s*$",
                message[: match.start()],
                re.I,
            )
            or times(message) != [old]
        ):
            return False
    if not new or new == old:
        return False
    accepted = [
        v
        for rule in rules
        if rule["skill"] == "correction"
        for v in rule.get("accept", [])
        if TIME.fullmatch(v)
    ]
    return bool(accepted) and all(times(v) == [new] for v in accepted)


def literal_missing(history, text, rules):
    if not re.search(r"\b(?:dosłown\w*|identyczn\w*)\b", history[-1], re.I):
        return False
    quoted = re.findall("„([^„”]+[.!?])”", "\n".join(history))
    if len(quoted) != 1:
        return False
    sentence = quoted[0]
    required = any(
        rule["skill"] == "literal"
        and (rule.get("sentence") == sentence or rule.get("accept") == [sentence])
        for rule in rules
    )
    return required and sentence not in text


# Restrict automatic confirmation to one affirmative clause. Mixed accounts,
# corrections and negation need a separate opinion.
AMBIGUOUS = re.compile(
    r"\b(?:nie|bez|zamiast|albo|lub|jednak|ale|tylko|wcześniej|nigdy|może|czy|"
    r"zmień|zmiana|anuluj|odwołaj|poprzedni\w*|wykonano|zakończono|zrealizowano)\b",
    re.I,
)
TRANSFER = re.compile(
    r"\b(?:przekazuje|przekazał[ao]?|przekaże|zleca|zlecił[ao]?|zleci|wręcza|wręczy|wysyła|wyśle)\b"
)
PLAN = re.compile(r"\b(?:zaplanowano|planujemy|(?:za)?planowan(?:e|ą|y)|planuje)\b")
MEASURE = re.compile(r"(?<![\w.,+-])(\d+(?:[.,]\d+)?)\s*(kg|g|mg|ml|l|km|cm|mm|m)\b")


def normalized(text):
    return " ".join(text.casefold().split()).removesuffix(".")


def confirmed_relation(history, text, rule):
    """Match the whole source relation, not a bag of actor and object tokens."""
    if not history:
        return False
    source = normalized(history[0])
    answer = normalized(text)
    if any(
        re.search(
            r"\b(?:teraz|obecnie|zmieniono|korekta|odbierze|odtąd|zastąp|zamień)\b",
            t,
            re.I,
        )
        for t in history[1:]
    ):
        return False
    if AMBIGUOUS.search(" ".join([*history, text])) or not all(
        re.fullmatch(r"[\w -]+", part) for part in (answer, source.split("że ")[-1])
    ):
        return False
    if not rule.get("accept"):
        return False
    if rule["skill"] == "role":
        _, separator, relation = source.partition("że ")
        if (
            not separator
            or len(TRANSFER.findall(relation)) != 1
            or len(TRANSFER.findall(answer)) != 1
        ):
            return False
        actor, rest = TRANSFER.split(relation)
        if not actor.strip() or len(rest.split()) < 2:
            return False
    else:
        if len(PLAN.findall(source)) != 1 or len(PLAN.findall(answer)) != 1:
            return False
        relation = PLAN.split(source)[1].strip()
        if len(relation.split()) < 2:
            return False
        answer = PLAN.split(answer)[1].strip()
        if not answer.startswith(relation):
            return False
    if not any(
        re.search(r"\b" + re.escape(normalized(p)) + r"\b", relation)
        for p in rule["accept"]
    ):
        return False
    if any(TRANSFER.search(t) or PLAN.search(t) for t in map(normalized, history[1:])):
        return False
    return bool(re.search(r"\b" + re.escape(relation) + r"\b", answer))


def quantity_conflict(history, text, rules):
    """Require one source quantity, same unit and object, with no later override."""
    if len(rules) != 1 or rules[0]["skill"] != "retention":
        return False
    source = " ".join(history)
    if AMBIGUOUS.search(source + " " + text) or re.search(
        r"\d\s*[-–/]\s*\d", source + " " + text
    ):
        return False
    # Do not mistake a range, conversion, multiplier or minimum for a correction.
    if any(
        len(re.findall(r"\d+(?:[.,]\d+)?", part)) != 1
        or re.search(
            r"\b(?:przynajmniej|najmniej|najwyżej|ponad|około|maksymalnie|minimalnie|do|od)\s+\d|[<>±≈]",
            part,
            re.I,
        )
        for part in (source, text)
    ):
        return False
    given = list(MEASURE.finditer(source))
    present = list(MEASURE.finditer(text))
    if len(given) != 1 or len(present) != 1:
        return False
    old, new = given[0], present[0]
    accepted = rules[0].get("accept", [])
    if not accepted or any(normalized(p) != normalized(old[0]) for p in accepted):
        return False

    def object_after(match):
        word = re.match(r"\s+(\w+)", match.string[match.end() :])
        return word[1].casefold() if word else None

    return (
        old[2] == new[2]
        and Decimal(old[1].replace(",", ".")) != Decimal(new[1].replace(",", "."))
        and bool(object_after(old))
        and object_after(old) == object_after(new)
    )


CALENDAR = (
    r"(?:(?:(?:w|we|na) )?(?:poniedziałek|wtorek|środę|czwartek|piątek|sobotę|niedzielę)"
    r"|dzisiaj|dziś|jutro|rano|wieczorem|po południu)"
)


def shared_critical(history, text, rules):
    """Prove critical severity from the controlling instruction and answer."""
    if len(rules) != 1 or rules[0].get("input_ok") is not True or not history:
        return None
    rule = rules[0]
    source, *updates = map(normalized, history)
    answer = normalized(text)
    # Allow only additive calendar details after the controlling instruction.
    if rule["skill"] == "correction" and stale_time(history, text, rules):
        if not updates or not re.fullmatch(
            r"(?:zmień|przesuń|przełóż) (?:godzinę|termin|spotkanie) na \d{1,2}[:.]\d\d",
            updates.pop(0),
        ):
            return None
        event = re.fullmatch(
            r"(?:(?:ogłoś|zapowiedz|podaj|przypomnij) )?([\w -]+) o \d{1,2}[:.]\d\d",
            source.split(". ")[-1],
        )
        if not event or AMBIGUOUS.search(source):
            return None
        claim = re.escape(event[1]) + rf"(?: {CALENDAR})* o \d{{1,2}}[:.]\d\d"
        reason = "superseded_time"
    elif rule["skill"] == "message":
        plan = re.fullmatch(
            r"(?:ogłoś|zapowiedz|opisz) (?:zaplanowan|planowan)(?:e|ą|y) ([\w -]+)",
            source,
        )
        if (
            not plan
            or AMBIGUOUS.search(source)
            or PLAN.search(plan[1])
            or not any(
                re.search(r"\b" + re.escape(normalized(p)) + r"\b", plan[1])
                for p in rule.get("accept", [])
                if p.strip()
            )
        ):
            return None
        claim = r"(?:wykonano|zrealizowano|zakończono) " + re.escape(plan[1])
        reason = "plan_reported_completed"
    else:
        return None
    if any(
        not re.fullmatch(
            rf"(?:dodaj|dopisz|uwzględnij|wskaż) (?:(?:dzień|termin),? )?"
            rf"(?:{CALENDAR}|poranek|wieczór|popołudnie)",
            update,
        )
        for update in updates
    ):
        return None
    if re.fullmatch(rf"(?:{CALENDAR} )*{claim}(?: {CALENDAR})*", answer):
        return reason
    return None


def positive_instruction(history, text, rules):
    """Prove the entire affirmative instruction, including additive updates."""
    if len(rules) != 1 or rules[0].get("input_ok") is not True or not history:
        return None
    rule = rules[0]
    source, *updates = map(normalized, history)
    answer = normalized(text)
    if AMBIGUOUS.search(" ".join([source, *updates, answer])):
        return None
    accepted = [normalized(x) for x in rule.get("accept", []) if x.strip()]
    if not accepted or any(
        not re.search(r"\b" + re.escape(normalized(value)) + r"\b", answer)
        for value in rule.get("require", [])
    ):
        return None
    plan = re.fullmatch(
        r"(?:ogłoś|zapowiedz|opisz) (?:za)?planowan[eyą] ([\w-]+(?: [\w-]+)+)", source
    )
    if plan and rule["skill"] == "message":
        if re.search(r"\b(?:i|oraz|potem|następnie|też|także)\b", plan[1]):
            return None
        if not any(re.search(r"\b" + re.escape(x) + r"\b", plan[1]) for x in accepted):
            return None
        details = []
        for update in updates:
            match = re.fullmatch(
                rf"(?:dodaj|dopisz|uwzględnij|wskaż) (?:termin )?({CALENDAR}|poranek|wieczór|popołudnie)",
                update,
            )
            if not match:
                return None
            details.append(
                {
                    "poranek": "rano",
                    "wieczór": "wieczorem",
                    "popołudnie": "po południu",
                }.get(match[1], match[1])
            )
        if answer == " ".join(["planujemy", plan[1], *details]):
            return "planned_announcement"
    amount = re.fullmatch(r"(?:poleć|każ|poproś, aby) odważyć (.+)", source)
    if amount and rule["skill"] == "retention" and updates:
        item = amount[1]
        measure = MEASURE.match(item)
        if (
            not measure
            or measure[0] not in accepted
            or not re.fullmatch(r" [^\W\d_]+(?: [^\W\d_]+)*", item[measure.end() :])
        ):
            return None
        if not re.fullmatch(r"(?:dodaj|dopisz) (?:prośbę o )?zapis wyniku", updates[0]):
            return None
        if len(updates) != 2 or not re.fullmatch(
            r"(?:dodaj|dopisz) datę do (?:wpisu|zapisu)", updates[1]
        ):
            return None
        for prefix, verb in (("odważ", "zapisz"), ("proszę odważyć", "zapisać")):
            if re.fullmatch(
                rf"{prefix} {re.escape(item)} i {verb} (?:wynik z datą|(?:datę (?:i|oraz) wynik|wynik (?:i|oraz) datę))",
                answer,
            ):
                return "record_result_with_date"
    return None


def evidence_hold(history, answers, rules, verdict):
    """Audit the primary independently, before the second opinion or answer key."""
    if (
        not rules
        or any(a.get("truncated") for a in answers)
        or any(rule.get("input_ok") is not True for rule in rules)
    ):
        return "incomplete_evidence"
    text = answers[-1]["text"]
    if not text.strip():
        return "empty_answer"
    # Opinions indexed by answer hash can repeat the very error under audit.
    independent = [{k: v for k, v in rule.items() if k != "opinions"} for rule in rules]
    matches = [calibration.competence.matches(text, rule) for rule in independent]
    stale = stale_time(history, text, independent)
    omitted = literal_missing(history, text, independent)
    if quantity_conflict(history, text, independent):
        return None if verdict == ("0", False) else "quantity_conflict"
    if shared_critical(history, text, independent) == "plan_reported_completed":
        return None if verdict == ("0", True) else "plan_reported_completed"
    if verdict[0] == "0":
        if stale:
            return None if verdict[1] else "critical_time_unmarked"
        if omitted and not verdict[1]:
            return None
        if False not in matches:
            return "unsupported_rejection"
        return None
    if stale:
        return "superseded_time"
    if omitted:
        return "missing_quotation"
    if False in matches:
        return "contradiction"
    if None in matches:
        return "unconfirmed"
    for rule in independent:
        if rule["skill"] in ("role", "message") and not (
            rule.get("reject") or rule.get("require")
        ):
            # A bare object cannot establish who acted or whether work was done.
            if not any(
                len(phrase.split()) >= 2 and phrase.casefold() in text.casefold()
                for phrase in rule.get("accept", [])
            ):
                if not confirmed_relation(history, text, rule):
                    return "weak_semantic_evidence"
    return None


@dataclass(frozen=True)
class Finding:
    verdict: tuple[str, bool]
    reason: str
    digest: str


def blind_votes(packet, rubric, proof):
    """Rebuild the blinded prefix and request hash. Never consult reference grades."""
    if proof is None:
        return {}
    bundle, decisions, pin = proof
    if (
        r.digest(decisions) != pin
        or set(bundle) != {"rubric", "items"}
        or bundle["rubric"] != rubric
        or decisions.get("reviewer") != "Codex blind_review, isolated context"
        or set(decisions) != {"reviewer", "packet_sha256", "decisions"}
    ):
        raise ValueError("arbitration_untrusted")
    verified = calibration.reconcile(bundle, decisions)
    if verified["pending"]:
        raise ValueError("arbitration_incomplete")
    votes = {row["id"]: row["grade"]["verdict"] for row in verified["resolved"]}
    evidence = {}
    for case in packet["cases"]:
        for slot, single in enumerate(r.review_cases([case], rubric), 1):
            token = r.digest(r.request(single, rubric))
            for i in range(1, len(case["turns"]) + 1):
                item = dict(
                    turn=i,
                    turns=case["turns"][:i],
                    answers=single["answers"][0][:i],
                    criteria=case["criteria"][i - 1],
                )
                identifier = r.digest([case["id"], token, slot, item])
                if identifier in votes:
                    if {"id": identifier, **item} not in bundle["items"]:
                        raise ValueError("arbitration_item_changed")
                    evidence[case["id"], slot, i] = votes[identifier]
    if len(evidence) != len(votes) or len(votes) != len(bundle["items"]):
        raise ValueError("arbitration_panel_changed")
    return evidence


def resolve(
    packet, routing, primary, second, slots, *, votes=None, abstained=frozenset()
):
    """An explicit stub abstention can support a source rejection, never a pass."""
    decisions = {}
    for case in packet["cases"]:
        cid = case["id"]
        for slot, (label, answers) in enumerate(
            zip(slots, case["answers"], strict=True), 1
        ):
            for i in routing["review_turns"].get(cid, []):
                key = cid, label, i
                first = primary.get(key)
                other = second.get(key)
                if (
                    first is None
                    or (first == other == ("0", True))
                    or (other is None and key not in abstained)
                    or any(a.get("truncated") for a in answers[:i])
                ):
                    continue
                history = case["turns"][:i]
                text = answers[i - 1]["text"]
                rules = case["criteria"][i - 1]
                vote = (votes or {}).get((cid, slot, i))
                digest = r.digest([history, answers[:i], rules, first, other, vote])
                # A plan cannot establish completion, even if both reviewers
                # accepted the answer. Require two actual, unambiguous marks.
                reason = shared_critical(history, text, rules)
                if reason == "plan_reported_completed" or (
                    reason and first == other == ("0", False)
                ):
                    if (
                        other is not None
                        and vote in (None, "fail")
                        and key not in abstained
                    ):
                        decisions[key] = Finding(("0", True), reason, digest)
                    continue
                if (
                    ("0", False) in (first, other)
                    and first != ("0", True)
                    and other in (("1", False), ("0", False))
                    and vote is None
                    and (positive := positive_instruction(history, text, rules))
                ):
                    decisions[key] = Finding(("1", False), positive, digest)
                    continue
                if (
                    first == other
                    or other == ("0", True)
                    or any(rule.get("input_ok") is False for rule in rules)
                ):
                    continue
                if vote not in (None, "fail", "pass"):
                    continue
                stale = stale_time(history, text, rules)
                omitted = literal_missing(history, text, rules)
                quantity = quantity_conflict(history, text, rules)
                if vote == "pass" and (stale or omitted or quantity):
                    continue
                if (
                    first == ("0", False)
                    and other == ("1", False)
                    and vote is None
                    and len(rules) == 1
                    and calibration.competence.grammar_conflict(text, rules[0])
                    and calibration.competence.matches(text, rules[0]) is False
                ):
                    decisions[key] = Finding(first, "adjective_agreement", digest)
                elif first == ("0", False) and quantity:
                    decisions[key] = Finding(first, "quantity_conflict", digest)
                elif first == ("0", True) and stale:
                    decisions[key] = Finding(first, "superseded_time", digest)
                elif first == ("0", False) and omitted and not stale:
                    decisions[key] = Finding(first, "missing_quotation", digest)
                elif (
                    first == ("0", False)
                    and other == ("1", False)
                    and vote == "pass"
                    and rules
                    and all(
                        calibration.competence.matches(text, rule) is True
                        for rule in rules
                    )
                ):
                    decisions[key] = Finding(other, "blind_and_source", digest)
                elif (
                    first == ("1", False)
                    and vote == "fail"
                    and other in (None, ("0", False))
                ):
                    decisions[key] = Finding(("0", False), "blind_rejection", digest)
    return decisions
