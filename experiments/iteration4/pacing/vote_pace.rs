//! Select the one research chain parameter once, before the validator starts.
use anyhow::{Context, Result, bail};
use monad_chain_config::{
    MockChainConfig,
    revision::{CHAIN_PARAMS_LATEST, ChainParams},
};
use std::time::Duration;

struct ResearchPace<const MILLIS: u64>;

impl<const MILLIS: u64> ResearchPace<MILLIS> {
    const PARAMS: ChainParams = ChainParams {
        vote_pace: Duration::from_millis(MILLIS),
        ..CHAIN_PARAMS_LATEST
    };
}

fn parameters(setting: Option<&str>) -> Result<&'static ChainParams> {
    Ok(match setting {
        None | Some("300") => &CHAIN_PARAMS_LATEST,
        Some("100") => &ResearchPace::<100>::PARAMS,
        Some("150") => &ResearchPace::<150>::PARAMS,
        Some("200") => &ResearchPace::<200>::PARAMS,
        Some("400") => &ResearchPace::<400>::PARAMS,
        Some(value) => bail!("invalid CLOB_RESEARCH_VOTE_PACE_MS {value:?} (expected 100, 150, 200, 300 or 400)"),
    })
}

pub(super) fn from_environment() -> Result<MockChainConfig> {
    let value = std::env::var_os("CLOB_RESEARCH_VOTE_PACE_MS");
    let setting = value.as_ref().map(|s| s.to_str().context("vote pace must be UTF-8")).transpose()?;
    let params = parameters(setting)?;
    eprintln!("research_vote_pace_ms={}", params.vote_pace.as_millis());
    Ok(MockChainConfig::new(params))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_requested_vote_pace_changes_from_pinned_latest_revision() {
        assert_eq!(parameters(None).unwrap(), &CHAIN_PARAMS_LATEST);
        for ms in [100, 150, 200, 300, 400] {
            let expected = ChainParams {
                vote_pace: Duration::from_millis(ms),
                ..CHAIN_PARAMS_LATEST
            };
            assert_eq!(*parameters(Some(&ms.to_string())).unwrap(), expected);
        }
        for unsupported in ["", "0", "25", " 100", "350", "500"] {
            assert!(parameters(Some(unsupported)).is_err());
        }
    }
}
