//! The per-launch bearer token (ADR-015 decision 4).
//!
//! The shell generates one token per launch and hands it to the core in the
//! environment. It is never written to disk and never placed in `argv`, which is
//! world-readable through the process listing.
//!
//! The encoding matches Python's `secrets.token_urlsafe(32)`: 32 random bytes,
//! base64url without padding, 43 characters. The API only requires 32 characters,
//! so the two implementations are compatible without being identical.

use base64::{Engine as _, engine::general_purpose::URL_SAFE_NO_PAD};

/// Random bytes behind every token. 32 bytes is 256 bits.
pub const TOKEN_BYTES: usize = 32;

/// The API refuses a shorter token (`indexa.api.config.MINIMUM_TOKEN_LENGTH`).
pub const MINIMUM_TOKEN_LENGTH: usize = 32;

/// Generate a token from the operating system's cryptographic random source.
pub fn generate() -> String {
    let mut bytes = [0u8; TOKEN_BYTES];
    getrandom::fill(&mut bytes).expect("the operating system CSPRNG is unavailable");
    URL_SAFE_NO_PAD.encode(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_token_clears_the_api_minimum() {
        assert!(generate().len() >= MINIMUM_TOKEN_LENGTH);
    }

    #[test]
    fn a_token_is_url_safe() {
        let token = generate();
        assert!(
            token
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_'),
            "{token} contains a character that needs escaping"
        );
    }

    #[test]
    fn two_launches_never_share_a_token() {
        let first = generate();
        let second = generate();
        assert_ne!(first, second);
    }
}
