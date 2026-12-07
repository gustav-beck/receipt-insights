"""Turn a raw Lidl Plus receipt (the API's JSON) into a Receipt with line items.

Lidl changed the receipt format in early 2023: older receipts ("NATIVE") list
their items as JSON, newer ones ("HTML") only as the printed receipt in HTML.
Both are parsed into the same structure. Money is kept as Decimal so cents
add up exactly.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from bs4 import BeautifulSoup

CENT = Decimal("0.01")


class ParseError(Exception):
    """The receipt does not look the way the parser expects."""


@dataclass
class Discount:
    description: str  # e.g. "Lidl Plus Rabatt", "Preisvorteil"
    amount: Decimal  # positive: how much cheaper


@dataclass
class Item:
    line_no: int
    kind: str  # "article" or "deposit_return"
    name: str
    article_code: str | None
    code_type: str | None  # "ean", "plu" or "lidl"
    quantity: Decimal | None  # pieces, or kg for weighed items
    is_weight: bool
    unit_price: Decimal | None
    original_price: Decimal
    deposit: Decimal
    tax_group: str | None
    discounts: list[Discount] = field(default_factory=list)

    @property
    def discount(self) -> Decimal:
        return sum((d.amount for d in self.discounts), Decimal(0))

    @property
    def net_price(self) -> Decimal:
        return self.original_price - self.discount


@dataclass
class Store:
    id: str
    name: str
    address: str | None
    postal_code: str | None
    locality: str | None


@dataclass
class Receipt:
    id: str
    store: Store
    purchased_at: datetime  # local time in Germany, as printed on the receipt
    total: Decimal
    ticket_type: str
    items: list[Item]

    def items_total(self) -> Decimal:
        """What the items add up to; should equal the receipt total."""
        return sum((i.net_price + i.deposit for i in self.items), Decimal(0))


def parse_decimal(text: str) -> Decimal:
    """Lidl writes numbers German-style: '1,99' -> Decimal('1.99')."""
    return Decimal(text.replace(",", "."))


def parse_receipt(raw: dict) -> Receipt:
    parsers = {"NATIVE": items_from_native, "HTML": items_from_html}
    ticket_type = raw["ticketType"]
    if ticket_type not in parsers:
        raise ParseError(f"unknown ticket type {ticket_type!r}")

    store = raw["store"]
    return Receipt(
        id=raw["id"],
        store=Store(
            id=store["id"],
            name=store["name"],
            address=store.get("address"),
            postal_code=store.get("postalCode"),
            locality=store.get("locality"),
        ),
        purchased_at=datetime.fromisoformat(raw["date"]),
        # totalAmount is a JSON number; going through str avoids float noise.
        total=Decimal(str(raw["totalAmount"])),
        ticket_type=ticket_type,
        items=parsers[ticket_type](raw),
    )


def check_total(receipt: Receipt) -> str | None:
    """Return why the receipt does not add up, or None if it does."""
    items_total = receipt.items_total()
    if items_total != receipt.total:
        return f"items add up to {items_total}, receipt total is {receipt.total}"
    return None


def items_from_native(raw: dict) -> list[Item]:
    """Line items of an old NATIVE receipt (2022 to early 2023)."""
    items = []
    for line_no, line in enumerate(raw["itemsLine"], start=1):
        code = line["codeInput"]
        items.append(
            Item(
                line_no=line_no,
                kind="article",
                name=line["name"],
                article_code=code,
                code_type="plu" if len(code) == 5 else "ean",
                quantity=parse_decimal(line["quantity"]),
                is_weight=bool(line["isWeight"]),
                unit_price=parse_decimal(line["currentUnitPrice"]),
                original_price=parse_decimal(line["originalAmount"]),
                deposit=parse_decimal(line["deposit"]["amount"]) if line["deposit"] else Decimal(0),
                tax_group=line["taxGroupName"],
                discounts=[
                    Discount(d["description"], parse_decimal(d["amount"]))
                    for d in line["discounts"] or []
                ],
            )
        )
    return items


def items_from_html(raw: dict) -> list[Item]:
    """Line items of an HTML receipt (from 2023)."""
    soup = BeautifulSoup(raw["htmlPrintedReceipt"], "html.parser")
    # Each printed line is split over several spans that share one id; group them in receipt order.
    lines: dict[str, list] = {}
    for span in soup.find_all("span", id=re.compile(r"^purchase_list_line_")):
        lines.setdefault(span["id"], []).append(span)

    items: list[Item] = []
    for spans in lines.values():
        first = spans[0]
        classes = {c for s in spans for c in s.get("class", [])}
        fragments = [t for t in (s.get_text(strip=True) for s in spans) if t]

        if "article" in classes:
            previous = items[-1] if items else None
            # Weighed items get a second line ("0,930 kg x 1,99 EUR/kg") with the same data-*
            # attributes. Unlike a real line, it does not end with the tax letter.
            if (
                previous
                and previous.article_code == first.get("data-art-id")
                and fragments[-1] != first.get("data-tax-type")
            ):
                previous.is_weight = True
                continue

            unit_price = parse_decimal(first["data-unit-price"])
            quantity = parse_decimal(first.get("data-art-quantity", "1"))  # weighed items: kg
            items.append(
                Item(
                    line_no=len(items) + 1,
                    kind="article",
                    name=first["data-art-description"],
                    article_code=first.get("data-art-id"),
                    code_type="lidl",
                    quantity=quantity,
                    is_weight=False,
                    unit_price=unit_price,
                    original_price=(unit_price * quantity).quantize(CENT, ROUND_HALF_UP),
                    deposit=Decimal(0),
                    tax_group=first.get("data-tax-type"),
                )
            )

        elif "discount" in classes or fragments[0] == "Preisvorteil":
            # Belongs to the article before it, e.g. "Lidl Plus Rabatt  -0,48".
            if not items:
                raise ParseError(f"discount line before any article: {fragments}")
            items[-1].discounts.append(
                Discount(
                    description=" ".join(fragments[:-1]),
                    amount=-parse_decimal(fragments[-1]),
                )
            )

        elif fragments[0] == "Pfandrückgabe":
            # Returned bottles ("Pfandrückgabe -0,75 B"): a line of its own, not tied to an article.
            items.append(
                Item(
                    line_no=len(items) + 1,
                    kind="deposit_return",
                    name="Pfandrückgabe",
                    article_code=None,
                    code_type=None,
                    quantity=None,
                    is_weight=False,
                    unit_price=None,
                    original_price=Decimal(0),
                    deposit=parse_decimal(fragments[1]),
                    tax_group=fragments[-1],
                )
            )

        # Anything else is skipped: the "EUR" header line and the "-3 x 0,25" detail line
        # below a deposit return.
    return items
