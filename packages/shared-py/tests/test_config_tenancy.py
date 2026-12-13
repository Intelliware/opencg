from __future__ import annotations

import pytest
from opencg_shared import openCGConfig


def test_for_tenant_returns_a_copy_acting_for_a_listed_tenant():
    cfg = openCGConfig.model_validate({"tenancy": {"tenants": ["default", "acme"]}})

    scoped = cfg.for_tenant("acme")

    assert scoped.tenant == "acme"
    assert cfg.tenant == "default"


def test_for_tenant_refuses_an_unlisted_tenant():
    with pytest.raises(ValueError, match="ghost"):
        openCGConfig().for_tenant("ghost")
