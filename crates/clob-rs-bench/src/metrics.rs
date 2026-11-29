use clob_rs_core::{Command, Outcome, Receipt, Reject, Tif};
use serde::Serialize;
use std::collections::BTreeMap;

#[derive(Default, Serialize)]
pub struct Counts {
    pub attempted_commands: usize,
    pub completed_commands: usize,
    pub accepted_placements: usize,
    pub rejected_placements: usize,
    pub successful_cancellations: usize,
    pub failed_cancellations: usize,
    pub successful_commands: usize,
    pub rejected_commands: usize,
    pub rejections_by_reason: BTreeMap<Reject, usize>,
    pub fills: usize,
    pub filled_lots: u128,
    pub submitted_gtc: usize,
    pub submitted_ioc: usize,
}

impl Counts {
    pub fn from_receipts(commands: &[Command], receipts: &[Receipt]) -> Result<Self, &'static str> {
        let mut c = Counts {
            attempted_commands: commands.len(),
            completed_commands: receipts.len(),
            ..Self::default()
        };
        for (position, (cmd, receipt)) in commands.iter().zip(receipts).enumerate() {
            let id = match cmd {
                Command::Place(order) => order.id,
                Command::Cancel { id, .. } => *id,
            };
            if receipt.id != id {
                return Err("command/receipt order ID mismatch");
            }
            if receipt.position != position as u64 {
                return Err("receipt position differs from canonical command position");
            }
            if let Command::Place(order) = cmd {
                match order.tif {
                    Tif::Gtc => c.submitted_gtc += 1,
                    Tif::Ioc => c.submitted_ioc += 1,
                }
            }
            match (cmd, &receipt.outcome) {
                (Command::Place(_), Outcome::Placed { fills, .. }) => {
                    c.accepted_placements += 1;
                    c.fills += fills.len();
                    c.filled_lots += fills.iter().map(|f| u128::from(f.quantity)).sum::<u128>();
                }
                (Command::Cancel { .. }, Outcome::Cancelled) => c.successful_cancellations += 1,
                (_, Outcome::Rejected(reason)) => {
                    *c.rejections_by_reason.entry(*reason).or_default() += 1;
                    match cmd {
                        Command::Place(_) => c.rejected_placements += 1,
                        Command::Cancel { .. } => c.failed_cancellations += 1,
                    }
                }
                _ => return Err("command/receipt type mismatch"),
            }
        }
        c.successful_commands = c.accepted_placements + c.successful_cancellations;
        c.rejected_commands = c.rejected_placements + c.failed_cancellations;
        if c.attempted_commands != c.completed_commands
            || c.attempted_commands != c.successful_commands + c.rejected_commands
        {
            return Err("incomplete replay or inconsistent counts");
        }
        Ok(c)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use clob_rs_core::{Engine, Funding, Place, Side};

    fn mixed_trace() -> ([Command; 5], Vec<Receipt>) {
        let mut e = Engine::new(&[
            Funding {
                owner: 1,
                base: 2,
                quote: 0,
            },
            Funding {
                owner: 2,
                base: 0,
                quote: 3,
            },
        ])
        .unwrap();
        let offer = Place {
            id: 3,
            owner: 1,
            side: Side::Sell,
            price: 1,
            quantity: 2,
            tif: Tif::Gtc,
        };
        let take = Place {
            id: 4,
            owner: 2,
            side: Side::Buy,
            quantity: 1,
            ..offer
        };
        let cmds = [
            Command::Place(offer),
            Command::Place(take),
            Command::Place(take),
            Command::Cancel { id: 3, owner: 1 },
            Command::Cancel { id: 3, owner: 2 },
        ];
        let receipts: Vec<_> = cmds
            .iter()
            .enumerate()
            .map(|(i, c)| e.execute(i as u64, *c))
            .collect();
        (cmds, receipts)
    }

    #[test]
    fn rejects_wrong_receipt_ids_for_placements_and_cancellations() {
        let (commands, receipts) = mixed_trace();
        for index in 0..receipts.len() {
            let mut wrong = receipts.clone();
            wrong[index].id += 1;
            assert!(Counts::from_receipts(&commands, &wrong).is_err());
        }
    }

    #[test]
    fn rejects_out_of_position_receipts_even_for_repeated_commands() {
        let (commands, mut receipts) = mixed_trace();
        // The two placements are identical, so checking the ID and outcome type permits this swap.
        receipts.swap(1, 2);
        assert!(Counts::from_receipts(&commands, &receipts).is_err());
    }

    #[test]
    fn trades_and_business_rejections_have_separate_denominators() {
        let (cmds, receipts) = mixed_trace();
        let c = Counts::from_receipts(&cmds, &receipts).unwrap();
        assert_eq!(
            (
                c.attempted_commands,
                c.completed_commands,
                c.successful_commands,
                c.rejected_commands
            ),
            (5, 5, 3, 2)
        );
        assert_eq!(
            (
                c.accepted_placements,
                c.successful_cancellations,
                c.rejected_placements,
                c.failed_cancellations
            ),
            (2, 1, 1, 1)
        );
        assert_eq!((c.fills, c.filled_lots), (1, 1));
        assert_eq!(
            c.rejections_by_reason,
            BTreeMap::from([(Reject::DuplicateId, 1), (Reject::UnknownOrder, 1)])
        );
        assert!(Counts::from_receipts(&cmds, &receipts[..4]).is_err());
    }
}
