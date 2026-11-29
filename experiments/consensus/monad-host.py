#!/usr/bin/env python3
"""Read the preconditions of the pinned Monad node's documented launch path."""
import json
import os
import platform
import shutil
from pathlib import Path


def kernel(path):
    p = Path('/proc/sys') / path
    return {'value': p.read_text().strip() if p.exists() else None, 'writable': os.access(p, os.W_OK)}


print(json.dumps({
    'consensus_source': '4d03eac861510cb0c09f80221e55b5ac430d09d0',
    'execution_submodule': '833104bca023e02e7fa6fce0a47626c5b91c3372',
    'machine': platform.machine(),
    'kernel': platform.release(),
    'cpu_quota': Path('/sys/fs/cgroup/cpu.max').read_text().strip(),
    'memory_limit_bytes': Path('/sys/fs/cgroup/memory.max').read_text().strip(),
    'tools': {name: shutil.which(name) for name in ('gcc-15', 'g++-15', 'clang-19', 'cmake', 'docker')},
    'kernel_settings': {key: kernel(key) for key in ('vm/nr_hugepages', 'net/core/rmem_max', 'net/core/rmem_default', 'net/core/wmem_max', 'net/core/wmem_default')},
    'hugepage_filesystem': Path('/dev/hugepages').is_mount(),
}, indent=2))
