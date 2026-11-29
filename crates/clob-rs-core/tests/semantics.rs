use Side::{Buy, Sell};
use Tif::{Gtc, Ioc};
use clob_rs_core::*;

fn market() -> Engine {
    Engine::new(
        &(1..=4)
            .map(|owner| Funding {
                owner,
                base: 20,
                quote: 200,
            })
            .collect::<Vec<_>>(),
    )
    .unwrap()
}
fn place(id: u64, owner: u64, side: Side, price: u64, quantity: u64, tif: Tif) -> Command {
    Command::Place(Place {
        id,
        owner,
        side,
        price,
        quantity,
        tif,
    })
}
fn cancel(id: u64, owner: u64) -> Command {
    Command::Cancel { id, owner }
}
fn apply(e: &mut Engine, c: Command) -> Outcome {
    let r = e.execute(17, c);
    assert_eq!(r.position, 17);
    e.verify().unwrap();
    r.outcome
}
fn accepted(e: &mut Engine, c: Command) {
    assert!(!matches!(apply(e, c), Outcome::Rejected(_)));
}
fn rejected(e: &mut Engine, c: Command, reason: Reject) {
    let before = e.snapshot();
    assert_eq!(apply(e, c), Outcome::Rejected(reason));
    assert_eq!(e.snapshot(), before);
}
fn cash(e: &Engine, owner: u64) -> [u64; 4] {
    let a = e.snapshot().accounts[&owner];
    [
        a.base.available,
        a.base.reserved,
        a.quote.available,
        a.quote.reserved,
    ]
}

#[test]
fn best_ask_then_fifo_and_partial_maker_at_multiple_levels() {
    let mut e = market();
    for cmd in [
        place(5, 1, Sell, 10, 4, Gtc),
        place(99, 2, Sell, 9, 2, Gtc),
        place(1, 3, Sell, 9, 3, Gtc),
    ] {
        accepted(&mut e, cmd);
    }
    let result = apply(&mut e, place(0, 4, Buy, 12, 6, Gtc));
    assert_eq!(
        result,
        Outcome::Placed {
            fills: vec![
                Fill {
                    maker: 99,
                    price: 9,
                    quantity: 2
                },
                Fill {
                    maker: 1,
                    price: 9,
                    quantity: 3
                },
                Fill {
                    maker: 5,
                    price: 10,
                    quantity: 1
                }
            ],
            rested: 0,
            expired: 0
        }
    );
    assert_eq!(cash(&e, 4), [26, 0, 145, 0]);
    assert_eq!(cash(&e, 1), [16, 3, 210, 0]);
    assert_eq!(e.orders().next().unwrap().sequence, 0);
    assert_eq!(e.orders().next().unwrap().remaining, 3);
}

#[test]
fn best_bid_sets_sell_price_and_sell_ioc_releases_only_residual() {
    let mut e = market();
    for cmd in [place(1, 1, Buy, 9, 2, Gtc), place(2, 2, Buy, 11, 3, Gtc)] {
        accepted(&mut e, cmd);
    }
    assert_eq!(
        apply(&mut e, place(3, 3, Sell, 9, 7, Ioc)),
        Outcome::Placed {
            fills: vec![
                Fill {
                    maker: 2,
                    price: 11,
                    quantity: 3
                },
                Fill {
                    maker: 1,
                    price: 9,
                    quantity: 2
                }
            ],
            rested: 0,
            expired: 2
        }
    );
    assert_eq!(cash(&e, 3), [15, 0, 251, 0]);
    assert_eq!(cash(&e, 2), [23, 0, 167, 0]);
    assert_eq!(e.orders().len(), 0);
}

#[test]
fn price_improvement_is_released_once_across_two_fills_and_cancel() {
    let mut e = market();
    accepted(&mut e, place(1, 1, Sell, 7, 2, Gtc));
    accepted(&mut e, place(2, 2, Buy, 10, 6, Gtc));
    assert_eq!(cash(&e, 2), [22, 0, 146, 40]);
    accepted(&mut e, place(3, 3, Sell, 8, 1, Ioc));
    assert_eq!(cash(&e, 2), [23, 0, 146, 30]);
    assert_eq!(apply(&mut e, cancel(2, 2)), Outcome::Cancelled);
    assert_eq!(cash(&e, 2), [23, 0, 176, 0]);
    rejected(&mut e, cancel(2, 2), Reject::UnknownOrder);
}

#[test]
fn ioc_buy_refund_leaves_other_collateral_intact_and_id_consumed() {
    let mut e = market();
    accepted(&mut e, place(1, 1, Buy, 4, 2, Gtc));
    accepted(&mut e, place(2, 2, Sell, 7, 2, Gtc));
    assert_eq!(
        apply(&mut e, place(3, 1, Buy, 10, 3, Ioc)),
        Outcome::Placed {
            fills: vec![Fill {
                maker: 2,
                price: 7,
                quantity: 2
            }],
            rested: 0,
            expired: 1
        }
    );
    assert_eq!(cash(&e, 1), [22, 0, 178, 8]);
    rejected(&mut e, cancel(2, 2), Reject::UnknownOrder);
    for id in [2, 3] {
        rejected(&mut e, place(id, 4, Buy, 1, 1, Gtc), Reject::DuplicateId);
    }
}

