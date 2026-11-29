use clob_rs_core::{Command, Outcome, Tif, canonical_bytes, digest_bytes};
use clob_rs_workload::{Mix, Profile, Trace, generate};
use std::collections::BTreeSet;

fn balanced() -> Profile {
    Profile {
        operations: 200,
        batch_size: 17,
        initial_book_size: 80,
        mix_percent: Mix {
            passive: 50,
            cancel: 30,
            aggressive: 20,
        },
    }
}

#[test]
fn generator_roundtrip_and_replay_have_identical_bytes_and_digests() {
    let trace = generate(&balanced(), 52).unwrap();
    let bytes = canonical_bytes(&trace);
    assert_eq!(bytes, canonical_bytes(&generate(&balanced(), 52).unwrap()));
    assert_ne!(bytes, canonical_bytes(&generate(&balanced(), 53).unwrap()));
    let loaded: Trace = serde_json::from_slice(&bytes).unwrap();
    let (first, receipts) = trace.replay().unwrap();
    let (second, again) = loaded.replay().unwrap();
    for (a, b) in [
        (
            canonical_bytes(&first.snapshot()),
            canonical_bytes(&second.snapshot()),
        ),
        (canonical_bytes(&receipts), canonical_bytes(&again)),
    ] {
        assert_eq!(a, b);
        assert_eq!(digest_bytes(&a), digest_bytes(&b));
    }
    assert_eq!(receipts.len(), 200);
}

#[test]
fn exact_synthetic_mix_and_distinct_start_of_batch_cancel_targets() {
    for (profile, expected) in [
        (balanced(), [100, 60, 40]),
        (
            Profile {
                mix_percent: Mix {
                    passive: 30,
                    cancel: 60,
                    aggressive: 10,
                },
                initial_book_size: 160,
                ..balanced()
            },
            [60, 120, 20],
        ),
    ] {
        let trace = generate(&profile, 19).unwrap();
        let mut engine = trace.initial_engine().unwrap();
        let mut counts = [0; 3];
        let mut position = 0;
        for batch in trace.batches {
            let mut start: BTreeSet<_> = engine.orders().map(|o| (o.id, o.owner)).collect();
            let mut saw_place = false;
            for cmd in batch {
                let result = engine.execute(position, cmd);
                match (cmd, result.outcome) {
                    (Command::Cancel { id, owner }, Outcome::Cancelled) => {
                        assert!(!saw_place && start.remove(&(id, owner)));
                        counts[1] += 1;
                    }
                    (
                        Command::Place(p),
                        Outcome::Placed {
                            fills,
                            rested,
                            expired,
                        },
                    ) => {
                        saw_place = true;
                        match p.tif {
                            Tif::Gtc => {
                                assert!(fills.is_empty());
                                assert_eq!(rested, p.quantity);
                                counts[0] += 1;
                            }
                            Tif::Ioc => {
                                assert_eq!(expired, 0);
                                assert_eq!(fills.len(), 1);
                                counts[2] += 1;
                            }
                        }
                    }
                    other => panic!("unexpected generated outcome {other:?}"),
                }
                position += 1;
            }
            engine.verify().unwrap();
        }
        assert_eq!(counts, expected);
    }
}

#[test]
fn infeasible_mix_bad_batch_and_tampered_trace_fail_explicitly() {
    let mut p = balanced();
    p.operations = 1;
    p.initial_book_size = 0;
    p.mix_percent = Mix {
        passive: 0,
        cancel: 100,
        aggressive: 0,
    };
    assert!(
        generate(&p, 1)
            .unwrap_err()
            .contains("distinct resting targets")
    );
    p.mix_percent.aggressive = 1;
    assert!(generate(&p, 1).unwrap_err().contains("sum to 100"));
    p.batch_size = 0;
    p.mix_percent.cancel = 99;
    assert!(generate(&p, 1).unwrap_err().contains("positive"));
    let mut trace = generate(&balanced(), 1).unwrap();
    trace.initial_state_sha256.clear();
    assert!(
        trace
            .initial_engine()
            .err()
            .unwrap()
            .contains("digest mismatch")
    );
    trace.batches = vec![vec![
        Command::Place(trace.initial_orders[0]),
        Command::Cancel { id: 0, owner: 0 },
    ]];
    assert!(
        trace
            .initial_engine()
            .err()
            .unwrap()
            .contains("noncanonical")
    );
    trace.version = 99;
    assert!(
        trace
            .initial_engine()
            .err()
            .unwrap()
            .contains("unsupported")
    );
}

#[test]
fn hand_calculated_interchange_vector_pins_v1_bytes() {
    let bytes = include_bytes!("fixtures/edge-v1.json");
    let trace: Trace = serde_json::from_slice(bytes).unwrap();
    assert_eq!(canonical_bytes(&trace), bytes);
    let (engine, receipts) = trace.replay().unwrap();
    assert_eq!(
        digest_bytes(&canonical_bytes(&engine.snapshot())),
        "8d502c9ebd387b4d0ba1d243ab100666055f67534021581ef73e4eaab6fa8cda"
    );
    assert_eq!(
        digest_bytes(&canonical_bytes(&receipts)),
        "7bd8048ce10076267f3ba39400a57f92cfd51f8ea5dd36ee9fd0f0a7bcdeebf1"
    );
}
