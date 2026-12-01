import pytest

from agent.shared.identifiers import InvalidIdentifier, RoleName, TicketId


def test_ticket_id_accepts_kode() -> None:
    assert TicketId("WEB-123").number == 123


@pytest.mark.parametrize("raw", ["web123", "WEB-", "-12", "WEB-12a", ""])
def test_ticket_id_rejects_other_formats(raw: str) -> None:
    with pytest.raises(InvalidIdentifier):
        TicketId(raw)


@pytest.mark.parametrize(("raw", "expected"), [("#12", "WEB-12"), ("12", "WEB-12"), ("web-12", "WEB-12")])
def test_ticket_id_normalizes_github_numbers_with_prefix(raw: str, expected: str) -> None:
    assert TicketId.normalize(raw, "web").value == expected


def test_ticket_number_without_prefix_is_refused() -> None:
    with pytest.raises(InvalidIdentifier):
        TicketId.normalize("#12")


def test_role_name_format() -> None:
    assert str(RoleName("product-designer")) == "product-designer"
    with pytest.raises(InvalidIdentifier):
        RoleName("Product Designer")
