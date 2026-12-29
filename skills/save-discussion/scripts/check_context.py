"""On-demand checks for the current local Codex turn. Never print transcript text."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

VERSION = "1.5.0"
RELOAD = ("Skill 与 MCP 服务版本不一致或当前会话尚未加载新版工具。"
          "请完全退出并重新启动 Codex，重新打开对话后再主动调用。"
          "若仍有提示，请核对两个 Skill 和本机 MCP 安装。")
MAX_LINE = 16 * 1024 * 1024
MAX_SCAN = 256 * 1024 * 1024
COMMANDS = {
    action: re.compile(
        rf"^(?:\${action}-discussion|\[\${action}-discussion\]\((?:[^()\r\n]|\([^()\r\n]*\)){{1,1024}}\))"
        r"(?=$|[\s，。！、：,:!])"
    ) for action in ("save", "find")
}
PICKER_LABELS = {"save": "保存本次讨论", "find": "查找历史记录"}


def installation_paths(expected):
    yield expected
    if os.name == "nt" and expected.is_absolute() and not str(expected).startswith("\\\\"):
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(str(expected), buf, len(buf))
        if 0 < n < len(buf):
            yield Path(buf.value)


def command_match(action: str, text: str, home: Path):
    """Display labels are commands only in a $ picker link to this user's exact skill."""
    direct = COMMANDS[action].match(text)
    if direct or not text.startswith("[$" + PICKER_LABELS[action] + "]("):
        return direct
    target = home/"skills"/f"{action}-discussion"/"SKILL.md"
    if not target.is_absolute():
        return None
    # Use only a literal comparison. Never open or resolve a link supplied in a message.
    label = re.escape("[$" + PICKER_LABELS[action] + "](")
    suffix = "(?:" + "|".join(re.escape(p.as_posix() + ")") for p in installation_paths(target)) + ")"
    prefix = text[:len(str(target)) + len(PICKER_LABELS[action]) + 7]
    return re.match(label + suffix + r"(?=$|[\s，。！、：,:!])", prefix.replace("\\", "/"), re.I)


NEGATIVE = re.compile(r"^(?:[，,：:\s]*(?:不要|不用|别|禁止|取消|先不|不必|无需|仅测试|只测试|仅预览|只预览|怎么|如何|是什么|能否|可以吗|举例|示例|只是|只总结|仅总结|help\b|preview\b|do not\b|don't\b))", re.I)


class Refused(Exception):
    """Safe for the UI. Never include untrusted input in a reason."""


# Scope and veto markers apply to the entire request, even across intervening words.
VETO = re.compile(r"不要|不许|不可|不能|不准|不允|不需|不必|不用|不想|不希望|不得|不再|先不|暂不|暂缓|"
                  r"不(?:读|看|查|搜|写|存|保存|记录|归档|展示|显示|返回|含|给|附|带|提供|公开|透露|打开|访问|输出)|"
                  r"不愿|不打算|不同意|不让|禁止|拒绝|无需|勿|莫要|(?<![区别特识类性级鉴差])别(?!名)|停止|放弃操作")
BODY = re.compile(r"正文|内容|摘要|片段|原文|内文|详情|全文|段落|摘录|细节|预览")


def compact(text: str):
    return re.sub(r"[\s\u200b-\u200d\ufeff]+", "", unicodedata.normalize("NFKC", text)).lstrip(",:")


def title_only(instruction: str) -> bool:
    text = compact(instruction)
    # Prefer a smaller result when the user mentions titles or limits body access.
    if re.search(r"标题|题目|目录|文件名|记录名|题名|元数据|列表|清单", text):
        return True
    if re.search(r"只|仅|限于|就给|光看", text) and re.search(r"名字|名称|编号|日期|标签|候选", text):
        return True
    if BODY.search(text) and re.search(r"不|勿|禁止|无需|拒绝|别|免去|省略|去掉|隐藏|排除|跳过", text):
        return True
    return bool(re.search(r"\b(?:titles?|metadata|names? only|no (?:body|content|snippets?))\b", instruction, re.I))


