"""Read host capabilities for the pinned Monad deployment's normal runtime paths."""
import ctypes
import errno
import json
import os
from pathlib import Path
import platform
import shutil

if platform.machine() != "x86_64":
    raise RuntimeError("the io_uring_setup syscall probe below is for x86-64 Linux")
# Ordinary two-entry empty ring, with Linux's zero-initialized io_uring_params.
# No I/O request is submitted. A successful file descriptor is closed immediately.
libc = ctypes.CDLL(None, use_errno=True)
params = ctypes.create_string_buffer(120)
fd = libc.syscall(425, 2, ctypes.byref(params))
if fd >= 0:
    os.close(fd)
    uring = {"created": True}
else:
    number = ctypes.get_errno()
    uring = {"created": False, "errno": number, "name": errno.errorcode.get(number), "message": os.strerror(number)}

def read(path):
    p = Path(path)
    return {"value": p.read_text().strip() if p.is_file() else None, "writable": os.access(p, os.W_OK)}

settings = ["/sys/fs/cgroup/cpu.max", "/sys/fs/cgroup/memory.max",
            "/sys/devices/system/node/node0/hugepages/hugepages-1048576kB/nr_hugepages",
            "/sys/devices/system/node/node0/hugepages/hugepages-2048kB/nr_hugepages"]
settings.extend("/proc/sys/net/core/" + key for key in ["rmem_max", "rmem_default", "wmem_max", "wmem_default"])
print(json.dumps({"kernel": platform.release(), "machine": platform.machine(), "allowed_cpus": sorted(os.sched_getaffinity(0)),
                  "required_settings": {k: read(k) for k in settings}, "io_uring_setup": uring,
                  "hugetlbfs": any(" - hugetlbfs " in s for s in Path("/proc/self/mountinfo").read_text().splitlines()),
                  "devices_visible": sorted(p.name for p in Path("/dev").glob("nvme*")),
                  "workspace_free_bytes": shutil.disk_usage(".").free,
                  "compiler_tools": {k: shutil.which(k) for k in ("gcc-15", "g++-15", "clang-19", "cmake", "liburing-config")}},
                 indent=2))
