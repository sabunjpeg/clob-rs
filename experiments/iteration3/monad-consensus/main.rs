//! Four-process research executor for the unmodified, pinned Monad state machine.
mod application;
mod identity;
mod ledger;
mod network;
mod profile;
mod provider;
mod reader;
mod wal;

use anyhow::{Context, Result, bail, ensure};
use application::{App, Chain, Policy, Reader, Revision};
use monad_consensus::messages::consensus_message::ProtocolMessage;
use monad_consensus_state::ConsensusConfig;
use monad_consensus_types::{
    block::OptimisticCommit,
    validator_data::{ValidatorSetData, ValidatorSetDataWithEpoch},
};
use monad_eth_types::EthExecutionProtocol;
use monad_executor_glue::{
    Command, LedgerCommand, LoopbackCommand, Message, MonadEvent, RouterCommand, TimeoutVariant,
    TimerCommand, TxPoolCommand,
};
use monad_node_config::{SignatureCollectionType, SignatureType};
use monad_secp::PubKey;
use monad_state::{Forkpoint, MonadMessage, MonadStateBuilder, VerifiedMonadMessage};
use monad_types::{NodeId, RouterTarget, SeqNum};
use monad_validator::{
    validator_set::ValidatorSetFactory, weighted_round_robin::WeightedRoundRobin,
};
use sha2::{Digest, Sha256};
use std::{
    collections::{HashMap, VecDeque},
    fs::{self, File, OpenOptions},
    io::Write,
    marker::PhantomData,
    path::Path,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

pub type ST = SignatureType;
pub type SCT = SignatureCollectionType;
pub type EPT = EthExecutionProtocol;
pub type Event = MonadEvent<ST, SCT, EPT>;
pub type Wire = MonadMessage<ST, SCT, EPT>;
pub type Outbound = VerifiedMonadMessage<ST, SCT, EPT>;
pub type Tx = TxPoolCommand<ST, SCT, EPT, Policy, Reader, Chain, Revision>;
pub type Commit = OptimisticCommit<ST, SCT, EPT>;
type Cmd = Command<Event, Outbound, ST, SCT, EPT, Policy, Reader, Chain, Revision>;

pub fn mono_ns() -> u64 {
    let mut ts = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    assert_eq!(
        unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut ts) },
        0
    );
    ts.tv_sec as u64 * 1_000_000_000 + ts.tv_nsec as u64
}

fn safety_message(msg: &Outbound) -> Option<(&'static str, u64)> {
    let Outbound::Consensus(signed) = msg else {
        return None;
    };
    let protocol = &(***signed).message;
    let kind = match protocol {
        ProtocolMessage::Vote(_) => "Vote",
        ProtocolMessage::Proposal(_) => "Proposal",
        ProtocolMessage::Timeout(_) => "Timeout",
        ProtocolMessage::NoEndorsement(_) => "NoEndorsement",
        ProtocolMessage::RoundRecovery(_) | ProtocolMessage::AdvanceRound(_) => return None,
    };
    Some((kind, protocol.get_round().0))
}