def check_intent(body: str, action: str):
    """An ambiguous request cannot grant access by default."""
    text = compact(body)
    if (re.search(r"取消|撤回|撤销|撤消|作废|演示|仅测试|只测试|预览|仅总结|只总结|"
                  r"(?:^|请|麻烦)(?:问一下|问)?(?:如何使用|怎么用|用法|帮助)", text)
            or (action == "save" and text.endswith("?"))
            or re.search(r"\b(?:cancel|preview|dry[ -]?run|do not|don['’]t|never|no (?:save|saving|search))\b", body, re.I)):
        raise Refused("本轮包含取消、咨询或仅预览的要求，未授权操作。")
    if not VETO.search(text):
        return
    # An explicit request to omit body text can still authorize a title-only lookup.
    if (action == "find" and title_only(text) and BODY.search(text)
            and not re.search(r"资料库|数据库|文档库|检索|查找|查询|搜索|查库|搜库|访问", text)):
        return
    raise Refused("指令中有否定或范围不清的要求，未授权操作。请用明确的手动指令重新指定。")


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))


def regular(path: Path, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    mode = stat.S_ISDIR if directory else stat.S_ISREG
    if (not mode(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or (not directory and info.st_nlink != 1)):
        raise Refused("目录或文件不是普通的本机路径。")
    return info


def locate(home: Path, thread: str) -> Path:
    uid = UUID(thread)
    if str(uid) != thread or uid.version != 7:
        raise Refused("无法确认当前本机会话。")
    instant = datetime.fromtimestamp((uid.int >> 80) / 1000, timezone.utc)
    dates = {d + timedelta(days=n) for d in (instant.date(), instant.astimezone().date())
             for n in (-1, 0, 1)}
    root = (home / "sessions").resolve(strict=True)
    matches = []
    for day in dates:
        folder = root
        try:
            for part in day.strftime("%Y/%m/%d").split("/"):
                folder /= part
                regular(folder, True)
        except FileNotFoundError:
            continue
        matches.extend(folder.glob(f"rollout-*-{thread}.jsonl"))
    if len(matches) != 1:
        raise Refused("无法唯一定位当前会话的本机记录。")
    regular(matches[0])
    return matches[0]


RESUME = re.compile(r"^继续讨论(?:\s|$)")
RECEIPT = r"resume14\.[a-f0-9]{32}\.[a-f0-9]{32}"


@dataclass
class Resume:
    instruction: str
    checkpoint: str
    position: int
    saves: int
    request: str
    completed: bool = False
    receipts: set[str] = field(default_factory=set)


@dataclass
class Evidence:
    thread: str
    turn: str = ""
    request: str = ""
    date: str = ""
    key: str = field(default="", repr=False)
    questions: int = 0
    answers: int = 0
    chars: int = 0
    first: str = field(default="", repr=False)
    last: str = field(default="", repr=False)
    command: str = field(default="", repr=False)
    instruction: str = field(default="", repr=False)
    issues: set[str] = field(default_factory=set)
    recipe_only: bool = False
    tutorial_only: bool = False
    require_history: bool = False
    fragment_only: bool = False
    # Only the current session is inspected. Keep message text in memory for
    # coverage anchors, never in the link index, reports or the Markdown header.
    dialogue: list[str] = field(default_factory=list, repr=False)
    marks: dict[str, tuple[str, int]] = field(default_factory=dict, repr=False)
    checkpoint: str = ""
    incremental: bool = False
    total_questions: int = 0
    resume: Resume | None = field(default=None, repr=False)
    resumed: bool = False
    resume_count: int = 0

    @property
    def thread_key(self):
        return hashlib.sha256(("ai-record/thread/v1:" + self.thread).encode()).hexdigest()

    def since(self, record_id, checkpoint):
        mark = self.marks.get(record_id)
        if not mark or mark[0] != checkpoint:
            return False
        self.narrow(mark[1])
        return True

    def narrow(self, position):
        messages = self.dialogue[position:]
        self.incremental = True
        self.questions = len(messages)
        self.first = messages[0] if messages else ""
        self.last = messages[-1] if messages else ""

    @property
    def long(self):
        # Coverage anchors may be narrowed to one update. The long-dialogue
        # warning always applies to the whole conversation.
        return max(self.total_questions, self.questions) >= 20 or self.chars >= 40_000

    def report(self):
        return dict(activation=self.key, prior_user_messages=self.questions,
                    prior_final_answers=self.answers, long=self.long,
                    recipe_only=self.recipe_only, tutorial_only=self.tutorial_only,
                    require_history=self.require_history, fragment_only=self.fragment_only,
                    warnings=sorted(self.issues))


def completed_message(data, thread, turn, home):
    """Normalize the local Codex item envelope. Never use model input or tool output as a user turn."""
    item = data.get("item") or {}
    kind = item.get("type")
    if kind not in ("UserMessage", "AgentMessage"):
        return None
    if not turn or data.get("thread_id") != thread or data.get("turn_id") != turn:
        raise Refused("无法核对消息所属的会话或回合。")
    parts = item.get("content")
    if not isinstance(parts, list) or not all(isinstance(p, dict) for p in parts):
        raise Refused("无法核对本轮消息结构。")
    if kind == "AgentMessage":
        message = "\n".join(p["text"] for p in parts if p.get("type") == "Text")
        return dict(type="agent_message", message=message, phase=item.get("phase"))

    selected = [p for p in parts if p.get("type") == "skill"]
    message = "\n".join(p["text"] for p in parts if p.get("type") == "text").strip()
    eligible = all(p.get("type") in ("text", "skill") for p in parts)
    if selected:
        # A structured selection must identify this installation, never an arbitrary
        # path pasted alongside the command. Preserve non-command text as history.
        name = selected[0].get("name")
        action = {"save-discussion": "save", "find-discussion": "find"}.get(name)
        if action and len(selected) == 1:
            expected = home/"skills"/name/"SKILL.md"
            eligible &= Path(selected[0].get("path", "")) in installation_paths(expected)
            if eligible and not message:
                message = "$" + name
            eligible &= bool(command_match(action, message, home))
        else:
            eligible = False
    return dict(type="user_message", message=message, eligible=eligible)


def _inspect(path: Path, thread: str, action: str, home: Path, *, external=False) -> Evidence:
    result = Evidence(thread)
    found_header = active = False
    stamp = ""
    pending = False
    previous_user = ""
    previous_eligible = False
    last_message = None
    prior_turn = ""
    transcript = hashlib.sha256()
    last_save = None
    resuming = False
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        if before.st_size > MAX_SCAN:
            raise Refused("会话记录超出本轮校验上限，未执行保存。")
        while stream.tell() < before.st_size:
            line = stream.readline(MAX_LINE + 1)
            if len(line) > MAX_LINE or not line.endswith(b"\n"):
                raise Refused("会话记录过大或仍在写入，请稍后重试。")
            row = json.loads(line)
            kind, data = row["type"], row.get("payload") or {}
            if kind == "session_meta":
                if found_header or data.get("id") != thread:
                    raise Refused("会话身份不匹配。")
                found_header = True
                if data.get("forked_from_id") or data.get("forked_from"):
                    result.issues.add("分支会话，早期上下文可能不全")
            if not found_header:
                raise Refused("未找到会话标识。")
            if kind == "compacted":
                result.issues.add("检测到上下文压缩")
            # Only look for a signed tool receipt during the explicit continue turn.
            # Never replay a tool request, a quoted message, or an assistant answer.
            if resuming and data.get("type") in ("function_call_output", "custom_tool_call_output",
                                                  "mcp_tool_call_end"):
                result.resume.receipts.update(re.findall(RECEIPT, line.decode("utf-8")))
            if kind != "event_msg":
                continue
            event = data.get("type")
            modern = event == "item_completed"
            if modern:
                data = completed_message(data, thread, result.turn, home)
                if data is None:
                    continue
                event = data["type"]
            if event in ("user_message", "agent_message"):
                identity = (result.turn, event, data.get("message"), data.get("phase"))
                if last_message == (not modern, identity):
                    # A transition build may emit both formats for one message.
                    if event == "user_message" and not data.get("eligible", True):
                        raise Refused("同一消息的技能选择信息不一致。")
                    last_message = None
                    continue
                last_message = (modern, identity)
            if event in ("task_started", "turn_started"):
                resuming = False
                result.turn = data.get("turn_id", "")
                result.command = ""
                active = True
            elif event in ("task_complete", "turn_complete", "turn_aborted"):
                if resuming:
                    result.resume.completed = event != "turn_aborted"
                resuming = False
                active = False
                if event == "turn_aborted":
                    result.issues.add("存在中断的回合")
            elif event in ("context_compacted", "thread_rolled_back"):
                result.issues.add("检测到上下文压缩" if event == "context_compacted" else "会话曾回退")
                if event == "thread_rolled_back":
                    active = False
            elif event == "user_message":
                resuming = False
                msg = data.get("message")
                if not isinstance(msg, str):
                    raise Refused("无法核对本轮用户消息。")
                if previous_user:
                    if last_save:
                        result.marks[last_save] = (result.checkpoint, len(result.dialogue))
                    elif not previous_eligible or not command_match("find", previous_user, home):
                        result.dialogue.append(previous_user)
                    if pending:
                        result.issues.add("部分用户消息未找到对应的最终答复")
                    if prior_turn == result.turn:
                        result.issues.add("同一回合有追加消息")
                    if not result.questions:
                        result.first = previous_user
                    result.questions += 1
                    result.chars += len(previous_user)
                    result.last = previous_user
                previous_user = msg.strip()
                previous_eligible = data.get("eligible", True) is True
                prior_turn = result.turn
                result.command = previous_user
                stamp = row.get("timestamp", "")
                identity = json.dumps([thread, prior_turn, stamp, previous_user], ensure_ascii=False)
                transcript.update(b"\x00user:" + hashlib.sha256(identity.encode()).digest())
                last_save = None
                if previous_eligible and command_match("save", previous_user, home):
                    last_save = hashlib.sha256(identity.encode()).hexdigest()[:32]
                    result.checkpoint = transcript.hexdigest()
                find = previous_eligible and command_match("find", previous_user, home)
                if find and RESUME.match(command := previous_user[find.end():].strip()):
                    resuming = active and bool(result.turn)
                    result.resume_count += 1
                    result.resume = Resume(command, transcript.hexdigest(), len(result.dialogue),
                                           len(result.marks), hashlib.sha256(identity.encode()).hexdigest()[:32])
                pending = True
            elif event == "agent_message" and data.get("phase") in (None, "final_answer"):
                transcript.update(b"\x00answer:" + hashlib.sha256((data.get("message") or "").encode()).digest())
                if pending:
                    result.answers += 1
                    pending = False
                result.chars += len(data.get("message") or "")
        after = regular(path)
        if not os.path.samestat(before, after) or after.st_size < before.st_size:
            raise Refused("会话记录在检查时发生变化。")
    match = command_match(action, result.command, home)
    if not (found_header and active and result.turn and prior_turn == result.turn and previous_eligible and match):
        raise Refused(f"需要在当前回合消息开头主动调用 ${action}-discussion。")
    body = result.command[match.end():].strip()
    if re.match(r"^(?:自检|检查技能|--check\b)", compact(body), re.I):
        raise Refused("本轮为技能自检，未授权查询或写入。仅核对技能入口和工具版本。")
    result.instruction = body
    result.total_questions = result.questions
    if action == "find":
        check_intent(body, action)
        if not body or re.search(r"^(?:用法|帮助|help\b|--help|[?？])", body, re.I):
            raise Refused("请主动指定要查找的关键词、标签、类型或记录编号。")
    else:
        if external:
            check_intent(body, "save")
            if not re.fullmatch(r"保存ChatGPT对话[ \t]+[^\r\n]+", body):
                raise Refused("请明确指定一条 ChatGPT 对话。")
        elif "保存ChatGPT对话" in compact(body):
            raise Refused("指定 ChatGPT 对话须使用外部导入入口。")
        else:
            _validate_save(body, result)
    dt = datetime.fromisoformat(stamp)
    if dt.tzinfo is None:
        raise Refused("无法确定本轮请求的时间。")
    result.date = dt.astimezone().isoformat(timespec="seconds")
    identity = json.dumps([thread, result.turn, stamp, result.command], ensure_ascii=False)
    result.request = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
    return result


def _validate_save(body: str, result: Evidence):
    text = compact(body)
    only = r"(?:仅|只)(?:要|需|想|需要)?(?:保存|存|记录|保留|整理)?"
    final = only + r"(?:最终的?|最后的|当前的|确定的)?"
    result.recipe_only = bool(re.search(final + r"(?:配方|食谱)", text))
    result.tutorial_only = bool(re.search(final + r"教程", text))
    result.require_history = bool(re.search(r"(?<!不)(?:保留|保存|整理)(?:完整的?)?讨论历程", text))
    result.fragment_only = bool(re.search(only + r"关于.+?的讨论", text))
    intent = re.sub(r"不保存(?:讨论|过程|原文|全文|聊天|历史)", "", body) if result.recipe_only else body
    check_intent(intent, "save")
    if (NEGATIVE.search(intent) or re.search(r"^(?:usage|example|test|dry[- ]?run|--help|用法|测试|演示|[？?])", body, re.I)):
        raise Refused("本轮包含取消、咨询或仅预览的要求，未写入。")
    if not result.dialogue:
        raise Refused("本次调用前没有可整理的历史问答。")


def _sign(home: Path, payload: str, *, create: bool) -> str:
    # This random per-user key is created only after a verified explicit request.
    # No transcript, record text, thread id or pending grant is persisted here.
    keyfile = home / "save-discussion.guard"
    try:
        if create:
            try:
                fd = os.open(keyfile, os.O_WRONLY | os.O_EXCL | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as fp:
                    fp.write(secrets.token_bytes(32))
        info = regular(keyfile)
        with keyfile.open("rb") as fp:
            if not os.path.samestat(info, os.fstat(fp.fileno())):
                raise Refused("本机调用凭据不可用。")
            secret = fp.read(33)
        if len(secret) != 32:
            raise Refused("本机调用凭据不可用。")
    except OSError:
        raise Refused("未取得本轮手动调用凭据。") from None
    return hmac.digest(secret, payload.encode("ascii"), "sha256").hex()[:32]


def inspect_session(home: Path, thread: str, *, action: str = "save") -> Evidence:
    try:
        current = _inspect(locate(home, thread), thread, action, home)
        payload = f"{thread}.{current.request}"
        current.key = payload + "." + _sign(home, action + ":" + payload, create=True)
        return current
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise Refused("无法完整校验当前本机会话，未授权操作。") from None


def verify(home: Path, activation: str, *, action: str = "save") -> Evidence:
    if not re.fullmatch(r"[a-f0-9-]{36}\.[a-f0-9]{32}\.[a-f0-9]{32}", activation):
        raise Refused("缺少有效的手动调用凭据。")
    payload, mac = activation.rsplit(".", 1)
    if not hmac.compare_digest(mac, _sign(home, action + ":" + payload, create=False)):
        raise Refused("本轮手动调用凭据不正确。")
    current = inspect_session(home, activation.split(".")[0], action=action)
    if current.key != activation:
        raise Refused("请求已过期或用户消息已变化，请重新主动调用。")
    return current


def checked_action(args):
    # Older skill instructions do not pass a server version. Warn before any
    # conversation lookup or credential creation, even if the host kept them loaded.
    if len(args) < 2 or args[-2:] != ["--mcp-version", VERSION]:
        raise Refused(RELOAD)
    if args[:-2] not in ([], ["--find"]):
        raise Refused("调用参数无效。")
    return "find" if args[:-2] else "save"


if __name__ == "__main__":
    try:
        action = checked_action(sys.argv[1:])
        session = inspect_session(codex_home(), os.getenv("CODEX_THREAD_ID", ""), action=action)
        report = {"activation": session.key, "operation": "find"} if action == "find" else session.report()
        print(json.dumps(report, ensure_ascii=False))
    except Refused as error:
        print(json.dumps({"refused": str(error)}, ensure_ascii=False))
        sys.exit(2)
