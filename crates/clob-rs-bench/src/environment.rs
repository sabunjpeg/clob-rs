use clob_rs_core::{canonical_bytes, digest_bytes};
use serde_json::{Value, json};
use std::{fs, process::Command};

fn output(program: &str, args: &[&str]) -> Option<String> {
    let output = Command::new(program).args(args).output().ok()?;
    output
        .status
        .success()
        .then(|| String::from_utf8_lossy(&output.stdout).trim().to_owned())
}

fn line(path: &str, prefix: &str) -> Option<String> {
    fs::read_to_string(path)
        .ok()?
        .lines()
        .find_map(|s| s.strip_prefix(prefix).map(|s| s.trim().to_string()))
}

// Hash versioned inputs and new, unignored crate sources, including local edits.
// Paths and individual digests are encoded as a sorted JSON array of pairs.
fn source_digest() -> Option<String> {
    let output = Command::new("git")
        .args([
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            "Cargo.toml",
            "Cargo.lock",
            "rust-toolchain.toml",
            "crates",
        ])
        .output()
        .ok()?;
    if !output.status.success() {
        return None;
    }
    let paths = std::str::from_utf8(&output.stdout).ok()?;
    let mut entries = Vec::new();
    for path in paths.split_terminator('\0') {
        if std::path::Path::new(path).exists() {
            entries.push((path, digest_bytes(&fs::read(path).ok()?)));
        }
    }
    entries.sort_unstable();
    (!entries.is_empty()).then(|| digest_bytes(&canonical_bytes(&entries)))
}

pub fn metadata() -> Value {
    json!({
        "git_revision": output("git", &["rev-parse", "HEAD"]),
        "git_dirty": output("git", &["status", "--porcelain"]).map(|s| !s.is_empty()),
        "source_sha256": source_digest(),
        "rustc": output("rustc", &["-Vv"]),
        "cargo": output("cargo", &["-V"]),
        "profile": "release",
        "executable_sha256": std::env::current_exe().ok().and_then(|p| fs::read(p).ok()).map(|bytes| digest_bytes(&bytes)),
        "cpu_affinity": line("/proc/self/status", "Cpus_allowed_list:"),
        "os": line("/etc/os-release", "PRETTY_NAME=").map(|s| s.trim_matches('"').to_owned()),
        "kernel": output("uname", &["-sr"]),
        "architecture": std::env::consts::ARCH,
        "cpu_model": line("/proc/cpuinfo", "model name").map(|s| s.trim_start_matches(':').trim().to_owned()),
        "available_cpus": std::thread::available_parallelism().ok().map(|n| n.get()),
        "cgroup_cpu_max": line("/sys/fs/cgroup/cpu.max", ""),
        "host_memory_total": line("/proc/meminfo", "MemTotal:"),
        "cgroup_memory_max_bytes": line("/sys/fs/cgroup/memory.max", "")
    })
}
