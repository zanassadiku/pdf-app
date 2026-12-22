from types import SimpleNamespace

import fakeredis
import pytest
from fastapi import HTTPException

from app.deps import rate_limit


def _hit(ip, r, settings):
    rate_limit(SimpleNamespace(client=SimpleNamespace(host=ip)), r, settings, None)


@pytest.fixture
def limited(settings):
    settings.rate_limit_per_minute = 2
    return settings


def _exhausted(ip, r, settings):
    try:
        _hit(ip, r, settings)
    except HTTPException as e:
        return e.status_code == 429
    return False


def test_ipv6_addresses_in_same_64_share_a_bucket(limited, redis_client):
    _hit("2001:db8:1:2::1", redis_client, limited)
    _hit("2001:db8:1:2:aaaa:bbbb:cccc:dddd", redis_client, limited)
    assert _exhausted("2001:db8:1:2::ffff", redis_client, limited)


def test_different_64s_do_not_share_a_bucket(limited, redis_client):
    _hit("2001:db8:1:2::1", redis_client, limited)
    _hit("2001:db8:1:2::2", redis_client, limited)
    assert not _exhausted("2001:db8:1:3::1", redis_client, limited)


def test_ipv4_is_keyed_per_address(limited, redis_client):
    _hit("203.0.113.5", redis_client, limited)
    _hit("203.0.113.5", redis_client, limited)
    assert _exhausted("203.0.113.5", redis_client, limited)
    assert not _exhausted("203.0.113.6", redis_client, limited)
    assert any(k.startswith("rate:203.0.113.5:") for k in redis_client.keys("*"))


def test_unparsable_address_falls_back_to_raw_string(limited, redis_client):
    _hit("unknown", redis_client, limited)
    assert any(k.startswith("rate:unknown:") for k in redis_client.keys("*"))
