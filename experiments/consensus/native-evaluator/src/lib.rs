//! Native per-validator sequential execution, independently linked into each process.
mod input;

use clob_rs_core::{Command, Funding, Outcome, canonical_bytes, market::MultiMarket};
use input::Manifest;
use sha2::{Digest, Sha256};
use std::{ffi::c_void, ptr, slice};

type Root = [u8; 32];

struct Evaluator {
    state: MultiMarket,
    markets: u64,
    expected: Vec<Root>,
    height: usize,
    position: u64,
}

impl Evaluator {
    fn start(raw: &[u8]) -> Option<Self> {
        let manifest: Manifest = serde_json::from_slice(raw).ok()?;
        if manifest.version != 1
            || !(1..=input::MAX_MARKETS).contains(&manifest.markets)
            || manifest.payload_sha256.len() > input::MAX_HEIGHTS
        {
            return None;
        }
        let expected = manifest
            .payload_sha256
            .iter()
            .map(|s| input::hash_bytes(s))
            .collect::<Option<_>>()?;
        let funding: Vec<Funding> = manifest.funding.into_iter().map(Funding::from).collect();
        let mut state = MultiMarket::new(manifest.markets as usize, &funding).ok()?;
        for entry in manifest.initial {
            let c = entry.admit(manifest.markets)?;
            if !matches!(c.command, Command::Place(_))
                || !matches!(state.execute(0, c).receipt.outcome, Outcome::Placed { .. })
            {
                return None;
            }
        }
        state.snapshot().verify().ok()?;
        Some(Self {
            state,
            markets: manifest.markets,
            expected,
            height: 0,
            position: 0,
        })
    }

    fn block(&mut self, raw: &[u8]) -> Option<(Root, Root, u64)> {
        if self.height >= self.expected.len() + 12 {
            return None;
        }
        if let Some(want) = self.expected.get(self.height) {
            if &Root::from(Sha256::digest(raw)) != want {
                return None;
            }
        } else if raw != b"[]" {
            return None;
        }
        let mut commands = input::body(self.markets, raw)?;
        let next_position = self.position.checked_add(commands.len() as u64)?;
        commands.sort_by_key(|c| matches!(c.command, Command::Place(_)));

        // All input checks precede this transition. Business rejections are receipts.
        let mut receipts = Vec::with_capacity(commands.len());
        let mut fills = 0;
        for (i, command) in commands.into_iter().enumerate() {
            let result = self.state.execute(self.position + i as u64, command);
            if let Outcome::Placed { fills: trades, .. } = &result.receipt.outcome {
                fills += trades.len() as u64;
            }
            receipts.push(result);
        }
        let snapshot = self.state.snapshot();
        snapshot.verify().expect("local native state invariant");
        self.position = next_position;
        self.height += 1;
        Some((
            Sha256::digest(canonical_bytes(&snapshot)).into(),
            Sha256::digest(canonical_bytes(&receipts)).into(),
            fills,
        ))
    }
}

unsafe fn bytes<'a>(data: *const u8, len: usize) -> Option<&'a [u8]> {
    if data.is_null() || len > isize::MAX as usize {
        return None;
    }
    // SAFETY: each caller supplies a live, readable, immutable byte slice.
    Some(unsafe { slice::from_raw_parts(data, len) })
}

unsafe fn output(dst: *mut u8, root: &Root) {
    // SAFETY: caller provides a nonoverlapping writable 32-byte buffer.
    unsafe { ptr::copy_nonoverlapping(root.as_ptr(), dst, root.len()) };
}

/// # Safety
/// Supply readable manifest bytes and two distinct writable 32-byte buffers.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn clob_eval_new(
    data: *const u8,
    len: usize,
    state_out: *mut u8,
    receipts_out: *mut u8,
) -> *mut c_void {
    if state_out.is_null() || receipts_out.is_null() {
        return ptr::null_mut();
    }
    let Some(evaluator) = (unsafe { bytes(data, len) }).and_then(Evaluator::start) else {
        return ptr::null_mut();
    };
    let root = Sha256::digest(canonical_bytes(&evaluator.state.snapshot())).into();
    unsafe {
        output(state_out, &root);
        output(receipts_out, &Sha256::digest(b"[]").into());
    }
    Box::into_raw(Box::new(evaluator)).cast()
}

/// # Safety
/// Supply readable immutable bytes of the given length.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn clob_eval_validate(markets: u64, data: *const u8, len: usize) -> i32 {
    if len > input::MAX_BODY {
        return 1;
    }
    match (unsafe { bytes(data, len) }).and_then(|b| input::body(markets, b)) {
        Some(_) => 0,
        None => 1,
    }
}

/// # Safety
/// Supply a live handle returned by new, exclusive access for the duration of the call,
/// readable input bytes and distinct valid buffers for both 32-byte roots and fill count.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn clob_eval_block(
    handle: *mut c_void,
    data: *const u8,
    len: usize,
    state_out: *mut u8,
    receipts_out: *mut u8,
    fills: *mut u64,
) -> i32 {
    if handle.is_null()
        || state_out.is_null()
        || receipts_out.is_null()
        || fills.is_null()
        || len > input::MAX_BODY
    {
        return 1;
    }
    let Some(raw) = (unsafe { bytes(data, len) }) else {
        return 1;
    };
    let evaluator = unsafe { &mut *handle.cast::<Evaluator>() };
    let Some((state, receipts, count)) = evaluator.block(raw) else {
        return 1;
    };
    unsafe {
        output(state_out, &state);
        output(receipts_out, &receipts);
        fills.write(count);
    }
    0
}

/// # Safety
/// Handle must be null or returned by new and not previously freed. End all calls first.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn clob_eval_free(handle: *mut c_void) {
    if !handle.is_null() {
        unsafe { drop(Box::from_raw(handle.cast::<Evaluator>())) };
    }
}
