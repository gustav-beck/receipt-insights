"""Tests for the receipt parser, with small hand-made receipts in both formats."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from lidl_parser import ParseError, check_total, parse_decimal, parse_receipt

DEMO_DIR = Path(__file__).resolve().parent.parent / "demo" / "receipts"
STORE = {"id": "TEST-1", "name": "Teststadt", "address": "Teststraße 1",
         "postalCode": "12345", "locality": "Teststadt"}


def native_line(name, unit_price, quantity="1", amount=None, weight=False, code="2000000000017",
                discounts=None, deposit=None):
    return {
        "currentUnitPrice": unit_price,
        "quantity": quantity,
        "isWeight": weight,
        "originalAmount": amount or unit_price,
        "name": name,
        "taxGroupName": "B",
        "codeInput": code,
        "discounts": discounts or [],
        "deposit": deposit,
    }


def receipt(ticket_type, total, **fields):
    return {"ticketType": ticket_type, "id": "1", "date": "2026-03-07T10:15:00",
            "totalAmount": total, "store": STORE, **fields}


def html_line(number, *fragments, cls="article", **data):
    """One printed line: a span per fragment, all sharing the line's id and data-* attributes."""
    attrs = " ".join(f'data-{key.replace("_", "-")}="{value}"' for key, value in data.items())
    return "".join(
        f'<span id="purchase_list_line_{number}" class="{cls}" {attrs}>{text}</span>'
        for text in fragments
    )


def test_parse_decimal_reads_german_numbers():
    assert parse_decimal("1,99") == Decimal("1.99")
    assert parse_decimal("-0,25") == Decimal("-0.25")


def test_native_receipt_with_weight_discount_and_deposit():
    raw = receipt("NATIVE", 4.17, itemsLine=[
        native_line("Bananen", "1,29", quantity="1,234", amount="1,59", weight=True, code="12345",
                    discounts=[{"description": "Lidl Plus Rabatt", "amount": "0,32"}]),
        native_line("Mineralw. still", "0,19", quantity="6", amount="1,14",
                    deposit={"quantity": "6", "taxGroupName": "A", "amount": "1,50",
                             "description": "Pfand", "unitPrice": "0,25"}),
        native_line("Butter", "0,26"),
    ])

    parsed = parse_receipt(raw)

    bananas, water, butter = parsed.items
    assert bananas.is_weight and bananas.quantity == Decimal("1.234")
    assert bananas.code_type == "plu"
    assert bananas.net_price == Decimal("1.27")
    assert water.deposit == Decimal("1.50") and water.code_type == "ean"
    assert butter.original_price == Decimal("0.26")
    assert check_total(parsed) is None


def test_html_receipt_with_weighed_line_discount_and_deposit_return():
    html = "".join([
        html_line(1, "H-Milch", "0,99", "B", art_id="100", art_description="H-Milch",
                  unit_price="0,99", tax_type="B"),
        html_line(2, "Bananen", "1,59", "B", art_id="200", art_description="Bananen",
                  unit_price="1,29", art_quantity="1,234", tax_type="B"),
        # The second line of a weighed item repeats its data but doesn't end in the tax letter.
        html_line(3, "1,234 kg x 1,29 EUR/kg", art_id="200", art_description="Bananen",
                  unit_price="1,29", art_quantity="1,234", tax_type="B"),
        html_line(4, "Lidl Plus Rabatt", "-0,20", cls="discount"),
        html_line(5, "Pfandrückgabe", "-0,75", "B", cls="return"),
    ])
    parsed = parse_receipt(receipt("HTML", 1.63, htmlPrintedReceipt=html))

    milk, bananas, deposit_return = parsed.items
    assert milk.original_price == Decimal("0.99") and not milk.is_weight
    assert bananas.is_weight and bananas.original_price == Decimal("1.59")
    assert bananas.discount == Decimal("0.20")
    assert deposit_return.kind == "deposit_return" and deposit_return.deposit == Decimal("-0.75")
    assert check_total(parsed) is None


def test_receipt_that_does_not_add_up_is_reported():
    raw = receipt("NATIVE", 1.00, itemsLine=[native_line("Butter", "0,99")])
    assert check_total(parse_receipt(raw)) == "items add up to 0.99, receipt total is 1.0"


def test_unknown_ticket_type_is_rejected():
    with pytest.raises(ParseError):
        parse_receipt(receipt("PDF", 0))


@pytest.mark.parametrize("path", sorted(DEMO_DIR.glob("*.json")), ids=lambda p: p.stem)
def test_demo_receipts_add_up(path):
    parsed = parse_receipt(json.loads(path.read_text(encoding="utf-8")))
    assert parsed.items
    assert check_total(parsed) is None
