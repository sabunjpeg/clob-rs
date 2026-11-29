// This suffix is compiled with the pinned policy fixture's types and validation helpers.
use monad_block_persist::{BlockPersist, FileBlockPersist};
use monad_consensus_types::block::OptimisticCommit;
use monad_crypto::hasher::Hash;
use monad_executor::Executor;
use monad_executor_glue::LedgerCommand;
use monad_ledger::MonadBlockFileLedger;
use serde::Serialize;
use std::{
    env, fs,
    io::Write,
    path::{Path, PathBuf},
    process::Command as Process,
};

type Files = FileBlockPersist<IdentitySignature, Collection, EthExecutionProtocol>;
type Writer = MonadBlockFileLedger<IdentitySignature, Collection>;
type Full = FileFull;

#[derive(Deserialize)]
struct Manifest {
    version: u8,
    markets: usize,
    funding: Vec<Funding>,
    initial: Vec<MarketCommand>,
    payload_sha256: Vec<String>,
}

#[derive(Debug, PartialEq, Eq, Serialize, Deserialize)]
struct ResultFile {
    upstream_id: B256,
    upstream_parent: B256,
    body_sha256: B256,
    application_id: B256,
    height: u64,
    total_commands: u64,
    result: EthHeader,
}

fn id_bytes(id: BlockId) -> B256 {
    B256::from(id.0 .0)
}
fn as_block_id(id: B256) -> BlockId {
    BlockId(Hash(id.0))
}

fn id_at(ledger: &Path, kind: &str) -> BlockId {
    assert!(["proposed", "voted", "finalized"].contains(&kind));
    let target = fs::read_link(ledger.join("headers").join(format!("{kind}_head"))).unwrap();
    as_block_id(B256::from_str(target.file_name().unwrap().to_str().unwrap()).unwrap())
}

fn load_manifest(path: &Path) -> (Trace, Vec<String>, B256, B256) {
    let bytes = fs::read(path).unwrap();
    let m: Manifest = serde_json::from_slice(&bytes).unwrap();
    assert_eq!(m.version, 1);
    assert!((1..=64).contains(&m.markets) && m.payload_sha256.len() <= 10000);
    let hash = sha(&bytes);
    let mut key = b"clob-rs/genesis/1\0".to_vec();
    key.extend(hash);
    (
        Trace {
            version: 2,
            markets: m.markets,
            funding: m.funding,
            initial: m.initial,
            batches: vec![],
        },
        m.payload_sha256,
        hash,
        sha(&key),
    )
}

fn record_path(cache: &Path, id: BlockId) -> PathBuf {
    cache.join(format!("{:x}.json", id_bytes(id)))
}

fn publish(cache: &Path, record: &ResultFile) {
    // Link a complete private temp file into its immutable content-keyed location.
    // A retry or second worker must agree on the exact typed result.
    let path = record_path(cache, as_block_id(record.upstream_id));
    let bytes = serde_json::to_vec(record).unwrap();
    if path.exists() {
        assert_eq!(fs::read(path).unwrap(), bytes);
        return;
    }
    let (tmp, mut f) = (0u64..)
        .find_map(|attempt| {
            let tmp = cache.join(format!(
                "{}-{:x}-{attempt}.tmp",
                std::process::id(),
                record.upstream_id
            ));
            match fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&tmp)
            {
                Ok(f) => Some((tmp, f)),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => None,
                Err(e) => panic!("cannot stage result: {e}"),
            }
        })
        .unwrap();
    f.write_all(&bytes).unwrap();
    f.sync_all().unwrap();
    // Deterministic interruption point used only by the fixture driver.
    if let Some(marker) = env::var_os("CLOB_FILE_WORKER_FIRST_STAGED") {
        fs::write(marker, record.upstream_id.to_string()).unwrap();
        loop {
            std::thread::park();
        }
    }
    match fs::hard_link(&tmp, &path) {
        Ok(()) => (),
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
            assert_eq!(fs::read(&path).unwrap(), bytes)
        }
        Err(e) => panic!("cannot publish result: {e}"),
    }
    fs::remove_file(tmp).unwrap();
    fs::File::open(cache).unwrap().sync_all().unwrap();
}

