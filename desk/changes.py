"""Short-lived Windows directory change queue. Unknown events require a rescan."""
import os
import struct

from check_context import Refused
from desk import files11

if os.name == "nt":
    import ctypes as c
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR

    class Overlapped(c.Structure):
        _fields_ = [("internal", c.c_size_t), ("high", c.c_size_t),
                    ("offset", c.c_uint64), ("event", HANDLE)]

    kernel = c.WinDLL("kernel32", use_last_error=True)

    def api(name, result, *args):
        fn = getattr(kernel, name)
        fn.argtypes, fn.restype = args, result
        return fn

    ptr = c.c_void_p
    open_dir = api("CreateFileW", HANDLE, LPCWSTR, DWORD, DWORD, ptr, DWORD, DWORD, HANDLE)
    watch = api("ReadDirectoryChangesW", BOOL, HANDLE, ptr, DWORD, BOOL, DWORD, ptr, ptr, ptr)
    result = api("GetOverlappedResult", BOOL, HANDLE, ptr, ptr, BOOL)
    cancel = api("CancelIoEx", BOOL, HANDLE, ptr)
    close = api("CloseHandle", BOOL, HANDLE)


def parse(root, buffer, folders):
    found = set()
    pos = 0
    while True:
        if len(buffer)-pos < 12:
            return None
        step, action, size = struct.unpack_from("<III", buffer, pos)
        if (size % 2 or not size or pos+12+size > len(buffer)
                or (step and (step < 12+size or step % 4))):
            return None
        name = buffer[pos+12:pos+12+size].decode("utf-16-le")
        path = root / name
        if not path.is_relative_to(root) or ".." in path.parts or "\0" in name:
            return None
        # A directory rename can affect many descendants. Do not infer file
        # type from a missing path or treat the disappearance of a folder as a note.
        if not any(part.startswith(".") for part in path.relative_to(root).parts):
            if path.suffix.lower() == ".md" and action in (1, 3, 5):
                found.add(path)
            elif action == 3:
                folders.add(path)
            else:
                return None
        if not step:
            return found
        pos += step


class Changes:
    """One pending read per active library. Never follow paths supplied by notifications."""
    def __init__(self, root):
        self.root = root
        self.handle = None
        self.pending = False
        self.buffer = None

    def close(self):
        if self.handle:
            if self.pending:
                cancel(self.handle, c.byref(self.io))
                # Keep the buffer and OVERLAPPED alive until the OS releases them.
                result(self.handle, c.byref(self.io), c.byref(DWORD()), True)
                self.pending = False
            close(self.handle)
            self.handle = None

    def __del__(self):
        self.close()

    def arm(self):
        self.io = Overlapped()
        self.pending = bool(watch(self.handle, self.buffer, len(self.buffer), True, 0x1F,
                                  None, c.byref(self.io), None))
        if not self.pending:
            self.close()

    def take(self):
        if os.name != "nt":
            return None
        try:
            info = files11._folder(self.root, self.root)
            if self.handle and not os.path.samestat(self.identity, info):
                self.close()
            if not self.handle:
                # FILE_LIST_DIRECTORY, share read/write/delete, OPEN_EXISTING,
                # OVERLAPPED | BACKUP_SEMANTICS | OPEN_REPARSE_POINT.
                handle = open_dir(str(self.root), 1, 7, None, 3, 0x42200000, None)
                if handle and handle != HANDLE(-1).value:
                    self.handle, self.identity = handle, info
                    self.buffer = c.create_string_buffer(65536)
                    self.arm()
                return None
            found, folders = set(), set()
            for _ in range(128):
                size = DWORD()
                if not result(self.handle, c.byref(self.io), c.byref(size), False):
                    if c.get_last_error() == 996:  # ERROR_IO_INCOMPLETE
                        if folders - {p for path in found for p in path.parents}:
                            return None
                        return found or None
                    self.close()
                    return None
                self.pending = False
                data = self.buffer.raw[:size.value]
                self.arm()
                paths = parse(self.root, data, folders) if self.pending else None
                if paths is None:
                    return None
                found.update(paths)
            return None
        except (OSError, Refused, ValueError):
            self.close()
            return None
