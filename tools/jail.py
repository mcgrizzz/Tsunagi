"""
Runs a command where it can't reach this computer: bubblewrap, with the system
folders and what the caller names read-only, no environment but the caller's,
an empty home and, unless asked, no network. tools/recheck.py runs Claude and
whatever it wrote in it.
"""

import os
import struct
import subprocess
import tempfile
from pathlib import Path

SYSTEM = (
    "/etc/alternatives",
    "/etc/ca-certificates",
    "/etc/ld.so.cache",
    "/etc/localtime",
    "/etc/nsswitch.conf",
    "/etc/passwd",
    "/etc/ssl",
)
AUDIT_ARCH_X86_64 = 0xC000003E
X32 = 0x40000000
SOCKET, IO_URING_SETUP = 41, 425
FAMILIES = (1, 2, 10, 16)  # unix, IPv4, IPv6, netlink
KILL, REFUSE, ALLOW = 0x80000000, 0x00050001, 0x7FFF0000


def seccomp():
    """A filter that refuses other socket families: WSL's vsock reaches Windows from any network
    namespace. io_uring opens sockets past a filter, so it's refused too."""
    load, equal, at_least, give = 0x20, 0x15, 0x35, 0x06
    n = len(FAMILIES)
    program = [
        (load, 0, 0, 4),  # the architecture
        (equal, 1, 0, AUDIT_ARCH_X86_64),
        (give, 0, 0, KILL),
        (load, 0, 0, 0),  # the system call
        (at_least, n + 5, 0, X32),
        (equal, n + 2, 0, IO_URING_SETUP),
        (equal, 0, n + 2, SOCKET),
        (load, 0, 0, 16),  # its first argument
        *((equal, n - i, 0, family) for i, family in enumerate(FAMILIES)),
        (give, 0, 0, REFUSE),
        (give, 0, 0, ALLOW),
        (give, 0, 0, KILL),
    ]
    return b"".join(struct.pack("=HBBI", *step) for step in program)


def run(command, *, cwd, read=(), write=(), env=None, net=False, timeout=600, **kw):
    """subprocess.run of `command`. `read` and `write` are paths it sees, at the same place."""
    if os.uname().machine != "x86_64":
        raise OSError("tools/jail.py knows only x86-64's system calls")
    args = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session"]
    args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr"]
    for link in ("bin", "sbin", "lib", "lib64"):
        args += ["--symlink", f"usr/{link}", f"/{link}"]
    for path in SYSTEM:
        args += ["--ro-bind-try", path, path]
    if net:
        args += ["--share-net", "--ro-bind", str(Path("/etc/resolv.conf").resolve())]
        args += ["/etc/resolv.conf"]
    for kind, paths in (("--ro-bind", read), ("--bind", write)):
        for path in paths:
            args += [kind, str(path), str(path)]
    with tempfile.TemporaryFile() as rules:
        rules.write(seccomp())
        rules.seek(0)
        args += ["--seccomp", str(rules.fileno()), "--chdir", str(cwd), "--", *map(str, command)]
        return subprocess.run(
            args,
            # Not --setenv: a sign-in on a command line is in the process list and any traceback.
            env={"PATH": "/usr/bin:/bin", "HOME": "/tmp", **(env or {})},
            pass_fds=[rules.fileno()],
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
            text=True,
            **kw,
        )
