//! Diagnostic release build only. Count requested bytes (including reallocations)
//! across all process threads. Never use this instrumented binary for speedups.
use serde::Serialize;
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicU64, Ordering::Relaxed};

struct Counter;
#[global_allocator]
static ALLOCATOR: Counter = Counter;
static CALLS: AtomicU64 = AtomicU64::new(0);
static BYTES: AtomicU64 = AtomicU64::new(0);

fn count(bytes: usize) {
    CALLS.fetch_add(1, Relaxed);
    BYTES.fetch_add(bytes as u64, Relaxed);
}

// SAFETY: every operation forwards its original pointer/layout to System.
// Counting uses allocation-free atomics and never alters allocator ownership.
unsafe impl GlobalAlloc for Counter {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        count(layout.size());
        unsafe { System.alloc(layout) }
    }
    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        count(layout.size());
        unsafe { System.alloc_zeroed(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        unsafe { System.dealloc(ptr, layout) }
    }
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, bytes: usize) -> *mut u8 {
        count(bytes);
        unsafe { System.realloc(ptr, layout, bytes) }
    }
}

#[derive(Serialize)]
pub struct Sample {
    calls: u64,
    requested_bytes: u64,
}

pub fn sample() -> Sample {
    Sample {
        calls: CALLS.load(Relaxed),
        requested_bytes: BYTES.load(Relaxed),
    }
}

impl Sample {
    pub fn difference(self, earlier: Self) -> Self {
        Self {
            calls: self.calls - earlier.calls,
            requested_bytes: self.requested_bytes - earlier.requested_bytes,
        }
    }
}
