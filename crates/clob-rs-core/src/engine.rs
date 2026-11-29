use crate::types::*;
use std::collections::{BTreeMap, BTreeSet};

type Book = BTreeSet<(u64, u64, u64)>;

impl Order {
    pub(crate) fn key(&self) -> (u64, u64, u64) {
        let price_key = match self.side {
            Side::Buy => !self.price,
            Side::Sell => self.price,
        };
        (price_key, self.sequence, self.id)
    }
}

#[derive(Clone, Default)]
pub struct Engine {
    pub(crate) accounts: BTreeMap<u64, Account>,
    pub(crate) orders: BTreeMap<u64, Order>,
    pub(crate) used: BTreeSet<u64>,
    bids: Book,
    asks: Book,
    pub(crate) next_sequence: u64,
    pub(crate) supply: [u64; 2],
}

impl Balance {
    fn debit(value: &mut u64, amount: u64) {
        *value = value.checked_sub(amount).expect("funds preflighted");
    }
    fn credit(value: &mut u64, amount: u64) {
        *value = value
            .checked_add(amount)
            .expect("bounded by genesis supply");
    }
    fn reserve(&mut self, amount: u64) {
        Self::debit(&mut self.available, amount);
        Self::credit(&mut self.reserved, amount);
    }
    fn release(&mut self, amount: u64) {
        Self::debit(&mut self.reserved, amount);
        Self::credit(&mut self.available, amount);
    }
}

impl Account {
    fn collateral(&mut self, side: Side) -> &mut Balance {
        match side {
            Side::Buy => &mut self.quote,
            Side::Sell => &mut self.base,
        }
    }
}

fn reservation(side: Side, price: u64, lots: u64) -> Result<u64, Reject> {
    match side {
        Side::Buy => price.checked_mul(lots).ok_or(Reject::Overflow),
        Side::Sell => Ok(lots),
    }
}

