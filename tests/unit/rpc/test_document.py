"""The OpenRPC document an install reads is the one packaged beside `hmz.rpc`."""

from hmz.rpc import PROTOCOL, document


def test_the_document_is_of_this_protocol_version() -> None:
    assert document()["info"]["version"] == PROTOCOL
    assert document() is document()
