//! Optional host-only counters for the finite four-validator research deployment.
use crate::{Event, mono_ns};
use anyhow::{Result, ensure};
use monad_consensus_types::metrics::Metrics;
use monad_executor_glue::{ConsensusEvent, TimeoutVariant};
use serde::Serialize;
use serde_json::json;
use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::Write;
use std::path::PathBuf;
use std::time::{Duration, Instant};

#[derive(Default, Serialize)]
struct Samples {
    count: u64,
    total_ns: u64,
    max_ns: u64,
}

impl Samples {
    fn record(&mut self, duration: Duration) {
        let ns = duration.as_nanos() as u64;
        self.count += 1;
        self.total_ns += ns;
        self.max_ns = self.max_ns.max(ns);
    }
}

struct Enabled {
    out: File,
    operations: BTreeMap<&'static str, Samples>,
    timer_delays: BTreeMap<&'static str, Samples>,
    timer_lateness: BTreeMap<&'static str, Samples>,
    before: u64,
    cpu_before: u64,
    node: usize,
    pid: u32,
}

pub struct Profile(Option<Enabled>);

fn process_cpu_ns() -> Result<u64> {
    let mut t = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    ensure!(
        unsafe { libc::clock_gettime(libc::CLOCK_PROCESS_CPUTIME_ID, &mut t) } == 0,
        "process CPU clock unavailable"
    );
    Ok(t.tv_sec as u64 * 1_000_000_000 + t.tv_nsec as u64)
}

impl Profile {
    pub fn open(index: usize) -> Result<Self> {
        let Some(directory) = std::env::var_os("MONAD_CLOB_PROFILE_DIR") else {
            return Ok(Self(None));
        };
        let directory = PathBuf::from(directory);
        ensure!(
            directory.is_absolute(),
            "MONAD_CLOB_PROFILE_DIR must be absolute"
        );
        std::fs::create_dir_all(&directory)?;
        let pid = std::process::id();
        let out = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(directory.join(format!("node{index}-{pid}.jsonl")))?;
        Ok(Self(Some(Enabled {
            out,
            operations: BTreeMap::new(),
            timer_delays: BTreeMap::new(),
            timer_lateness: BTreeMap::new(),
            before: mono_ns(),
            cpu_before: process_cpu_ns()?,
            node: index,
            pid,
        })))
    }

    pub fn start(&self) -> Option<Instant> {
        self.0.as_ref().map(|_| Instant::now())
    }

    pub fn finish(&mut self, label: &'static str, start: Option<Instant>) {
        if let (Some(p), Some(t)) = (&mut self.0, start) {
            p.operations.entry(label).or_default().record(t.elapsed());
        }
    }

    pub fn count(&mut self, label: &'static str) {
        if let Some(p) = &mut self.0 {
            p.operations
                .entry(label)
                .or_default()
                .record(Duration::ZERO);
        }
    }

    pub fn scheduled(&mut self, variant: TimeoutVariant, delay: Duration) {
        if let Some(p) = &mut self.0 {
            p.timer_delays
                .entry(timer(variant))
                .or_default()
                .record(delay);
        }
    }

    pub fn fired(&mut self, variant: TimeoutVariant, late: Duration) {
        if let Some(p) = &mut self.0 {
            p.timer_lateness
                .entry(timer(variant))
                .or_default()
                .record(late);
        }
    }

    pub fn sample(&mut self, metrics: &Metrics, round: u64) -> Result<()> {
        let Some(p) = &mut self.0 else { return Ok(()) };
        let now = mono_ns();
        if now - p.before < 100_000_000 {
            return Ok(());
        }
        let cpu = process_cpu_ns()?;
        let record = json!({
            "schema":1, "node":p.node, "pid":p.pid, "round":round,
            "start_ns":p.before, "end_ns":now, "process_cpu_ns":cpu-p.cpu_before,
            "operations":p.operations, "timer_scheduled_delay":p.timer_delays,
            "timer_fire_lateness":p.timer_lateness,
            "ready_after_timer_start_ms":{
                "p50":metrics.vote_delay.ready_after_timer_start_p50_ms.get(),
                "p90":metrics.vote_delay.ready_after_timer_start_p90_ms.get(),
                "p99":metrics.vote_delay.ready_after_timer_start_p99_ms.get(),
            }
        });
        let mut bytes = serde_json::to_vec(&record)?;
        bytes.push(b'\n');
        p.out.write_all(&bytes)?;
        p.operations.clear();
        p.timer_lateness.clear();
        p.timer_delays.clear();
        p.before = now;
        p.cpu_before = cpu;
        Ok(())
    }
}

fn timer(variant: TimeoutVariant) -> &'static str {
    match variant {
        TimeoutVariant::SendVote => "send_vote",
        TimeoutVariant::Pacemaker => "pacemaker",
        TimeoutVariant::BlockSync(_) => "block_sync",
    }
}

pub fn input_type(event: &Event) -> &'static str {
    match event {
        Event::ConsensusEvent(ConsensusEvent::Message {
            unverified_message, ..
        }) => {
            if unverified_message.is_proposal() {
                "update_proposal_message"
            } else {
                "update_consensus_message"
            }
        }
        Event::ConsensusEvent(ConsensusEvent::Timeout(_)) => "update_pacemaker_timeout",
        Event::ConsensusEvent(ConsensusEvent::SendVote(_)) => "update_send_vote_timer",
        Event::ConsensusEvent(ConsensusEvent::BlockSync { .. }) => "update_consensus_block_sync",
        Event::TimestampUpdateEvent(_) => "update_timestamp",
        Event::BlockSyncEvent(_) => "update_block_sync",
        Event::MempoolEvent(_) => "update_mempool",
        _ => "update_other",
    }
}
