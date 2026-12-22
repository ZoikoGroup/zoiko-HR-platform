"""HR_SECRET_KEY signs every login token, signed file link and support grant. A missing or publicly known key must stop
the server from starting (it used to fall back to "test-secret", which anyone could read in config.py); only a test run
gets a built-in key."""

import logging

import pytest

from app import config


@pytest.fixture
def outside_tests(monkeypatch):
    monkeypatch.setattr(config, "_running_tests", lambda: False)


def test_an_unset_key_refuses_startup(outside_tests):
    with pytest.raises(ValueError, match="HR_SECRET_KEY is not set"):
        config.checked_secret_key("")
    with pytest.raises(ValueError, match="HR_SECRET_KEY is not set"):
        config.checked_secret_key("   ")


@pytest.mark.parametrize("value", ["test-secret", "TEST-SECRET", "changeme", "ci-test-secret-key-not-for-production",
                                   config.TEST_SECRET_KEY])
def test_a_publicly_known_key_refuses_startup(outside_tests, value):
    with pytest.raises(ValueError, match="publicly known"):
        config.checked_secret_key(value)


def test_a_short_key_starts_but_is_logged_loudly(outside_tests, caplog):
    with caplog.at_level(logging.ERROR, logger="zoiko"):
        assert config.checked_secret_key("Xq7#pLm2") == "Xq7#pLm2"
    assert "only 8 characters" in caplog.text


def test_a_strong_key_is_used_as_is(outside_tests, caplog):
    strong = "k3J9vQx2LmP8sR4tW6yZ1aB5cD7eF0gHiJ"
    with caplog.at_level(logging.ERROR, logger="zoiko"):
        assert config.checked_secret_key(strong) == strong
    assert caplog.text == ""


def test_a_test_run_gets_a_built_in_key_only_when_none_is_set(monkeypatch):
    monkeypatch.setattr(config, "_running_tests", lambda: True)
    assert config.checked_secret_key("") == config.TEST_SECRET_KEY
    assert config.checked_secret_key("ci-test-secret-key-not-for-production") == "ci-test-secret-key-not-for-production"


def test_the_settings_field_runs_the_check_and_has_no_usable_default(outside_tests, monkeypatch):
    monkeypatch.setenv("HR_SECRET_KEY", "test-secret")
    with pytest.raises(Exception, match="publicly known"):
        config.Settings(_env_file=None)
    assert config.Settings.model_fields["SECRET_KEY"].default == ""
