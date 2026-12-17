"""Patch refreshes must preserve the last usable card database."""

from io import BytesIO

import pytest

from bgtracker.data import cards


VALID = b'[{"id":"BG37_900","name":"Unholy Ritual","isBattlegroundsPoolSpell":true}]'


@pytest.fixture
def cache(monkeypatch, tmp_path):
    path = tmp_path / "cards.json"
    monkeypatch.setattr(cards, "CACHE_FILE", path)
    monkeypatch.setattr(cards, "_by_id", {})
    monkeypatch.setattr(cards, "_pool_spells", None)
    monkeypatch.setattr(cards, "_trinkets", None)
    return path


@pytest.mark.parametrize("payload", [b"<html>error</html>", b"[]", b'[{"id":"bad"}]'])
def test_bad_refresh_keeps_working_database(cache, monkeypatch, payload):
    cache.write_bytes(VALID)
    monkeypatch.setattr(cards.urllib.request, "urlopen", lambda *a, **kw: BytesIO(payload))
    assert cards.load(refresh=True)
    assert cache.read_bytes() == VALID
    assert cards.name("BG37_900") == "Unholy Ritual"


def test_corrupt_cache_retried_even_when_fresh(cache, monkeypatch):
    cache.write_bytes(b"[")
    monkeypatch.setattr(cards.urllib.request, "urlopen", lambda *a, **kw: BytesIO(VALID))
    assert cards.load()
    assert cards.pool_spell_ids() == {"BG37_900"}
    assert cache.read_bytes() == VALID