struct Host {
    profile: profile::Profile,
    app: App,
    wal: wal::Wal,
    ledger: ledger::Ledger,
    network: network::Network,
    peers: Vec<NodeId<PubKey>>,
    local: VecDeque<Event>,
    timers: HashMap<TimeoutVariant, (Instant, Event)>,
    pending: Option<Tx>,
    round: u64,
    trace: File,
    wire_dir: std::path::PathBuf,
    tick: Instant,
}
impl Host {
    fn trace(
        &mut self,
        kind: &str,
        index: u64,
        round: u64,
        wire: Option<(&str, usize)>,
    ) -> Result<()> {
        serde_json::to_writer(
            &mut self.trace,
            &serde_json::json!({"kind":kind,"wal_event":index,"round":round,"mono_ns":mono_ns(),"wire_sha256":wire.map(|p|p.0),"wire_len":wire.map(|p|p.1)}),
        )?;
        self.trace.write_all(b"\n")?;
        Ok(())
    }
    fn publish(&mut self, target: RouterTarget<PubKey>, msg: Outbound, index: u64) -> Result<()> {
        let begin = self.profile.start();
        let bytes = alloy_rlp::encode(&msg);
        if let Outbound::Consensus(signed) = &msg {
            let protocol = &(***signed).message;
            let round = protocol.get_round().0;
            let (kind, fence) = match protocol {
                ProtocolMessage::Proposal(_) => ("Proposal", true),
                ProtocolMessage::Vote(_) => ("Vote", true),
                ProtocolMessage::Timeout(_) => ("Timeout", true),
                ProtocolMessage::NoEndorsement(_) => ("NoEndorsement", true),
                ProtocolMessage::RoundRecovery(_) => ("RoundRecovery", false),
                ProtocolMessage::AdvanceRound(_) => ("AdvanceRound", false),
            };
            let digest = hex::encode(Sha256::digest(&bytes));
            let t = self.profile.start();
            ledger::store(&self.wire_dir, &digest, &bytes)?;
            self.profile.finish("signed_wire_store", t);
            if fence {
                let t = self.profile.start();
                self.wal.fence(kind, round, &bytes)?;
                self.profile.finish("wal_fence", t);
            }
            if let ProtocolMessage::Vote(v) = protocol {
                self.app.vote_dispatch(v.vote.id.0.0)?;
            }
            self.trace(kind, index, round, Some((&digest, bytes.len())))?;
        }
        let sending = self.profile.start();
        match target {
            RouterTarget::Broadcast(_) | RouterTarget::Raptorcast { .. } => {
                for i in 0..self.peers.len() {
                    self.network.send(i, &bytes)?;
                }
            }
            RouterTarget::PointToPoint(node)
            | RouterTarget::DirectPointToPoint(node)
            | RouterTarget::TcpPointToPoint { to: node, .. } => {
                let i = self
                    .peers
                    .iter()
                    .position(|p| *p == node)
                    .context("unknown outbound peer")?;
                self.network.send(i, &bytes)?;
            }
        }
        self.profile.finish("udp_send", sending);
        self.profile.finish("publish", begin);
        Ok(())
    }
    fn commands(&mut self, commands: Vec<Cmd>, replay: bool, index: u64) -> Result<()> {
        if replay && !self.wal.fenced_at(index).is_empty() {
            let generated: Vec<_> = commands
                .iter()
                .filter_map(|cmd| {
                    let message = match cmd {
                        Command::RouterCommand(
                            RouterCommand::Publish { message, .. }
                            | RouterCommand::PublishWithPriority { message, .. },
                        ) => message,
                        _ => return None,
                    };
                    let (kind, round) = safety_message(message)?;
                    let digest: [u8; 32] = Sha256::digest(alloy_rlp::encode(message)).into();
                    Some((kind, round, digest))
                })
                .collect();
            for sent in self.wal.fenced_at(index) {
                ensure!(
                    generated.contains(sent),
                    "consensus replay did not reproduce persisted {} for round {} after input {}",
                    sent.0,
                    sent.1,
                    index
                );
            }
        }
        for cmd in commands {
            match cmd {
                Command::RouterCommand(
                    RouterCommand::Publish { target, message }
                    | RouterCommand::PublishWithPriority {
                        target, message, ..
                    },
                ) => {
                    if !replay {
                        self.publish(target, message, index)?;
                    }
                }
                Command::RouterCommand(RouterCommand::UpdateCurrentRound(_, round)) => {
                    self.round = round.0;
                    if let Some(Tx::CreateProposal { round, .. }) = &self.pending {
                        if round.0 < self.round {
                            self.pending = None;
                        }
                    }
                }
                Command::RouterCommand(
                    RouterCommand::PublishToFullNodes { .. }
                    | RouterCommand::AddEpochValidatorSet { .. }
                    | RouterCommand::GetPeers
                    | RouterCommand::GetFullNodes
                    | RouterCommand::UpdateFullNodes { .. }
                    | RouterCommand::UpdatePeers { .. },
                ) => {}
                Command::LoopbackCommand(LoopbackCommand::Forward(event)) => {
                    self.local.push_back(event)
                }
                Command::TimerCommand(TimerCommand::Schedule {
                    duration,
                    variant,
                    on_timeout,
                }) => {
                    self.timers
                        .insert(variant, (Instant::now() + duration, on_timeout));
                    self.profile.scheduled(variant, duration);
                }
                Command::TimerCommand(TimerCommand::ScheduleReset(variant)) => {
                    self.timers.remove(&variant);
                    self.profile.count("timer_reset");
                }
                Command::LedgerCommand(LedgerCommand::LedgerCommit(c)) => {
                    let t = self.profile.start();
                    self.ledger.commit(&c, index)?;
                    self.profile.finish("ledger_commit", t);
                    let t = self.profile.start();
                    self.app.commit(&c)?;
                    self.profile.finish("application_commit", t);
                }
                Command::LedgerCommand(cmd) => {
                    let t = self.profile.start();
                    self.local.push_back(self.ledger.fetch(cmd)?);
                    self.profile.finish("ledger_fetch", t);
                }
                Command::TxPoolCommand(cmd @ Tx::CreateProposal { .. }) => {
                    if let Tx::CreateProposal { round, .. } = &cmd {
                        if !replay {
                            self.trace("CreateProposal", index, round.0, None)?;
                        }
                    }
                    self.profile.count("proposal_requested");
                    self.pending = Some(cmd);
                }
                Command::TxPoolCommand(
                    Tx::BlockCommit(_) | Tx::Reset { .. } | Tx::EnterRound { .. },
                ) => {}
                // Fixed roster, no fullnodes and no configuration reload during this finite run.
                Command::ValSetCommand(_)
                | Command::ConfigFileCommand(_)
                | Command::TimestampCommand(_) => {}
                // The installed genesis state must allow upstream to start consensus directly.
                Command::StateSyncCommand(cmd) => {
                    use monad_executor_glue::StateSyncCommand::*;
                    match cmd {
                        RequestSync(_) => bail!("requested unavailable external state snapshot"),
                        _ => {}
                    }
                }
                _ => bail!("unexpected executor command in fixed testnet"),
            }
        }
        Ok(())
    }
    fn account_input(&mut self, event: &Event, replay: bool) {
        if replay {
            let bytes = alloy_rlp::encode(event);
            if let Some(i) = self
                .local
                .iter()
                .position(|ev| alloy_rlp::encode(ev) == bytes)
            {
                self.local.remove(i);
            }
        }
        if let Event::MempoolEvent(monad_executor_glue::MempoolEvent::Proposal { round, .. }) =
            event
        {
            if let Some(Tx::CreateProposal { round: pending, .. }) = &self.pending {
                if pending == round {
                    self.pending = None;
                }
            }
        }
    }
    fn next(&mut self) -> Result<Option<Event>> {
        if let Some(event) = self.local.pop_front() {
            return Ok(Some(event));
        }
        let now = Instant::now();
        if now >= self.tick {
            self.tick = now + Duration::from_millis(10);
            return Ok(Some(Event::TimestampUpdateEvent(
                SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos(),
            )));
        }
        if let Some(key) = self
            .timers
            .iter()
            .filter(|(_, (t, _))| *t <= now)
            .min_by_key(|(_, (t, _))| *t)
            .map(|(k, _)| *k)
        {
            return Ok(self.timers.remove(&key).map(|(deadline, e)| {
                self.profile.fired(key, now.duration_since(deadline));
                e
            }));
        }
        let receive = self.profile.start();
        let datagram = self.network.try_recv()?;
        self.profile.finish("udp_poll", receive);
        if let Some((sender, bytes)) = datagram {
            let msg: Wire = ledger::decode(&bytes)?;
            return Ok(Some(msg.event(self.peers[sender])));
        }
        if let Some(cmd) = &self.pending {
            let t = self.profile.start();
            let proposed = self.app.proposal(cmd)?;
            self.profile.finish(
                if proposed.is_some() {
                    "prepare_proposal"
                } else {
                    "proposal_unavailable"
                },
                t,
            );
            if let Some(event) = proposed {
                self.pending = None;
                return Ok(Some(event));
            }
        }
        Ok(None)
    }
}

