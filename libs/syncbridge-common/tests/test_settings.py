import json

import pytest
from syncbridge_common.settings import ConfigurationError, ServiceSettings, load_settings

KEY_A = "a" * 32
KEY_B = "b" * 32


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SERVICE_NAME", "demo-service")
    monkeypatch.setenv("API_KEYS", json.dumps({"external-client": KEY_A}))
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    return monkeypatch


def test_loads_from_environment(env):
    settings = load_settings(ServiceSettings)

    assert settings.service_name == "demo-service"
    assert settings.log_level == "INFO"
    assert settings.api_keys["external-client"].get_secret_value() == KEY_A


def test_missing_secret_is_named(env):
    env.delenv("API_KEYS")

    with pytest.raises(ConfigurationError, match="API_KEYS"):
        load_settings(ServiceSettings)


@pytest.mark.parametrize(
    "keys",
    [
        {},
        {"external-client": "too-short"},
        {"external-client": "change-me-" + "x" * 32},
        {"external-client": KEY_B, "order-service": KEY_B},
    ],
    ids=["empty", "short", "placeholder", "shared"],
)
def test_unsafe_keys_are_rejected_without_revealing_them(env, keys):
    env.setenv("API_KEYS", json.dumps(keys))

    with pytest.raises(ConfigurationError, match="API_KEYS") as error:
        load_settings(ServiceSettings)

    for value in keys.values():
        assert value not in str(error.value)
    assert error.value.__cause__ is None


def test_malformed_json_is_reported_without_its_content(env):
    env.setenv("API_KEYS", "{not-json-secret")

    with pytest.raises(ConfigurationError) as error:
        load_settings(ServiceSettings)

    assert "not-json-secret" not in str(error.value)


def test_secrets_are_hidden_in_repr(env):
    assert KEY_A not in repr(load_settings(ServiceSettings))
