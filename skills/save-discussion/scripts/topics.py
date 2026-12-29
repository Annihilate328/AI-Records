"""Read only the requested slice of a unique latest topic. No persisted selection."""
from __future__ import annotations

from hashlib import sha256
import hmac
import re

from associations import _index, options, named
from check_context import RESUME, Refused, _sign, title_only, verify
from library import TOPIC_SCOPE, version_query
from revisions import ID, Window, history, page
from sections import excerpts


def parse_request(text):
    if version_query(text):
        raise Refused("本轮仅限标题或版本操作，未读取章节。")
    continuing = bool(RESUME.match(text))
    target = RESUME.sub("", text, count=1).strip().rstrip("。！!").strip()
    match = re.search(rf"\s+({TOPIC_SCOPE})$", target)
    if not match and not continuing:
        raise Refused("请指定主题及仅结论、仅步骤、决策历程、待处理或完整内容。")
    scope = match[1] if match else "继续讨论"
    name = target[:match.start()].strip() if match else target
    if title_only(text) and not re.fullmatch(r"《[^《》]{1,100}》", name):
        raise Refused("本轮限定标题或未明确正文范围，请按最新编号继续。")
    if (not name or len(name) > 102 or re.search(r"[\r\n？?]", name)
            or re.search(TOPIC_SCOPE, name) or "继续讨论" in name
            or re.fullmatch("[a-fA-F0-9]{5,7}", name) or re.match(rf"{ID}\s+", name)):
        raise Refused("请指定一个明确主题或最新编号，并只选一种阅读范围。")
    return name, scope, continuing


def select(groups, name):
    if re.fullmatch(ID, name):
        found = [d for family in groups.values() for d in family if d.record_id.startswith(name.lower())]
        if len(found) != 1 or groups[found[0].topic_id][-1] != found[0]:
            raise Refused("请用唯一的最新版编号。可通过“版本 编号”核对。")
        return found
    return named([family[-1] for family in groups.values()], name)


def receipt(home, root, resume, base):
    library = sha256(str(root).encode()).hexdigest()
    mac = _sign(home, f"continue:{library}:{resume.checkpoint}:{resume.request}:"
                      f"{base.record_id}:{base.digest}", create=False)
    return f"resume14.{base.record_id}.{mac}"


def resumed_target(home, root, session, groups, continuation):
    mark = session.resume
    if not mark.completed or "会话曾回退" in session.issues:
        raise Refused("继续讨论的回合未完成或会话曾回退，请重新主动指定主题。")
    name, _, _ = parse_request(mark.instruction)
    matches = select(groups, name)
    if len(matches) != 1:
        raise Refused("此前继续讨论的目标不再唯一，请重新按最新编号指定。")
    chosen = matches[0]
    chain, base, _ = history(root, chosen.record_id)
    prior = [d for d in chain if d.record_id != session.request]
    if prior[-1].record_id != chosen.record_id:
        raise Refused("继续讨论的目标已变化，请重新选择。")
    expected = receipt(home, root, mark, base)
    proofs = {continuation} if continuation else mark.receipts
    if not any(hmac.compare_digest(proof, expected) for proof in proofs):
        raise Refused("无法核实上次继续讨论的成功回执或上版已变，请重新继续讨论或明确续存最新编号。")
    return chosen


def read_topic(query: Window, *, root, home):
    session = verify(home, query.activation, action="find")
    name, scope, continuing = parse_request(session.instruction)
    matches = select(_index(root, ""), name)
    if not matches:
        raise Refused("未找到匹配主题，请核实标题、标签或最新版编号。")
    if len(matches) > 1:
        return options(query, matches)
    chosen = matches[0]
    chain, base, _ = history(root, chosen.record_id)
    if (chain[-1].record_id != base.record_id or base.metadata() != chosen.metadata()
            or select(_index(root, ""), name) != matches):
        raise Refused("主题或候选已变化，请重新核对。")
    source = base.body if scope == "完整内容" else excerpts(base.body, scope)
    text, cursor = page(query, source, base.digest)
    result = dict(**base.metadata(), path=str(base.path), view=scope, markdown=text,
                  continuing=continuing, missing=not source, **cursor)
    if continuing and cursor["next_offset"] is None and source:
        result["continuation"] = receipt(home, root, session.resume, base)
    return result