impl Engine {
    pub fn new(funding: &[Funding]) -> Result<Self, &'static str> {
        let mut engine = Self::default();
        for f in funding {
            let account = Account {
                base: Balance {
                    available: f.base,
                    reserved: 0,
                },
                quote: Balance {
                    available: f.quote,
                    reserved: 0,
                },
            };
            if engine.accounts.insert(f.owner, account).is_some() {
                return Err("duplicate account");
            }
            for (supply, units) in engine.supply.iter_mut().zip([f.base, f.quote]) {
                *supply = supply.checked_add(units).ok_or("genesis supply overflow")?;
            }
        }
        Ok(engine)
    }

    pub fn orders(&self) -> impl ExactSizeIterator<Item = &Order> {
        self.orders.values()
    }

    pub(crate) fn book(&self, side: Side) -> &Book {
        match side {
            Side::Buy => &self.bids,
            Side::Sell => &self.asks,
        }
    }

    fn book_mut(&mut self, side: Side) -> &mut Book {
        match side {
            Side::Buy => &mut self.bids,
            Side::Sell => &mut self.asks,
        }
    }

    pub fn execute(&mut self, position: u64, command: Command) -> Receipt {
        let (id, result) = match command {
            Command::Place(p) => (p.id, self.place(p)),
            Command::Cancel { id, owner } => (id, self.cancel(id, owner)),
        };
        Receipt {
            position,
            id,
            outcome: result.unwrap_or_else(Outcome::Rejected),
        }
    }

    fn cancel(&mut self, id: u64, owner: u64) -> Result<Outcome, Reject> {
        let order = *self.orders.get(&id).ok_or(Reject::UnknownOrder)?;
        if order.owner != owner {
            return Err(Reject::Unauthorized);
        }
        let amount = reservation(order.side, order.price, order.remaining)?;
        self.accounts
            .get_mut(&owner)
            .unwrap()
            .collateral(order.side)
            .release(amount);
        self.remove(order);
        Ok(Outcome::Cancelled)
    }

    fn remove(&mut self, order: Order) {
        self.orders.remove(&order.id);
        self.book_mut(order.side).remove(&order.key());
    }

    /// Build the smallest private book on which a single command can observe
    /// the same v1 matching path. Business validation still happens in execute.
    pub(crate) fn command_view(&self, command: Command) -> Self {
        let mut local = Self {
            next_sequence: self.next_sequence,
            ..Self::default()
        };
        match command {
            Command::Cancel { id, .. } => {
                if let Some(&order) = self.orders.get(&id) {
                    local.write_order(id, Some(order));
                }
            }
            Command::Place(p) if p.quantity != 0 && p.price != 0 => {
                let mut remaining = p.quantity;
                for &(_, _, id) in self.book(p.side.opposite()) {
                    let maker = self.orders[&id];
                    let crosses = match p.side {
                        Side::Buy => maker.price <= p.price,
                        Side::Sell => maker.price >= p.price,
                    };
                    if !crosses {
                        break;
                    }
                    local.write_order(id, Some(maker));
                    remaining = remaining.saturating_sub(maker.remaining);
                    if remaining == 0 || maker.owner == p.owner {
                        break;
                    }
                }
            }
            Command::Place(_) => {}
        }
        local
    }

    pub(crate) fn write_order(&mut self, id: u64, after: Option<Order>) {
        if let Some(&before) = self.orders.get(&id) {
            self.remove(before);
        }
        if let Some(order) = after {
            self.book_mut(order.side).insert(order.key());
            self.orders.insert(id, order);
        }
    }

    fn place(&mut self, p: Place) -> Result<Outcome, Reject> {
        let account = self
            .accounts
            .get_mut(&p.owner)
            .ok_or(Reject::UnknownAccount)?;
        if self.used.contains(&p.id) {
            return Err(Reject::DuplicateId);
        }
        if p.price == 0 {
            return Err(Reject::InvalidPrice);
        }
        if p.quantity == 0 {
            return Err(Reject::InvalidQuantity);
        }
        let amount = reservation(p.side, p.price, p.quantity)?;
        if account.collateral(p.side).available < amount {
            return Err(Reject::InsufficientFunds);
        }

        let mut remaining = p.quantity;
        let mut fills = Vec::new();
        for &(_, _, id) in self.book(p.side.opposite()) {
            let maker = &self.orders[&id];
            let crosses = match p.side {
                Side::Buy => maker.price <= p.price,
                Side::Sell => maker.price >= p.price,
            };
            if !crosses {
                break;
            }
            if maker.owner == p.owner {
                return Err(Reject::SelfTrade);
            }
            let quantity = remaining.min(maker.remaining);
            fills.push(Fill {
                maker: id,
                price: maker.price,
                quantity,
            });
            remaining = remaining.checked_sub(quantity).unwrap();
            if remaining == 0 {
                break;
            }
        }

        let rests = p.tif == Tif::Gtc && remaining > 0;
        let sequence = self.next_sequence;
        if rests {
            self.next_sequence = sequence.checked_add(1).ok_or(Reject::Overflow)?;
        }
        self.used.insert(p.id);
        self.accounts
            .get_mut(&p.owner)
            .unwrap()
            .collateral(p.side)
            .reserve(amount);
        for fill in &fills {
            self.settle(p, fill);
        }
        if rests {
            let order = Order {
                id: p.id,
                owner: p.owner,
                side: p.side,
                price: p.price,
                remaining,
                sequence,
            };
            self.orders.insert(order.id, order);
            self.book_mut(order.side).insert(order.key());
        } else if remaining > 0 {
            let unused =
                reservation(p.side, p.price, remaining).expect("bounded by initial reservation");
            self.accounts
                .get_mut(&p.owner)
                .unwrap()
                .collateral(p.side)
                .release(unused);
        }
        let (rested, expired) = if rests {
            (remaining, 0)
        } else {
            (0, remaining)
        };
        Ok(Outcome::Placed {
            fills,
            rested,
            expired,
        })
    }

    fn settle(&mut self, taker: Place, fill: &Fill) {
        let maker = self.orders[&fill.maker];
        let (buyer, seller, buy_limit) = match taker.side {
            Side::Buy => (taker.owner, maker.owner, taker.price),
            Side::Sell => (maker.owner, taker.owner, maker.price),
        };
        let cost = fill
            .price
            .checked_mul(fill.quantity)
            .expect("covered by buy reservation");
        let debit = buy_limit
            .checked_mul(fill.quantity)
            .expect("covered by buy reservation");
        let buyer = self.accounts.get_mut(&buyer).unwrap();
        Balance::debit(&mut buyer.quote.reserved, debit);
        Balance::credit(&mut buyer.quote.available, debit.checked_sub(cost).unwrap());
        Balance::credit(&mut buyer.base.available, fill.quantity);
        let seller = self.accounts.get_mut(&seller).unwrap();
        Balance::debit(&mut seller.base.reserved, fill.quantity);
        Balance::credit(&mut seller.quote.available, cost);
        if maker.remaining == fill.quantity {
            self.remove(maker);
        } else {
            self.orders.get_mut(&maker.id).unwrap().remaining =
                maker.remaining.checked_sub(fill.quantity).unwrap();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exhausted_resting_sequence_rolls_back_prospective_fills() {
        let mut e = Engine::new(&[
            Funding {
                owner: 1,
                base: 1,
                quote: 0,
            },
            Funding {
                owner: 2,
                base: 0,
                quote: 10,
            },
        ])
        .unwrap();
        let offer = Place {
            id: 0,
            owner: 1,
            side: Side::Sell,
            price: 1,
            quantity: 1,
            tif: Tif::Gtc,
        };
        e.execute(0, Command::Place(offer));
        e.next_sequence = u64::MAX;
        let before = e.snapshot();
        let bid = Place {
            id: 1,
            owner: 2,
            side: Side::Buy,
            quantity: 2,
            ..offer
        };
        assert_eq!(
            e.execute(1, Command::Place(bid)).outcome,
            Outcome::Rejected(Reject::Overflow)
        );
        assert_eq!(e.snapshot(), before);
        assert!(matches!(
            e.execute(
                2,
                Command::Place(Place {
                    tif: Tif::Ioc,
                    ..bid
                })
            )
            .outcome,
            Outcome::Placed { expired: 1, .. }
        ));
        e.verify().unwrap();
    }
}