fn run(root: &Path, index: usize) -> Result<()> {
    let node = root.join(format!("node{index}"));
    let app_dir = node.join("app");
    let (key, certkey, roster) = identity::load(root, index)?;
    let mut binding = Sha256::new();
    binding.update(b"clob-rs/monad-wal/1\0");
    binding.update((index as u64).to_be_bytes());
    binding.update(Sha256::digest(fs::read(root.join("roster.json"))?));
    binding.update(Sha256::digest(fs::read(app_dir.join("manifest.json"))?));
    let (wal, events) = wal::Wal::open(&node, &binding.finalize().into())?;
    let app = App::open(&app_dir, &roster)?;
    let forkpoint = Forkpoint::<ST, SCT, EPT>::genesis();
    let validator_data =
        ValidatorSetData::new(roster.iter().map(|(a, b, s)| (*a, *s, *b)).collect());
    let locked = forkpoint
        .validator_sets
        .iter()
        .map(|x| ValidatorSetDataWithEpoch {
            epoch: x.epoch,
            validators: validator_data.clone(),
        })
        .collect();
    let pacemaker_ms = std::env::var("CLOB_MONAD_DELTA_MS")
        .unwrap_or_else(|_| "50".to_owned())
        .parse::<u64>()?;
    ensure!(
        (1..=1000).contains(&pacemaker_ms),
        "pacemaker interval out of range"
    );
    let config = ConsensusConfig {
        execution_delay: SeqNum(3),
        delta: Duration::from_millis(pacemaker_ms),
        statesync_to_live_threshold: SeqNum(20_000),
        live_to_statesync_threshold: SeqNum(30_000),
        start_execution_threshold: SeqNum(10_000),
        chain_config: app.chain(),
        timestamp_latency_estimate_ns: 10_000_000,
        _phantom: PhantomData,
    };
    let builder = MonadStateBuilder {
        validator_set_factory: ValidatorSetFactory::<PubKey>::default(),
        leader_election: WeightedRoundRobin::<PubKey>::default(),
        block_validator: app.validator(),
        block_policy: app.policy(),
        state_read: app.reader(),
        forkpoint,
        locked_epoch_validators: locked,
        key,
        certkey,
        beneficiary: [0; 20],
        block_sync_override_peers: Vec::new(),
        maybe_blocksync_rng_seed: Some(733),
        whitelisted_statesync_nodes: Default::default(),
        statesync_expand_to_group: false,
        serve_statesync: false,
        consensus_config: config,
        _phantom: PhantomData,
    };
    let (mut state, initial) = builder.build();
    let peers = roster.iter().map(|(key, _, _)| NodeId::new(*key)).collect();
    let wire_dir = node.join("wire");
    fs::create_dir_all(&wire_dir)?;
    let mut host = Host {
        profile: profile::Profile::open(index)?,
        app,
        wal,
        ledger: ledger::Ledger::open(&node.join("ledger"))?,
        network: network::Network::open(root, index)?,
        peers,
        local: VecDeque::new(),
        timers: HashMap::new(),
        pending: None,
        round: 0,
        wire_dir,
        trace: OpenOptions::new()
            .create(true)
            .append(true)
            .open(node.join("protocol.jsonl"))?,
        tick: Instant::now(),
    };
    host.commands(initial, !events.is_empty(), 0)?;
    for (i, bytes) in events.iter().enumerate() {
        let event = ledger::decode(bytes)?;
        host.account_input(&event, true);
        host.commands(state.update(event), true, i as u64 + 1)?;
    }
    host.ledger.finish_replay()?;
    host.app.consensus_ready()?;
    host.trace("ConsensusReady", events.len() as u64, host.round, None)?;
    loop {
        host.profile.sample(state.metrics(), host.round)?;
        if let Some(event) = host.next()? {
            let t = host.profile.start();
            let bytes = alloy_rlp::encode(&event);
            host.profile.finish("encode_wal_input", t);
            let t = host.profile.start();
            let i = host.wal.append_event(&bytes)?;
            host.profile.finish("wal_input", t);
            host.account_input(&event, false);
            let t = host.profile.start();
            let kind = t.map(|_| profile::input_type(&event));
            let commands = state.update(event);
            if let Some(label) = kind {
                host.profile.finish(label, t);
            }
            host.commands(commands, false, i)?;
        } else {
            let t = host.profile.start();
            let waiting_for_vote =
                t.is_some() && host.timers.contains_key(&TimeoutVariant::SendVote);
            std::thread::sleep(Duration::from_micros(250));
            host.profile.finish(
                if host.pending.is_some() {
                    "idle_pending_proposal"
                } else {
                    "idle_no_proposal"
                },
                t,
            );
            if waiting_for_vote {
                host.profile.finish("idle_with_vote_timer", t);
            }
        }
    }
}

fn main() -> Result<()> {
    let filter =
        tracing_subscriber::EnvFilter::try_from_default_env().unwrap_or_else(|_| "warn".into());
    tracing_subscriber::fmt()
        .with_env_filter(filter)
        .with_ansi(false)
        .init();
    let args: Vec<_> = std::env::args_os().collect();
    match args[1..].as_ref() {
        [command, path] if command == "keygen" => identity::generate(Path::new(path)),
        [command, path, index] if command == "run" => run(
            Path::new(path),
            index.to_str().context("invalid index")?.parse()?,
        ),
        _ => bail!("usage: clob-monad keygen CLUSTER | clob-monad run CLUSTER INDEX"),
    }
}
