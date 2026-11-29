use anyhow::{Context, Result, anyhow, ensure};
use monad_bls::{BlsKeyPair, BlsPubKey};
use monad_crypto::certificate_signature::PubKey as _;
use monad_secp::{KeyPair, PubKey};
use monad_types::Stake;
use serde::{Deserialize, Serialize};
use std::{
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    os::unix::fs::OpenOptionsExt,
    path::Path,
};

#[derive(Serialize, Deserialize)]
struct Member {
    index: usize,
    node_id: String,
    bls_pubkey: String,
    stake: u64,
}

pub type Roster = Vec<(PubKey, BlsPubKey, Stake)>;

fn keys(b: &[u8]) -> Result<(KeyPair, BlsKeyPair)> {
    ensure!(b.len() == 64, "wrong local identity size");
    Ok((
        KeyPair::from_ikm(&b[..32]).map_err(|e| anyhow!("{e:?}"))?,
        BlsKeyPair::from_ikm(b[32..].to_vec()).map_err(|e| anyhow!("{e:?}"))?,
    ))
}

pub fn generate(dir: &Path) -> Result<()> {
    fs::create_dir_all(dir)?;
    anyhow::ensure!(
        !dir.join("roster.json").exists(),
        "cluster already initialized"
    );
    let mut random = File::open("/dev/urandom")?;
    let mut roster = Vec::new();
    for index in 0..4 {
        let node = dir.join(format!("node{index}"));
        fs::create_dir_all(&node)?;
        let mut seed = [0; 64];
        random.read_exact(&mut seed)?;
        let (secp, bls) = keys(&seed)?;
        let mut private = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(node.join("identity"))?;
        private.write_all(&seed)?;
        private.sync_all()?;
        File::open(&node)?.sync_all()?;
        roster.push(Member {
            index,
            node_id: hex::encode(secp.pubkey().bytes_compressed()),
            bls_pubkey: hex::encode(bls.pubkey().compress()),
            stake: 1,
        });
    }
    let mut public = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(dir.join("roster.json"))?;
    serde_json::to_writer_pretty(&mut public, &roster)?;
    public.write_all(b"\n")?;
    public.sync_all()?;
    File::open(dir)?.sync_all()?;
    Ok(())
}

pub fn load(dir: &Path, index: usize) -> Result<(KeyPair, BlsKeyPair, Roster)> {
    let members: Vec<Member> = serde_json::from_slice(&fs::read(dir.join("roster.json"))?)?;
    ensure!(
        members.len() == 4 && index < 4,
        "exactly four participants required"
    );
    let mut roster = Vec::new();
    for (i, m) in members.into_iter().enumerate() {
        ensure!(
            i == m.index && m.stake == 1,
            "invalid static testnet member"
        );
        let key = PubKey::from_bytes(&hex::decode(m.node_id)?).map_err(|e| anyhow!("{e:?}"))?;
        let bls =
            BlsPubKey::from_bytes(&hex::decode(m.bls_pubkey)?).map_err(|e| anyhow!("{e:?}"))?;
        ensure!(
            !roster.iter().any(|(a, b, _)| *a == key || *b == bls),
            "duplicate identity"
        );
        roster.push((key, bls, Stake::ONE));
    }
    let (key, certkey) =
        keys(&fs::read(dir.join(format!("node{index}/identity"))).context("local identity")?)?;
    ensure!(
        roster[index].0 == key.pubkey() && roster[index].1 == certkey.pubkey(),
        "local private key does not match roster"
    );
    Ok((key, certkey, roster))
}
