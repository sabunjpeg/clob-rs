//! Verify fixed four-member research-roster vote QCs outside the validator.
use blst::min_pk::{PublicKey, Signature};
use blst::BLST_ERROR;
use std::io::{self, Read};

const VOTE_DOMAIN: &[u8] = b"BLS_SIG_BLS12381G1_XMD:SHA-256_SSWU_RO_NUL_V_";

fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, msg)
}

fn valid_vote_quorum(mask: u8) -> bool {
    mask & 0x0f == 0 && mask.count_ones() == 3
}

fn main() -> io::Result<()> {
    let mut input = io::stdin().lock();
    let mut roster = Vec::with_capacity(4);
    for _ in 0..4 {
        let mut compressed = [0; 48];
        input.read_exact(&mut compressed)?;
        roster.push(PublicKey::key_validate(&compressed).map_err(|_| invalid("public key"))?);
    }
    // The binary stream is a four-key header and zero or more complete records.
    // Each contains a one-byte signer bitmap, upstream Vote bytes and its BLS signature.
    let mut count = 0;
    let mut mask = [0; 1];
    while input.read(&mut mask)? != 0 {
        if !valid_vote_quorum(mask[0]) {
            return Err(invalid("invalid four-node quorum"));
        }
        let mut message = [0; 80];
        let mut signature = [0; 96];
        input.read_exact(&mut message)?;
        input.read_exact(&mut signature)?;
        let signers = roster
            .iter()
            .enumerate()
            .filter_map(|(i, pk)| (mask[0] & (0x80 >> i) != 0).then_some(pk))
            .collect::<Vec<_>>();
        let signature =
            Signature::sig_validate(&signature, true).map_err(|_| invalid("signature point"))?;
        if signature.fast_aggregate_verify(true, &message, VOTE_DOMAIN, &signers)
            != BLST_ERROR::BLST_SUCCESS
        {
            return Err(invalid("aggregate signature does not verify"));
        }
        count += 1;
    }
    println!("{count}");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::valid_vote_quorum;

    #[test]
    fn pinned_four_validator_rule_uses_exactly_three_known_signers() {
        for mask in 0..=u8::MAX {
            assert_eq!(
                valid_vote_quorum(mask),
                [0x70, 0xb0, 0xd0, 0xe0].contains(&mask)
            );
        }
    }
}