fn worker(ledger: &Path, manifest_file: &Path, cache: &Path, kind: &str) -> ResultFile {
    let (genesis, payloads, domain, mut app) = load_manifest(manifest_file);
    fs::create_dir_all(cache).unwrap();
    let files = Files::new(ledger.into());
    let tip = id_at(ledger, kind);
    let mut id = tip;
    let mut backwards = vec![];
    while id != GENESIS_BLOCK_ID {
        assert!(
            backwards.len() < payloads.len() + 3,
            "branch exceeds bounded manifest"
        );
        let hdr = files.read_bft_header(&id).unwrap();
        assert_eq!(hdr.get_id(), id);
        let body = files.read_bft_body(&hdr.block_body_id).unwrap();
        let block = Full::new(hdr, body).unwrap();
        id = block.get_parent_id();
        backwards.push(block);
    }
    let mut native = app_genesis(&genesis);
    let mut reader = FileReader(NativeReader::default());
    reader.0.headers.insert(
        (GENESIS_BLOCK_ID, SeqNum(0)),
        commitment(&native, &vec![], 0, app),
    );
    let policy = FilePolicy::new(SeqNum(0), 3);
    let mut chain = vec![];
    let mut position = 0;
    let mut last = None;
    for full in backwards.into_iter().rev() {
        let b = verify_file_block(full);
        file_check(&policy, &chain, &b, &mut reader);
        let h = chain.len() + 1;
        assert_eq!(b.get_seq_num().0, h as u64);
        let txs = &b.body().execution_body.transactions;
        assert_eq!(txs.len(), 1);
        let hash = sha(txs[0].input());
        if let Some(expected) = payloads.get(h - 1) {
            assert_eq!(format!("{hash:x}"), *expected);
        } else {
            assert_eq!(txs[0].input().as_ref(), b"[]");
        }
        app = application_id(
            domain,
            h as u64,
            app,
            hash,
            &b.header().delayed_execution_results,
        );
        let result = file_execute(&mut native, &mut position, &b, app, genesis.markets);
        reader
            .0
            .headers
            .insert((b.get_id(), b.get_seq_num()), result.clone());
        let row = ResultFile {
            upstream_id: id_bytes(b.get_id()),
            upstream_parent: id_bytes(b.get_parent_id()),
            body_sha256: hash,
            application_id: app,
            height: h as u64,
            total_commands: position,
            result,
        };
        publish(cache, &row);
        last = Some(row);
        chain.push(b);
    }
    last.expect("a ledger head must identify a non-genesis block")
}

fn invoke_worker(ledger: &Path, mf: &Path, cache: &Path, kind: &str) -> ResultFile {
    let proc = Process::new(env::current_exe().unwrap())
        .arg("worker")
        .arg(ledger)
        .arg(mf)
        .arg(cache)
        .arg(kind)
        .output()
        .unwrap();
    assert!(
        proc.status.success(),
        "worker failed: {}",
        String::from_utf8_lossy(&proc.stderr)
    );
    let row: ResultFile = serde_json::from_slice(&proc.stdout).unwrap();
    assert_eq!(row.upstream_id, id_bytes(id_at(ledger, kind)));
    let stored = serde_json::from_slice(
        &fs::read(record_path(cache, as_block_id(row.upstream_id))).unwrap(),
    )
    .unwrap();
    assert_eq!(row, stored);
    row
}

fn notify(
    writer: &mut Writer,
    action: OptimisticCommit<IdentitySignature, Collection, EthExecutionProtocol>,
) {
    writer.exec(vec![LedgerCommand::LedgerCommit(action)]);
}

