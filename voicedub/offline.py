"""Disable network access before importing ML code. Linux adds a kernel-level filter."""

import ctypes as c
import errno
import os
import socket
import sys

from .i18n import tr


def _deny_outbound(event, args):
    if event == "socket.__new__":
        if args[1] in (socket.AF_INET, socket.AF_INET6):
            raise PermissionError(tr("配音期间已关闭 Python 网络连接。"))
    elif event in (
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
        "socket.connect",
        "socket.sendto",
        "socket.sendmsg",
    ):
        raise PermissionError(tr("配音期间已关闭 Python 网络连接。"))


def isolate():
    if sys.platform not in ("linux", "win32"):
        raise RuntimeError(tr("当前系统不支持此配音引擎。"))
    if "torch" in sys.modules or "onnxruntime" in sys.modules:
        raise RuntimeError(tr("必须先完成离线限制，再导入模型。"))
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        MODELSCOPE_OFFLINE="1",
        DO_NOT_TRACK="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        GRADIO_ANALYTICS_ENABLED="False",
        TOKENIZERS_PARALLELISM="false",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="6",
    )
    if sys.platform == "win32":
        # CPython network calls only. This does not sandbox native DLLs.
        sys.addaudithook(_deny_outbound)
        try:
            socket.socket(socket.AF_INET).close()
        except PermissionError:
            return
        raise RuntimeError(tr("Python 离线保护未生效，已停止合成。"))
    try:
        lib = c.CDLL("libseccomp.so.2")
    except OSError as e:
        raise RuntimeError(tr("缺少 libseccomp2，无法隔离网络，已停止合成。")) from e

    class Condition(c.Structure):
        _fields_ = [("arg", c.c_uint), ("op", c.c_int), ("a", c.c_uint64), ("b", c.c_uint64)]

    lib.seccomp_init.argtypes = [c.c_uint32]
    lib.seccomp_init.restype = c.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = c.c_int
    lib.seccomp_rule_add_array.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(Condition)]
    lib.seccomp_load.argtypes = [c.c_void_p]
    lib.seccomp_release.argtypes = [c.c_void_p]
    lib.seccomp_release.restype = None
    allow = 0x7FFF0000
    deny = 0x50000 | errno.EPERM
    ctx = lib.seccomp_init(allow)
    if not ctx:
        raise RuntimeError(tr("无法初始化离线保护。"))

    def check(rc):
        if rc < 0:
            raise RuntimeError(tr("离线保护不可用，已停止处理录音。") + os.strerror(-rc))

    try:
        # SCMP_CMP_NE = 1. Only AF_UNIX can be opened by this process and its children.
        net = Condition(0, 1, socket.AF_UNIX, 0)
        nr = lib.seccomp_syscall_resolve_name(b"socket")
        check(nr)
        check(lib.seccomp_rule_add_array(ctx, deny, nr, 1, c.byref(net)))
        nr = lib.seccomp_syscall_resolve_name(b"io_uring_setup")
        if nr >= 0:
            check(lib.seccomp_rule_add_array(ctx, deny, nr, 0, None))
        check(lib.seccomp_load(ctx))
    finally:
        lib.seccomp_release(ctx)
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            s = socket.socket(family, socket.SOCK_STREAM)
        except PermissionError:
            continue
        s.close()
        raise RuntimeError(tr("离线保护未生效，已停止合成。"))
