use clob_rs_core::*;
use proptest::prelude::*;

fn commands() -> impl Strategy<Value = Command> {
    (0u64..16, 0u64..4, any::<bool>(), 0u64..12, 0u64..10, 0..4u8).prop_map(
        |(id, owner, buy, price, quantity, mode)| {
            if mode == 0 {
                Command::Cancel { id, owner }
            } else {
                Command::Place(Place {
                    id,
                    owner,
                    side: if buy { Side::Buy } else { Side::Sell },
                    price,
                    quantity,
                    tif: if mode == 1 { Tif::Ioc } else { Tif::Gtc },
                })
            }
        },
    )
}

// Scan and sort the exported book independently of the engine's traversal.
fn matching_path(snapshot: &Snapshot, p: Place) -> (Vec<Fill>, u64, bool) {
    let mut makers: Vec<_> = snapshot
        .orders
        .iter()
        .filter(|m| {
            m.side != p.side
                && match p.side {
                    Side::Buy => m.price <= p.price,
                    Side::Sell => m.price >= p.price,
                }
        })
        .collect();
    makers.sort_by(|a, b| {
        let price = match p.side {
            Side::Buy => a.price.cmp(&b.price),
            Side::Sell => b.price.cmp(&a.price),
        };
        price.then(a.sequence.cmp(&b.sequence))
    });
    let mut remaining = p.quantity;
    let mut fills = Vec::new();
    for maker in makers {
        if remaining == 0 {
            break;
        }
        if maker.owner == p.owner {
            return (fills, remaining, true);
        }
        let quantity = remaining.min(maker.remaining);
        fills.push(Fill {
            maker: maker.id,
            price: maker.price,
            quantity,
        });
        remaining -= quantity;
    }
    (fills, remaining, false)
}

// Use the model's book and balances to predict acceptance before calling the engine.
fn expected_outcome(before: &Snapshot, command: Command) -> Outcome {
    let p = match command {
        Command::Cancel { id, owner } => {
            return match before.orders.iter().find(|o| o.id == id) {
                None => Outcome::Rejected(Reject::UnknownOrder),
                Some(o) if o.owner != owner => Outcome::Rejected(Reject::Unauthorized),
                _ => Outcome::Cancelled,
            };
        }
        Command::Place(p) => p,
    };
    if before.used_ids.contains(&p.id) {
        return Outcome::Rejected(Reject::DuplicateId);
    }
    if p.price == 0 {
        return Outcome::Rejected(Reject::InvalidPrice);
    }
    if p.quantity == 0 {
        return Outcome::Rejected(Reject::InvalidQuantity);
    }
    let a = before.accounts[&p.owner];
    let funded = match p.side {
        Side::Buy => p.price * p.quantity <= a.quote.available,
        Side::Sell => p.quantity <= a.base.available,
    };
    if !funded {
        return Outcome::Rejected(Reject::InsufficientFunds);
    }
    let (fills, remaining, hits_self) = matching_path(before, p);
    if hits_self {
        return Outcome::Rejected(Reject::SelfTrade);
    }
    let (rested, expired) = match p.tif {
        Tif::Gtc => (remaining, 0),
        Tif::Ioc => (0, remaining),
    };
    Outcome::Placed {
        fills,
        rested,
        expired,
    }
}

fn expected_balance(total: i128, reserved: u64) -> Balance {
    Balance {
        available: u64::try_from(total - i128::from(reserved))
            .expect("model holdings cover reservation"),
        reserved,
    }
}

fn check_sequence(trace: Vec<Command>) -> proptest::test_runner::TestCaseResult {
    let funding: Vec<_> = (0..4)
        .map(|owner| Funding {
            owner,
            base: 12,
            quote: 60,
        })
        .collect();
    let mut engine = Engine::new(&funding).unwrap();
    // Start at the same genesis. Only predicted outcomes update the model from here.
    let mut model = engine.snapshot();
    prop_assert!(model.orders.is_empty() && model.used_ids.is_empty());
    prop_assert_eq!(model.next_sequence, 0);
    let mut receipts = Vec::new();
    let mut assets = [[12_i128, 60_i128]; 4];
    for (i, &cmd) in trace.iter().enumerate() {
        let expected = expected_outcome(&model, cmd);
        let id = match cmd {
            Command::Place(p) => p.id,
            Command::Cancel { id, .. } => id,
        };
        match (cmd, &expected) {
            (Command::Place(p), Outcome::Placed { fills, rested, .. }) => {
                model.used_ids.push(p.id);
                model.used_ids.sort_unstable();
                for fill in fills {
                    let maker = model
                        .orders
                        .iter_mut()
                        .find(|o| o.id == fill.maker)
                        .unwrap();
                    maker.remaining -= fill.quantity;
                    let (buyer, seller) = match p.side {
                        Side::Buy => (p.owner, maker.owner),
                        Side::Sell => (maker.owner, p.owner),
                    };
                    let lots = i128::from(fill.quantity);
                    let cost = i128::from(fill.price) * lots;
                    assets[buyer as usize][0] += lots;
                    assets[buyer as usize][1] -= cost;
                    assets[seller as usize][0] -= lots;
                    assets[seller as usize][1] += cost;
                }
                model.orders.retain(|o| o.remaining > 0);
                if *rested > 0 {
                    model.orders.push(Order {
                        id: p.id,
                        owner: p.owner,
                        side: p.side,
                        price: p.price,
                        remaining: *rested,
                        sequence: model.next_sequence,
                    });
                    model.orders.sort_unstable_by_key(|o| o.id);
                    model.next_sequence += 1;
                }
            }
            (Command::Cancel { id, .. }, Outcome::Cancelled) => model.orders.retain(|o| o.id != id),
            (_, Outcome::Rejected(_)) => {}
            _ => unreachable!("invalid command/outcome pair in test model"),
        }

        for (id, account) in &mut model.accounts {
            let own = || model.orders.iter().filter(|o| o.owner == *id);
            let base_hold = own()
                .filter(|o| o.side == Side::Sell)
                .map(|o| o.remaining)
                .sum::<u64>();
            let quote_hold = own()
                .filter(|o| o.side == Side::Buy)
                .map(|o| o.price * o.remaining)
                .sum::<u64>();
            let [base, quote] = assets[*id as usize];
            account.base = expected_balance(base, base_hold);
            account.quote = expected_balance(quote, quote_hold);
        }

        let receipt = engine.execute(i as u64, cmd);
        prop_assert_eq!(receipt.position, i as u64);
        prop_assert_eq!(receipt.id, id);
        prop_assert_eq!(&receipt.outcome, &expected);
        prop_assert_eq!(
            &engine.snapshot(),
            &model,
            "after command {} ({:?})",
            i,
            cmd
        );
        prop_assert!(engine.verify().is_ok());
        receipts.push(receipt);
    }
    let mut replay = Engine::new(&funding).unwrap();
    let again: Vec<_> = trace
        .into_iter()
        .enumerate()
        .map(|(i, c)| replay.execute(i as u64, c))
        .collect();
    prop_assert_eq!(canonical_bytes(&receipts), canonical_bytes(&again));
    prop_assert_eq!(
        canonical_bytes(&engine.snapshot()),
        canonical_bytes(&replay.snapshot())
    );
    Ok(())
}

proptest! {
    #[test]
    fn bounded_sequences_preserve_assets_priority_atomicity_and_replay(
        trace in prop::collection::vec(commands(), 1..96)
    ) {
        check_sequence(trace)?;
    }
}
