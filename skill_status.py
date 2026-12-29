"""Check the two manual skills in an independent Codex CLI process."""
from concurrent.futures import Future
import json
import os
from pathlib import Path
import shutil
import subprocess
from threading import Thread


NAMES = ("save-discussion", "find-discussion")


def _cli(cwd):
    # Absolute lookups avoid implicit Windows current-directory search and
    # relative PATH entries. Skip links back into the project as well.
    roots = (Path(__file__).resolve().parent, Path.cwd().resolve(), cwd)
    filename = "codex.exe" if os.name == "nt" else "codex"
    for directory in os.get_exec_path():
        if not os.path.isabs(directory):
            continue
        found = shutil.which(os.path.join(directory, filename))
        if found:
            exe = Path(found).resolve()
            if exe.name.lower() == filename and not any(exe.is_relative_to(root) for root in roots):
                return str(exe)
    return None


def _path(value):
    if not isinstance(value, str) or "\0" in value:
        raise ValueError
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError
    if os.name == "nt" and "~" in str(path) and not str(path).startswith("\\\\"):
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetLongPathNameW(str(path), buf, len(buf))
        if 0 < n < len(buf):
            return Path(buf.value)
    return path


def _record(name, state, message, path=None):
    return dict(name=name, state=state, message=message, path=str(path) if path else "")


def _classify(name, home, skills, errors):
    expected = home/"skills"/name/"SKILL.md"
    if expected in errors:
        return _record(name, "error", "Codex 无法解析该技能，请检查 SKILL.md。")
    matches = [item for item in skills if item["name"] == name or item["path"] == expected]
    if not matches:
        return _record(name, "missing", "独立 Codex 进程在指定目录下未发现该技能。")
    if len(matches) > 1:
        return _record(name, "conflict", "发现重复的技能名称或安装路径，请检查其他副本。")
    skill = matches[0]
    if skill["name"] != name or skill["path"] != expected:
        return _record(name, "conflict", "技能名称或路径与预期的用户级安装不符。")
    if not isinstance(skill.get("enabled"), bool):
        return _record(name, "error", "无法核实技能启用状态。")
    if not skill["enabled"]:
        return _record(name, "disabled", "Codex 已发现该技能，但该技能已禁用。", skill["path"])
    return _record(name, "ready", "独立 Codex 进程已发现该技能，路径正确且已启用。", skill["path"])


def _report(result, cwd, home):
    data = result["data"]
    if not isinstance(data, list) or len(data) != 1 or _path(data[0]["cwd"]) != cwd:
        raise ValueError
    skills, errors = data[0]["skills"], data[0]["errors"]
    if not isinstance(skills, list) or not isinstance(errors, list):
        raise ValueError
    for skill in skills:
        if not isinstance(skill["name"], str) or not skill["name"]:
            raise ValueError
        skill["path"] = _path(skill["path"])
    invalid = {_path(error["path"]) for error in errors}
    return [_classify(name, home, skills, invalid) for name in NAMES]


def _reply(stream, request_id):
    # Ignore notifications, but never accept a reply to another request.
    remaining = 8 * 1024 * 1024
    while remaining:
        line = stream.readline(remaining + 1)
        if not line or len(line) > remaining:
            raise ValueError
        remaining -= len(line)
        msg = json.loads(line.decode("utf-8"))
        if not isinstance(msg, dict) or "error" in msg:
            raise ValueError
        if "id" not in msg and isinstance(msg.get("method"), str) and "result" not in msg:
            continue
        if (type(msg.get("id")) is not int or msg["id"] != request_id or
                "method" in msg or not isinstance(msg.get("result"), dict)):
            raise ValueError
        return msg["result"]
    raise ValueError


def _exchange(writer, reader, cwd, home):
    def send(msg):
        writer.write(json.dumps(msg).encode("utf-8") + b"\n")
        writer.flush()

    send({"id": 1, "method": "initialize", "params": {
        "clientInfo": {"name": "ai_records_status", "version": "1.0"}}})
    if _path(_reply(reader, 1)["codexHome"]) != home:
        raise ValueError
    send({"method": "initialized"})
    send({"id": 2, "method": "skills/list", "params": {"cwds": [str(cwd)], "forceReload": True}})
    return _report(_reply(reader, 2), cwd, home)


def _probe(exe, cwd, home, timeout):
    process = subprocess.Popen(
        [exe, "app-server", "--listen", "stdio://"], cwd=home,
        env=dict(os.environ, CODEX_HOME=str(home)), stderr=subprocess.DEVNULL,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    # Windows pipe reads can block even after a child exits if another
    # process inherited the pipe. Keep both I/O and closure off the caller.
    response = Future()

    def run():
        try:
            with process.stdout, process.stdin:
                result = _exchange(process.stdin, process.stdout, cwd, home)
            response.set_result(result)
        except Exception as error:
            response.set_exception(error)

    try:
        Thread(target=run, daemon=True).start()
        return response.result(timeout)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=1)


def discover(cwd: Path, home: Path, *, timeout=15) -> list[dict]:
    """Return CLI discovery status only. Open sessions may have cached older skills."""
    try:
        cwd, home = cwd.resolve(), home.resolve()
        exe = _cli(cwd)
        if exe:
            return _probe(exe, cwd, home, timeout)
        message = "未找到工程目录外的 Codex CLI，无法核实技能发现状态。"
    except (TimeoutError, subprocess.TimeoutExpired):
        message = "Codex 技能发现检查超时，请稍后重试。"
    except (OSError, ValueError, KeyError, TypeError, RecursionError, subprocess.SubprocessError):
        message = "无法核实 Codex 技能发现状态，请检查本机 CLI、用户目录和工作目录。"
    return [_record(name, "error", message) for name in NAMES]
