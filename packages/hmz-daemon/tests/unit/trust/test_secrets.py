"""`hmz.trust.secrets`: a secret, what it is derived into, and the daemon's named store."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import stat
from typing import TYPE_CHECKING, Any

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from hmz.daemon._internal.trust import secrets

if TYPE_CHECKING:
    from pathlib import Path

RAW = bytes(range(20))
SECRET = secrets.Secret(RAW)


def hkdf(info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(RAW)


def test_a_secret_is_written_as_eight_groups_of_four_in_lowercase_base32() -> None:
    said = base64.b32encode(RAW).decode().lower()
    assert SECRET.text.split("-") == [said[at : at + 4] for at in range(0, 32, 4)]
    assert str(SECRET) == SECRET.text


def test_a_secret_is_read_back_without_spaces_dashes_or_capitals() -> None:
    typed = " " + SECRET.text.upper().replace("-", " - ") + "\n"
    assert secrets.Secret.read(typed) == SECRET
    assert secrets.Secret.read(SECRET.text.replace("-", "")) == SECRET


@pytest.mark.parametrize(
    "typed", ["", "abcd", SECRET.text + "a", "1" * 32, "0" * 32, "a" * 31 + "!"]
)
def test_what_is_not_a_secret_is_refused(typed: str) -> None:
    with pytest.raises(ValueError, match="A secret is 32"):
        secrets.Secret.read(typed)


def test_a_secret_is_twenty_random_bytes() -> None:
    with pytest.raises(ValueError, match="20 bytes"):
        secrets.Secret(b"short")
    assert len(secrets.generate().raw) == 20
    assert secrets.generate() != secrets.generate()


def test_repr_never_says_the_secret() -> None:
    assert SECRET.text not in repr(SECRET)
    assert SECRET.identity() in repr(SECRET)


def test_the_derivations_are_as_the_protocol_states() -> None:
    assert SECRET.psk() == hkdf(b"hmz psk")
    assert SECRET.seed("dht") == hkdf(b"hmz dht")
    assert SECRET.signal_key() == hkdf(b"hmz signal")
    mac = hmac.new(RAW, b"hmz id", hashlib.sha256).digest()
    assert SECRET.identity() == mac[:16].hex()
    room = hmac.new(RAW, b"hmz room 480000", hashlib.sha256).digest()[:20]
    assert SECRET.room(480000) == room
    assert SECRET.room(480001) != room


@pytest.mark.parametrize("name", ["a", "laptop", "my-phone-2", "0" + "a" * 31])
def test_a_name_is_lowercase_letters_digits_and_dashes(name: str) -> None:
    assert secrets.NAME.fullmatch(name)


@pytest.mark.parametrize("name", ["", "-a", "Laptop", "a_b", "a.b", "a" * 33, "a\n"])
def test_what_is_not_a_name_is_not(name: str) -> None:
    assert not secrets.NAME.fullmatch(name)


class Clock:
    def __init__(self) -> None:
        self.now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path, clock: Clock) -> secrets.Secrets:
    return secrets.Secrets(tmp_path / "hmz" / "secrets.json", clock)


def test_the_store_is_secrets_json_in_the_data_directory() -> None:
    assert secrets.Secrets().at.name == "secrets.json"
    assert secrets.Secrets().at.parent.name == "hmz"


def test_an_empty_store_lists_nothing(store: secrets.Secrets) -> None:
    assert store.list() == []
    assert store.all() == {}
    assert store.find(SECRET.identity()) is None


def test_generate_writes_the_secret_the_users_alone(store: secrets.Secrets) -> None:
    made = store.generate("laptop")
    assert stat.S_IMODE(store.at.stat().st_mode) == 0o600
    assert json.loads(store.at.read_text()) == {
        "laptop": {"secret": made.text, "created": "2023-11-14T22:13:20Z", "used": None}
    }
    assert store.list() == [
        {"name": "laptop", "created": "2023-11-14T22:13:20Z", "used": None}
    ]
    assert store.all() == {"laptop": made}


def test_list_is_in_name_order(store: secrets.Secrets) -> None:
    store.generate("phone")
    store.generate("laptop")
    assert [one["name"] for one in store.list()] == ["laptop", "phone"]


def test_a_taken_name_is_refused_409(store: secrets.Secrets) -> None:
    store.generate("laptop")
    with pytest.raises(secrets.TakenError) as raised:
        store.generate("laptop")
    assert raised.value.code == 409
    assert str(raised.value) == "There is already a secret laptop; rotate it instead."


@pytest.mark.parametrize("call", ["generate", "rotate", "revoke"])
def test_a_bad_name_is_refused_400(store: secrets.Secrets, call: str) -> None:
    with pytest.raises(secrets.BadNameError) as raised:
        getattr(store, call)("Not A Name")
    assert raised.value.code == 400
    assert str(raised.value) == "Not A Name is not a secret name."
    assert isinstance(raised.value, secrets.SecretError)


def test_local_is_no_secret_s_name(store: secrets.Secrets) -> None:
    with pytest.raises(secrets.BadNameError) as raised:
        store.generate(secrets.LOCAL)
    assert str(raised.value) == "local is not a secret name."


@pytest.mark.parametrize("call", ["rotate", "revoke"])
def test_an_unknown_name_is_refused_404(store: secrets.Secrets, call: str) -> None:
    with pytest.raises(secrets.UnknownError) as raised:
        getattr(store, call)("laptop")
    assert raised.value.code == 404
    assert str(raised.value) == "There is no secret laptop."


def test_rotate_replaces_the_secret(store: secrets.Secrets, clock: Clock) -> None:
    was = store.generate("laptop")
    clock.now += 3600
    now = store.rotate("laptop")
    assert now != was
    assert store.all() == {"laptop": now}
    assert store.list()[0]["created"] == "2023-11-14T23:13:20Z"
    assert store.find(was.identity()) is None


def test_revoke_removes_it(store: secrets.Secrets) -> None:
    store.generate("laptop")
    kept = store.generate("phone")
    store.revoke("laptop")
    assert store.all() == {"phone": kept}


def test_find_is_by_identity_alone_and_writes_nothing(store: secrets.Secrets) -> None:
    made = store.generate("laptop")
    store.generate("phone")
    assert store.find(made.identity()) == ("laptop", made)
    assert store.list()[0]["used"] is None
    assert store.find("00" * 16) is None
    assert store.find("\u00e9" * 32) is None


def test_used_is_written_once_a_minute(store: secrets.Secrets, clock: Clock) -> None:
    made = store.generate("laptop")
    store.used(made.identity())
    assert store.list()[0]["used"] == "2023-11-14T22:13:20Z"
    clock.now += secrets.USED_EVERY - 1
    store.used(made.identity())
    assert store.list()[0]["used"] == "2023-11-14T22:13:20Z"
    clock.now += 1
    store.used(made.identity())
    assert store.list()[0]["used"] == "2023-11-14T22:14:20Z"
    store.used("00" * 16)
    assert [one["name"] for one in store.list()] == ["laptop"]


def test_used_is_written_on_the_secret_of_its_identity_alone(
    store: secrets.Secrets,
) -> None:
    was = store.generate("laptop")
    store.rotate("laptop")
    store.used(was.identity())
    assert store.list()[0]["used"] is None


def test_an_entry_not_as_the_schema_states_admits_nothing(
    store: secrets.Secrets,
) -> None:
    made = store.generate("laptop")
    written: dict[str, Any] = json.loads(store.at.read_text())["laptop"]
    # One secret, each time written as the schema does not allow, or under such a name.
    for name, entry in [
        ("laptop", {**written, "secret": made.text.upper()}),
        ("laptop", {**written, "secret": made.text.replace("-", "")}),
        ("laptop", {**written, "created": "2023-02-30T00:00:00Z"}),
        ("laptop", {**written, "created": written["created"] + "\n"}),
        ("laptop", {**written, "used": "yesterday"}),
        ("laptop", {**written, "extra": 1}),
        ("laptop", {k: v for k, v in written.items() if k != "used"}),
        ("local", written),
        ("Laptop", written),
        ("laptop\n", written),
    ]:
        store.at.write_text(json.dumps({name: entry}))
        assert store.find(made.identity()) is None, (name, entry)
        assert store.list() == [], (name, entry)


@pytest.mark.parametrize("other", ["tablet", "local"])
def test_a_secret_two_entries_hold_admits_nothing(
    store: secrets.Secrets, other: str
) -> None:
    made = store.generate("laptop")
    kept = store.generate("phone")
    held = json.loads(store.at.read_text())
    # The second holder counts however it is written: an entry admitting nothing still holds it.
    held[other] = {"secret": made.text.upper(), "created": "x", "used": None}
    store.at.write_text(json.dumps(held))
    assert store.find(made.identity()) is None
    assert store.find(kept.identity()) == ("phone", kept)
    assert [one["name"] for one in store.list()] == ["phone"]
    assert [one.identity() for one in store.all().values()] == [kept.identity()]


@pytest.mark.parametrize(
    "text",
    [
        '{"laptop": {}, "laptop": {}}',
        '{"laptop": NaN}',
        '{"laptop": 1e999}',
        "[" * 100_000 + "]" * 100_000,
    ],
    ids=["a-member-twice", "nan", "too-great", "too-deep"],
)
def test_a_file_json_does_not_read_alike_admits_nothing_and_is_never_written_over(
    store: secrets.Secrets, text: str
) -> None:
    store.at.parent.mkdir(parents=True)
    store.at.write_text(text)
    assert store.list() == []
    store.used("00" * 16)
    with pytest.raises(ValueError, match=r"twice|not JSON|not a number|too deep"):
        store.generate("laptop")
    assert store.at.read_text() == text


def test_watchers_are_told_the_identity_each_rotation_and_revocation_left_behind(
    store: secrets.Secrets,
) -> None:
    told: list[str] = []
    unwatch = store.watch(told.append)
    made = store.generate("laptop")
    rotated = store.rotate("laptop")
    store.revoke("laptop")
    unwatch()
    store.generate("phone")
    store.revoke("phone")
    assert told == [made.identity(), rotated.identity()]


def test_a_refused_change_tells_nobody(store: secrets.Secrets) -> None:
    told: list[str] = []
    store.watch(told.append)
    with pytest.raises(secrets.UnknownError):
        store.revoke("laptop")
    assert told == []


def test_a_file_deleted_admits_nothing(store: secrets.Secrets) -> None:
    made = store.generate("laptop")
    store.at.unlink()
    assert store.find(made.identity()) is None


def test_entries_that_are_not_secrets_are_not_read_but_kept(
    store: secrets.Secrets,
) -> None:
    store.at.parent.mkdir(parents=True)
    odd = {"secret": "nope", "created": "x", "used": None}
    store.at.write_text(json.dumps({"odd": odd}))
    assert store.list() == []
    store.generate("laptop")
    assert json.loads(store.at.read_text())["odd"] == odd


def test_a_file_that_is_not_an_object_is_read_as_empty_and_never_written_over(
    store: secrets.Secrets,
) -> None:
    store.at.parent.mkdir(parents=True)
    store.at.write_text("[]")
    assert store.list() == []
    with pytest.raises(ValueError, match="not a JSON object"):
        store.generate("laptop")
    store.at.write_text("{")
    with pytest.raises(ValueError, match="Expecting"):
        store.generate("laptop")
    assert store.at.read_text() == "{"
