//! Offline verification of pinned MonadBFT's signed RLP messages.
use blst::min_pk::{PublicKey, Signature};
use blst::BLST_ERROR;
use serde::Deserialize;
use std::io::{self, BufRead};

const DST: &[u8] = b"BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_";

#[derive(Deserialize)]
struct Check {
    kind: String,
    mask: u8,
    payload: String,
    signature: String,
}

fn main() -> Result<(), String> {
    let mut lines = io::stdin().lock().lines();
    let roster = lines
        .next()
        .ok_or("missing roster")?
        .map_err(|e| e.to_string())?;
    let fields: [String; 4] = serde_json::from_str(&roster).map_err(|e| e.to_string())?;
    let mut keys = Vec::new();
    for field in fields {
        let raw = hex::decode(field).map_err(|e| e.to_string())?;
        let key = PublicKey::key_validate(&raw).map_err(|_| "invalid public key")?;
        if keys.contains(&key) {
            return Err("duplicate BLS key".into());
        }
        keys.push(key);
    }
    let mut count = 0;
    for line in lines {
        let c: Check =
            serde_json::from_str(&line.map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
        let (prefix, quorum): (&[u8], bool) = match c.kind.as_str() {
            "qc" => (b"\x0Dmonad/vote/1\n", true),
            "vote" => (b"\x0Dmonad/vote/1\n", false),
            "tc_group" => (b"\x10monad/timeout/1\n", false),
            "timeout" => (b"\x10monad/timeout/1\n", false),
            "noendorse" => (b"\x17monad/no-endorsement/1\n", false),
            "nec" => (b"\x17monad/no-endorsement/1\n", true),
            "round" => (b"\x18monad/round-signature/1\n", false),
            _ => return Err("unexpected domain".into()),
        };
        let signers: Vec<_> = keys
            .iter()
            .enumerate()
            .filter_map(|(i, k)| (c.mask & (8 >> i) != 0).then_some(k))
            .collect();
        if c.mask > 15
            || (quorum && signers.len() < 3)
            || (!quorum && c.kind != "tc_group" && signers.len() != 1)
            || signers.is_empty()
        {
            return Err("invalid signer membership or stake".into());
        }
        let mut message = prefix.to_vec();
        message.extend(hex::decode(c.payload).map_err(|e| e.to_string())?);
        let signature = hex::decode(c.signature).map_err(|e| e.to_string())?;
        let sig =
            Signature::sig_validate(&signature, true).map_err(|_| "invalid signature point")?;
        if sig.fast_aggregate_verify(true, &message, DST, &signers) != BLST_ERROR::BLST_SUCCESS {
            return Err(format!(
                "incorrect {} signature in record {}",
                c.kind,
                count + 1
            ));
        }
        count += 1;
    }
    println!("{count}");
    Ok(())
}
