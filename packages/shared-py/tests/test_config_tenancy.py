from __future__ import annotations

import pytest
from opencg_shared import openCGConfig
from pydantic import ValidationError


def test_for_tenant_returns_a_copy_acting_for_a_listed_tenant():
    cfg = openCGConfig.model_validate({"tenancy": {"tenants": ["default", "acme"]}})

    scoped = cfg.for_tenant("acme")

    assert scoped.tenant == "acme"
    assert cfg.tenant == "default"


def test_for_tenant_refuses_an_unlisted_tenant():
    with pytest.raises(ValueError, match="ghost"):
        openCGConfig().for_tenant("ghost")


@pytest.mark.parametrize("bad", ["Acme", "a b", "-acme", "", "x" * 64, "../etc"])
def test_the_deployment_tenant_name_is_checked_without_a_tenants_list(bad):
    with pytest.raises(ValidationError, match="must match"):
        openCGConfig.model_validate({"tenant": bad})


def test_a_valid_deployment_tenant_alone_lists_itself():
    assert openCGConfig.model_validate({"tenant": "acme"}).tenancy.tenants == ["acme"]