#[test]
fn full_limit_prefunding_and_shared_balance_prevent_overspending() {
    let mut e = market();
    accepted(&mut e, place(1, 2, Sell, 1, 3, Gtc));
    rejected(
        &mut e,
        place(2, 1, Buy, 100, 3, Ioc),
        Reject::InsufficientFunds,
    );
    accepted(&mut e, place(2, 1, Buy, 1, 3, Ioc));
    accepted(&mut e, place(3, 1, Buy, 98, 2, Gtc));
    rejected(
        &mut e,
        place(4, 1, Buy, 1, 2, Gtc),
        Reject::InsufficientFunds,
    );
    accepted(&mut e, place(4, 2, Sell, 120, 17, Gtc));
    rejected(
        &mut e,
        place(5, 2, Sell, 120, 1, Gtc),
        Reject::InsufficientFunds,
    );
}

#[test]
fn rejection_atomicity_validation_ownership_and_global_ids() {
    let mut e = market();
    for (cmd, reason) in [
        (place(7, 8, Buy, 2, 1, Gtc), Reject::UnknownAccount),
        (place(7, 1, Sell, 0, 1, Gtc), Reject::InvalidPrice),
        (place(7, 1, Buy, 2, 0, Gtc), Reject::InvalidQuantity),
        (place(7, 1, Buy, u64::MAX, 2, Ioc), Reject::Overflow),
        (cancel(7, 1), Reject::UnknownOrder),
    ] {
        rejected(&mut e, cmd, reason);
    }
    accepted(&mut e, place(7, 1, Sell, 9, 2, Gtc));
    rejected(&mut e, cancel(7, 2), Reject::Unauthorized);
    rejected(&mut e, place(7, 3, Buy, 2, 1, Gtc), Reject::DuplicateId);
    accepted(&mut e, cancel(7, 1));
    rejected(&mut e, cancel(7, 1), Reject::UnknownOrder);
    rejected(&mut e, place(7, 3, Buy, 2, 1, Gtc), Reject::DuplicateId);
    accepted(&mut e, place(0, 1, Buy, 2, 1, Ioc));
    rejected(&mut e, place(0, 1, Buy, 2, 1, Gtc), Reject::DuplicateId);
    assert_eq!(e.snapshot().next_sequence, 1);
}

#[test]
fn later_self_trade_rolls_back_whole_path_but_unreached_self_is_allowed() {
    let mut e = market();
    accepted(&mut e, place(1, 1, Sell, 8, 2, Gtc));
    accepted(&mut e, place(2, 2, Sell, 9, 2, Gtc));
    rejected(&mut e, place(3, 2, Buy, 10, 3, Gtc), Reject::SelfTrade);
    accepted(&mut e, place(3, 2, Buy, 10, 2, Gtc));
    assert_eq!(cash(&e, 2), [20, 2, 184, 0]);
    assert_eq!(e.orders().len(), 1);
}

#[test]
fn stable_batch_policy_and_same_batch_unknown_cancel() {
    let mut e = market();
    accepted(&mut e, place(1, 1, Sell, 10, 1, Gtc));
    let mut batch = [
        place(9, 2, Buy, 10, 1, Gtc),
        cancel(9, 2),
        place(8, 3, Buy, 10, 1, Gtc),
        cancel(1, 1),
    ];
    canonicalize(&mut batch);
    assert_eq!(
        batch,
        [
            cancel(9, 2),
            cancel(1, 1),
            place(9, 2, Buy, 10, 1, Gtc),
            place(8, 3, Buy, 10, 1, Gtc)
        ]
    );
    let receipts: Vec<_> = batch
        .into_iter()
        .enumerate()
        .map(|(i, c)| e.execute(i as u64, c))
        .collect();
    assert_eq!(
        receipts[0],
        Receipt {
            position: 0,
            id: 9,
            outcome: Outcome::Rejected(Reject::UnknownOrder)
        }
    );
    assert_eq!(receipts[1].outcome, Outcome::Cancelled);
    let orders = e.snapshot().orders;
    assert_eq!(
        (
            orders[0].id,
            orders[0].sequence,
            orders[1].id,
            orders[1].sequence
        ),
        (8, 2, 9, 1)
    );
    e.verify().unwrap();
}

#[test]
fn max_supply_can_settle_and_impossible_genesis_is_rejected() {
    let mut funding = [
        Funding {
            owner: 1,
            base: 0,
            quote: u64::MAX,
        },
        Funding {
            owner: 2,
            base: 1,
            quote: 0,
        },
    ];
    let mut e = Engine::new(&funding).unwrap();
    accepted(&mut e, place(1, 1, Buy, u64::MAX, 1, Gtc));
    accepted(&mut e, place(2, 2, Sell, 1, 1, Ioc));
    assert_eq!(cash(&e, 2), [0, 0, u64::MAX, 0]);
    funding[1].quote = 1;
    assert!(Engine::new(&funding).is_err());
    assert!(Engine::new(&[funding[0]; 2]).is_err());
}