fn driver(ledger: &Path, manifest: &Path, cache: &Path, trace_path: &Path) {
    let trace: Trace = serde_json::from_slice(&fs::read(trace_path).unwrap()).unwrap();
    let (genesis, _, _, genesis_id) = load_manifest(manifest);
    let native = app_genesis(&genesis);
    let mut reader = FileReader(NativeReader::default());
    reader.0.headers.insert(
        (GENESIS_BLOCK_ID, SeqNum(0)),
        commitment(&native, &vec![], 0, genesis_id),
    );
    let mut reader = ResultReader {
        backend: reader,
        genesis: commitment(&native, &vec![], 0, genesis_id),
        ledger: ledger.into(),
        cache: cache.into(),
        disk_reads: 0,
    };
    let policy = FilePolicy::new(SeqNum(0), 3);
    let mut writer = Writer::new(ledger.into());
    let mut chain = vec![];
    let mut observations = vec![];
    let mut sibling = None;
    for batch in trace.batches.iter().chain([vec![], vec![], vec![]].iter()) {
        let h = chain.len() as u64 + 1;
        let delayed = policy
            .get_expected_execution_results(SeqNum(h), chain.iter().collect(), &mut reader)
            .unwrap();
        let b = file_candidate(&policy, &chain, batch, delayed);
        file_check(&policy, &chain, &b, &mut reader);
        if h == 1 {
            let (mut hdr, body) = b.block.clone().split();
            hdr.timestamp_ns += 1;
            let alt = verify_file_block(Full::new(hdr, body).unwrap());
            file_check(&policy, &chain, &alt, &mut reader);
            notify(
                &mut writer,
                OptimisticCommit::Proposed {
                    block: alt.block,
                    is_canonical: true,
                },
            );
            sibling = Some(invoke_worker(ledger, manifest, cache, "proposed"));
        }
        notify(
            &mut writer,
            OptimisticCommit::Proposed {
                block: b.block.clone(),
                is_canonical: true,
            },
        );
        assert!(matches!(
            reader.get_execution_result(&b.get_id(), &SeqNum(h), false),
            Err(ExecutionStateReadError::NotAvailableYet)
        ));
        let current = invoke_worker(ledger, manifest, cache, "proposed");
        assert_eq!(
            reader
                .get_execution_result(&b.get_id(), &SeqNum(h), false)
                .unwrap(),
            current.result
        );
        assert!(matches!(
            reader.get_execution_result(&b.get_id(), &SeqNum(h), true),
            Err(ExecutionStateReadError::NotAvailableYet)
        ));
        if h == 1 {
            let alt = sibling.as_ref().unwrap();
            assert_ne!(alt.upstream_id, current.upstream_id);
            assert_eq!(alt.application_id, current.application_id);
            assert_eq!(alt.result, current.result);
        }
        notify(&mut writer, OptimisticCommit::Voted(b.block.clone()));
        assert_eq!(id_at(ledger, "voted"), b.get_id());
        notify(&mut writer, OptimisticCommit::Finalized(b.block.clone()));
        assert_eq!(id_at(ledger, "finalized"), b.get_id());
        assert_eq!(writer.last_commit(), Some(SeqNum(h)));
        // The parent process obtains the delayed execution header from a new process.
        reader
            .backend
            .0
            .headers
            .insert((b.get_id(), b.get_seq_num()), EthHeader(Default::default()));
        assert_eq!(
            reader
                .get_execution_result(&b.get_id(), &SeqNum(h), true)
                .unwrap(),
            current.result
        );
        if h == 1 {
            let other = as_block_id(sibling.as_ref().unwrap().upstream_id);
            assert_eq!(
                reader.get_execution_result(&other, &SeqNum(1), true),
                Err(ExecutionStateReadError::NeverAvailable)
            );
        }
        observations.push(current);
        chain.push(b);
    }
    let interrupted = cache.with_extension("interrupted");
    let marker = cache.with_extension("staged");
    assert!(!interrupted.exists() && !marker.exists());
    let mut child = Process::new(env::current_exe().unwrap())
        .arg("worker")
        .arg(ledger)
        .arg(manifest)
        .arg(&interrupted)
        .arg("finalized")
        .env("CLOB_FILE_WORKER_FIRST_STAGED", &marker)
        .spawn()
        .unwrap();
    let begin = std::time::Instant::now();
    while !marker.exists() {
        assert!(child.try_wait().unwrap().is_none() && begin.elapsed().as_secs() < 20);
        std::thread::sleep(std::time::Duration::from_millis(2));
    }
    child.kill().unwrap();
    use std::os::unix::process::ExitStatusExt;
    assert_eq!(child.wait().unwrap().signal(), Some(9));
    assert!(!record_path(&interrupted, as_block_id(observations[0].upstream_id)).exists());
    let interrupted_recovery = invoke_worker(ledger, manifest, &interrupted, "finalized");
    assert_eq!(Some(&interrupted_recovery), observations.last());
    // A fresh database recovers only from the upstream RLP filestream and manifest.
    let cold = cache.with_extension("recovered");
    assert!(!cold.exists());
    let recovered = invoke_worker(ledger, manifest, &cold, "finalized");
    assert_eq!(Some(&recovered), observations.last());
    assert_eq!(invoke_worker(ledger, manifest, cache, "voted"), recovered);
    for row in &observations {
        let id = as_block_id(row.upstream_id);
        assert_eq!(
            fs::read(record_path(cache, id)).unwrap(),
            fs::read(record_path(&cold, id)).unwrap()
        );
    }
    println!(
        "{}",
        json!({"interrupted_before_publish_signal":9,"sibling":sibling,"blocks":observations,"recovered":recovered,
        "fixture_issued_proposed":chain.len()+1,"fixture_issued_voted":chain.len(),
        "fixture_issued_finalized":chain.len(),"cold_replayed":chain.len(),"native_result_reads":reader.disk_reads})
    );
}

fn main() {
    let args: Vec<_> = env::args_os().collect();
    assert_eq!(args.len(), 6);
    let path = |i: usize| Path::new(&args[i]);
    match args[1].to_str().unwrap() {
        "driver" => driver(path(2),path(3),path(4),path(5)),
        "worker" => println!("{}",serde_json::to_string(&worker(path(2),path(3),path(4),args[5].to_str().unwrap())).unwrap()),
        _ => panic!("driver LEDGER MANIFEST CACHE TRACE or worker LEDGER MANIFEST CACHE proposed|voted|finalized")
    }
}
