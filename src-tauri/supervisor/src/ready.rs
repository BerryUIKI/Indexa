//! The ready line (ADR-015 decision 3).
//!
//! The core prints exactly one line on stdout once its database is migrated,
//! audited, and its socket is accepting:
//!
//! ```text
//! INDEXA_API_READY port=51234
//! ```
//!
//! Anything else on stdout is ignored. A line that does not name a usable port is
//! not a readiness signal, and the supervisor keeps waiting until its deadline.

/// The prefix the core prints immediately before the port.
pub const READY_PREFIX: &str = "INDEXA_API_READY port=";

/// Return the port from a ready line, or `None` if this is not one.
///
/// Port 0 is rejected: it is what the core asks the operating system for, never
/// what the operating system grants, so a core that announces 0 is not listening.
pub fn parse_ready_line(line: &str) -> Option<u16> {
    let line = line.trim_end_matches(['\r', '\n']);
    let port: u16 = line.strip_prefix(READY_PREFIX)?.trim().parse().ok()?;
    (port != 0).then_some(port)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_ready_line_carries_the_port() {
        assert_eq!(parse_ready_line("INDEXA_API_READY port=51234"), Some(51234));
    }

    #[test]
    fn the_windows_line_ending_is_tolerated() {
        assert_eq!(
            parse_ready_line("INDEXA_API_READY port=51234\r\n"),
            Some(51234)
        );
    }

    #[test]
    fn port_zero_is_not_readiness() {
        assert_eq!(parse_ready_line("INDEXA_API_READY port=0"), None);
    }

    #[test]
    fn a_port_above_the_range_is_not_readiness() {
        assert_eq!(parse_ready_line("INDEXA_API_READY port=70000"), None);
    }

    #[test]
    fn other_output_is_not_readiness() {
        for line in [
            "",
            "INFO:     Uvicorn running on http://127.0.0.1:51234",
            "INDEXA_API_READY",
            "INDEXA_API_READY port=",
            "INDEXA_API_READY port=abc",
            "indexa_api_ready port=51234",
        ] {
            assert_eq!(
                parse_ready_line(line),
                None,
                "{line:?} was treated as ready"
            );
        }
    }
}
