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

// This oracle uses only public snapshots. It deliberately has no collateral
// mutation or book indexes and validates every outcome, including rejections.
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

fn check_sequence(trace: Vec<Command>) -> proptest::test_runner::TestCaseResult {
    let funding: Vec<_> = (0..4)
        .map(|owner| Funding {
            owner,
            base: 12,
            quote: 60,
        })
        .collect();
    let mut engine = Engine::new(&funding).unwrap();
    let mut receipts = Vec::new();
    let mut assets = [[12_i128, 60_i128]; 4];
    for (i, &cmd) in trace.iter().enumerate() {
        let before = engine.snapshot();
        let expected = expected_outcome(&before, cmd);
        let receipt = engine.execute(i as u64, cmd);
        let after = engine.snapshot();
        prop_assert_eq!(receipt.position, i as u64);
        prop_assert_eq!(&receipt.outcome, &expected);
        if matches!(expected, Outcome::Rejected(_)) {
            prop_assert_eq!(&before, &after);
        }
        if let (Command::Place(p), Outcome::Placed { fills, .. }) = (cmd, expected) {
            for fill in fills {
                let maker = before.orders.iter().find(|o| o.id == fill.maker).unwrap();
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
        }

        for (id, account) in &after.accounts {
            let own = || after.orders.iter().filter(|o| o.owner == *id);
            let base_hold = own()
                .filter(|o| o.side == Side::Sell)
                .map(|o| o.remaining)
                .sum::<u64>();
            let quote_hold = own()
                .filter(|o| o.side == Side::Buy)
                .map(|o| o.price * o.remaining)
                .sum::<u64>();
            prop_assert_eq!(account.base.reserved, base_hold);
            prop_assert_eq!(account.quote.reserved, quote_hold);
            let balances = [account.base, account.quote]
                .map(|b| i128::from(b.available) + i128::from(b.reserved));
            prop_assert_eq!(balances, assets[*id as usize]);
        }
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
