"""Configuration is read from the environment and refused when unsafe (ADR-015)."""

from __future__ import annotations

from pathlib import Path

import pytest

from indexa.api.config import ApiConfig, ConfigError

GOOD_TOKEN = "a" * 32
ENV = {"INDEXA_API_TOKEN": GOOD_TOKEN, "INDEXA_DB_PATH": "indexa.db"}


def test_a_complete_environment_builds_a_loopback_config() -> None:
    config = ApiConfig.from_env(ENV)

    assert config.token == GOOD_TOKEN
    assert config.host == "127.0.0.1"
    assert config.port == 0


def test_a_missing_token_stops_the_process() -> None:
    with pytest.raises(ConfigError, match="INDEXA_API_TOKEN"):
        ApiConfig.from_env({"INDEXA_DB_PATH": "indexa.db"})


def test_a_missing_database_path_stops_the_process() -> None:
    with pytest.raises(ConfigError, match="INDEXA_DB_PATH"):
        ApiConfig.from_env({"INDEXA_API_TOKEN": GOOD_TOKEN})


def test_a_short_token_is_refused() -> None:
    with pytest.raises(ConfigError, match="at least 32"):
        ApiConfig(token="short", db_path=Path("indexa.db"))


def test_a_non_loopback_host_is_refused() -> None:
    with pytest.raises(ConfigError, match="loopback"):
        ApiConfig(token=GOOD_TOKEN, db_path=Path("indexa.db"), host="0.0.0.0")


def test_an_impossible_port_is_refused() -> None:
    with pytest.raises(ConfigError, match="port"):
        ApiConfig(token=GOOD_TOKEN, db_path=Path("indexa.db"), port=70000)


def test_a_non_numeric_port_stops_the_process() -> None:
    with pytest.raises(ConfigError, match="must be an integer"):
        ApiConfig.from_env({**ENV, "INDEXA_API_PORT": "http"})


def test_stdin_shutdown_is_opt_in() -> None:
    """A process whose stdin is /dev/null must not exit the moment it starts."""
    assert ApiConfig.from_env(ENV).shutdown_on_stdin is False
    assert ApiConfig.from_env({**ENV, "INDEXA_SHUTDOWN_ON_STDIN": "1"}).shutdown_on_stdin is True
