# clob-rs

A deterministic Rust spot limit order book for research on replicated exchange execution. Milestone 001 provides the sequential reference for the planned Solidity comparison and native scheduling experiments.

```sh
cargo run --release --locked -p clob-rs-bench -- --config experiments/native-smoke.json
```

The command generates a seeded trace and measures replay in memory. Start with the [matching specification](docs/specification.md), [reproduction guide](docs/reproduction.md), [measured examples](results/examples/README.md) and [research plan](docs/research-plan.md).
