import pytest

from checkout_app.config import Role, Settings
from checkout_app.telemetry import build_resource


def test_defaults_from_role():
    settings = Settings.from_env({"ROLE": "checkout"})
    assert settings.role is Role.CHECKOUT
    assert settings.service_name == "checkout-api"
    assert settings.service_version == "0.1.0"
    assert settings.deployment_environment == "development"
    assert settings.chaos_enabled is False


def test_overrides():
    settings = Settings.from_env(
        {
            "ROLE": "inventory",
            "SERVICE_NAME": "inventory-eu",
            "SERVICE_VERSION": "2.0.0",
            "DEPLOYMENT_ENVIRONMENT": "production",
            "CHAOS_ENABLED": "true",
        }
    )
    assert (settings.service_name, settings.service_version, settings.deployment_environment) == (
        "inventory-eu",
        "2.0.0",
        "production",
    )
    assert settings.chaos_enabled is True


@pytest.mark.parametrize("env", [{}, {"ROLE": "payments"}])
def test_role_is_required(env):
    with pytest.raises(ValueError, match="ROLE"):
        Settings.from_env(env)


@pytest.mark.parametrize("environment", ["prod", "Production", "test"])
def test_environment_must_match_sentinel_values(environment):
    with pytest.raises(ValueError, match="DEPLOYMENT_ENVIRONMENT"):
        Settings.from_env({"ROLE": "checkout", "DEPLOYMENT_ENVIRONMENT": environment})


def test_resource_attributes():
    resource = build_resource(Settings.from_env({"ROLE": "checkout", "DEPLOYMENT_ENVIRONMENT": "staging"}))
    assert resource.attributes["service.name"] == "checkout-api"
    assert resource.attributes["service.version"] == "0.1.0"
    assert resource.attributes["deployment.environment"] == "staging"
    assert resource.attributes["service.instance.id"]
