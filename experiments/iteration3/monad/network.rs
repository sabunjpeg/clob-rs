//! Direct localhost UDP between four independent validator processes.
//! Packet contents are the authenticated upstream protocol's wire encodings.
use anyhow::{ensure, Context, Result};
use std::fs::{self, File, OpenOptions};
use std::io::{ErrorKind, Write};
use std::net::{SocketAddr, UdpSocket};
use std::path::Path;
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

const MAX_WIRE: usize = 60 * 1024;

pub struct Network {
    socket: UdpSocket,
    peers: [SocketAddr; 4],
    buffer: Mutex<Box<[u8]>>,
    trace: Option<Mutex<File>>,
}

impl Network {
    pub fn open(cluster_root: &Path, index: usize) -> Result<Self> {
        let peers: [SocketAddr; 4] =
            serde_json::from_slice(&fs::read(cluster_root.join("peers.json"))?)?;
        ensure!(index < peers.len(), "unknown local validator");
        for (i, peer) in peers.iter().enumerate() {
            ensure!(
                peer.ip().is_loopback() && peer.is_ipv4() && peer.port() != 0,
                "expected a fixed local IPv4 port"
            );
            ensure!(!peers[..i].contains(peer), "duplicate validator endpoint");
        }
        let socket = UdpSocket::bind(peers[index])?;
        socket.set_nonblocking(true)?;
        // A diagnostic records lengths and endpoints only. Timing runs can leave it off.
        let trace = if std::env::var_os("CLOB_NETWORK_TRACE").is_some() {
            let path = cluster_root.join(format!("node{index}/network.bin"));
            Some(Mutex::new(
                OpenOptions::new().append(true).create(true).open(path)?,
            ))
        } else {
            None
        };
        Ok(Self {
            socket,
            peers,
            buffer: Mutex::new(vec![0; 65536].into_boxed_slice()),
            trace,
        })
    }

    fn record(&self, sent: bool, peer: usize, size: usize) -> Result<()> {
        if let Some(trace) = &self.trace {
            let mut row = [0u8; 16];
            let time = SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos() as u64;
            row[..8].copy_from_slice(&time.to_le_bytes());
            row[8..12].copy_from_slice(&(size as u32).to_le_bytes());
            row[12] = u8::from(sent);
            row[13] = peer as u8;
            trace.lock().expect("trace writer").write_all(&row)?;
        }
        Ok(())
    }

    pub fn send(&self, to: usize, wire: &[u8]) -> Result<()> {
        let peer = self.peers.get(to).context("unknown destination")?;
        ensure!(
            !wire.is_empty() && wire.len() <= MAX_WIRE,
            "UDP wire length {}",
            wire.len()
        );
        let bytes = self.socket.send_to(wire, peer)?;
        ensure!(bytes == wire.len(), "partial datagram send");
        self.record(true, to, bytes)
    }

    pub fn try_recv(&self) -> Result<Option<(usize, Vec<u8>)>> {
        let mut buffer = self.buffer.lock().expect("receive buffer");
        loop {
            match self.socket.recv_from(&mut buffer) {
                Ok((size, source)) => {
                    let Some(peer) = self.peers.iter().position(|p| *p == source) else {
                        continue;
                    };
                    ensure!(size > 0 && size <= MAX_WIRE, "UDP wire length {size}");
                    self.record(false, peer, size)?;
                    return Ok(Some((peer, buffer[..size].to_vec())));
                }
                Err(error) if error.kind() == ErrorKind::WouldBlock => return Ok(None),
                Err(error) if error.kind() == ErrorKind::Interrupted => continue,
                Err(error) => return Err(error.into()),
            }
        }
    }
}
