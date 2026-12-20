"""Generate the demo receipts in demo/receipts: one year of made-up shopping trips.

The receipts use Lidl's older JSON format (NATIVE), so the demo goes through the
same import, parser and checks as real receipts. Product names come from the
catalog; stores, prices, dates and baskets are invented. A fixed seed makes every
run write the same files, so edit the product list below and run it again.

Run from the repository root:  python demo/make_receipts.py
"""

import csv
import hashlib
import json
import math
import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "demo" / "receipts"
CATALOG = ROOT / "catalog" / "products.csv"

FIRST_DAY = date(2025, 12, 1)
LAST_DAY = date(2026, 11, 30)
VACATION = (date(2026, 8, 3), date(2026, 8, 16))  # two weeks without receipts
SEED = 2026

CENT = Decimal("0.01")
TAX_RATES = {"A": Decimal(19), "B": Decimal(7)}  # Lidl's tax groups

STORES = [
    {"id": "DEMO-01", "name": "Musterstadt-Zentrum", "address": "Hauptstraße 1",
     "postalCode": "12345", "locality": "Musterstadt"},
    {"id": "DEMO-02", "name": "Musterstadt-Süd", "address": "Gartenweg 12",
     "postalCode": "12347", "locality": "Musterstadt"},
]


@dataclass
class Product:
    name: str  # as printed on the receipt; must be in the catalog
    price: Decimal  # per piece, or per kg for weighed items
    chance: float  # how likely it is in a weekly shop
    tax: str  # tax group, A or B
    kg: tuple[float, float] | None  # weighed item: kg per purchase, from..to
    pieces: tuple[int, int]
    months: tuple[int, ...] | None  # only sold in these months
    changes: list[tuple[date, Decimal]]  # price changes, oldest first
    deposit: Decimal | None  # bottle deposit per piece
    # Fresh produce: (swing, cheapest month). The price follows the seasons, e.g.
    # swing 0.3 = 30 % cheaper than average in that month and 30 % dearer half a
    # year later, and moves a little from week to week.
    season: tuple[float, int] | None
    # Monday of a week on offer: the offer price. Printed as the regular price with
    # a "Preisvorteil" discount, like Lidl does.
    offers: dict[date, Decimal]

    def price_on(self, day: date) -> Decimal:
        price = self.price
        for since, new_price in self.changes:
            if day >= since:
                price = new_price
        if self.season:
            swing, cheapest = self.season
            month = (day.timetuple().tm_yday - 1) / 365 * 12 + 1  # 1.0 .. 12.97
            factor = 1 - swing * math.cos(2 * math.pi * (month - cheapest) / 12)
            # Same price all week: the noise depends only on product and week.
            week = random.Random(f"{self.name} {day.isocalendar()[:2]}").uniform(-0.07, 0.07)
            price = lidl_price(price * Decimal(str(round(factor * (1 + week), 4))))
        return price


def product(name, price, chance, tax="B", kg=None, pieces=(1, 1), months=None,
            changes=None, deposit=None, season=None) -> Product:
    return Product(
        name=name,
        price=Decimal(price),
        chance=chance,
        tax=tax,
        kg=kg,
        pieces=pieces,
        months=months,
        changes=sorted((date.fromisoformat(d), Decimal(p)) for d, p in (changes or {}).items()),
        deposit=Decimal(deposit) if deposit else None,
        season=season,
        offers={},
    )


# The stories to look for in the app: butter climbs and falls back, olive oil
# crashes, coffee and chocolate get more expensive, eggs peak at Easter, fresh
# produce follows the seasons, and some things are only sold part of the year.
# On top of that, add_offers puts packaged products on offer for a week now and
# then, and add_drift gives products without a story a price change or two.
PRODUCTS = [
    # Fruit and vegetables
    product("Bananen", "1.29", 0.70, kg=(0.7, 1.4), season=(0.08, 3)),
    product("Apfel rot kg", "2.49", 0.35, kg=(0.8, 1.6), season=(0.2, 10)),
    product("Tomaten Strauch", "3.29", 0.50, kg=(0.4, 0.9), season=(0.35, 8)),
    product("Paprika rot kg", "4.49", 0.35, kg=(0.3, 0.6), season=(0.35, 8)),
    product("Salatgurke", "0.79", 0.45, season=(0.4, 7)),
    product("Zucchini", "2.79", 0.30, kg=(0.3, 0.7), season=(0.35, 7)),
    product("Möhren 1kg", "0.99", 0.30),
    product("Speisekartoffeln", "2.49", 0.20),
    product("Zwiebeln gelb", "1.29", 0.20),
    product("Knoblauch", "0.79", 0.15),
    product("Avocado 2er", "1.99", 0.15),
    product("Zitronen Bio", "1.29", 0.15),
    product("Bio Baby Spinat", "1.49", 0.15),
    product("Rucola 125g", "0.99", 0.10),
    product("Erdbeeren 500g", "3.99", 0.70, months=(5, 6, 7),
            changes={"2026-05-15": "3.49", "2026-05-29": "2.99", "2026-06-12": "2.49",
                     "2026-06-26": "1.99", "2026-07-17": "2.49"}),
    product("Spargel weiß 500g", "6.99", 0.50, months=(4, 5, 6),
            changes={"2026-04-20": "5.99", "2026-05-08": "4.99", "2026-05-25": "3.99",
                     "2026-06-10": "3.49"}),
    product("Kürbis Hok. Bio", "1.99", 0.40, months=(9, 10, 11)),
    product("Clementinen", "2.49", 0.45, months=(11, 12, 1, 2), season=(0.15, 1)),
    # Dairy, eggs and cheese
    product("H-Milch 1,5%", "0.99", 0.55, pieces=(1, 3),
            changes={"2026-02-01": "1.05", "2026-07-01": "1.09"}),
    product("Fr.Vollmilch 3,5%", "1.29", 0.20),
    product("Dt. Markenbutter", "1.79", 0.50,
            changes={"2026-01-15": "1.99", "2026-02-15": "2.29", "2026-03-15": "2.59",
                     "2026-04-15": "2.79", "2026-06-01": "2.49", "2026-07-15": "2.19",
                     "2026-09-01": "1.89", "2026-10-15": "1.69"}),
    product("Freilandeier 10er", "2.79", 0.40,
            changes={"2026-03-09": "2.99", "2026-03-23": "3.29", "2026-04-13": "3.09",
                     "2026-05-04": "2.89"}),
    product("Naturjoghurt 3,5%", "0.79", 0.25),
    product("Speisequark 20%", "0.99", 0.15),
    product("Schlagsahne 30%", "1.19", 0.12),
    product("Gouda jung Scheib.", "1.79", 0.30),
    product("Mozzarella 125g", "0.79", 0.25, pieces=(1, 2)),
    product("Gr.Feta/Hirtenk", "1.69", 0.15),
    product("Parmigiano Regg.", "3.49", 0.10),
    product("Raclette-Käse 400g", "3.99", 0.35, months=(12, 1)),
    # Bread
    product("Bauernkruste", "1.99", 0.20),
    product("Laugenbrezel", "0.39", 0.30, pieces=(1, 4)),
    product("Butter-Croissa.", "0.59", 0.20, pieces=(1, 3)),
    product("Weizentoast", "1.19", 0.15),
    # Pasta, rice, tins
    product("Spaghetti", "0.99", 0.30, changes={"2026-04-01": "1.09", "2026-09-01": "1.19"}),
    product("Fusilli", "0.89", 0.20, changes={"2026-04-01": "1.09"}),
    product("Penne Rigate", "0.99", 0.20, changes={"2026-06-01": "0.89"}),
    product("Barilla Fusilli", "1.99", 0.12, changes={"2026-03-01": "2.29", "2026-08-01": "2.49"}),
    product("Basmati Reis", "2.29", 0.10),
    product("Gnocchi", "1.29", 0.10),
    product("Passierte Tomaten", "0.69", 0.20, pieces=(1, 2)),
    product("Gehackte Tomaten", "0.65", 0.15),
    product("Kichererbsen", "0.89", 0.10),
    product("Kokosmilch cremig", "1.49", 0.08),
    # Coffee and tea
    product("Kaffee gemahlen", "4.99", 0.30,
            changes={"2026-01-15": "5.29", "2026-03-01": "5.69", "2026-05-01": "5.99",
                     "2026-07-01": "6.49", "2026-09-15": "6.99"}),
    product("Kaffeebohnen 1kg", "11.99", 0.10,
            changes={"2026-02-01": "12.99", "2026-05-01": "13.99", "2026-09-01": "14.99"}),
    product("Pfefferminztee", "0.99", 0.05),
    # Drinks
    product("Mineralw. still", "0.19", 0.30, tax="A", pieces=(6, 6), deposit="0.25"),
    product("Orangensaft 1l", "1.49", 0.10, tax="A"),
    product("Apfelschorle 1,5l", "0.79", 0.10, tax="A", deposit="0.25"),
    product("Coca-Cola 1,5l", "1.49", 0.08, tax="A", deposit="0.25"),
    product("Haferdrink 1,8%", "0.99", 0.20, tax="A"),
    # Oil, sauces, spreads
    product("Olivenöl 750ml", "9.99", 0.20,
            changes={"2026-02-01": "9.49", "2026-03-15": "8.49", "2026-05-01": "7.49",
                     "2026-06-15": "6.49", "2026-08-15": "5.49", "2026-10-15": "4.99"}),
    product("Pesto Genovese", "1.49", 0.10),
    product("Tomatenketchup", "1.29", 0.05),
    product("Senf mittelscharf", "0.49", 0.04),
    # Meat and tofu
    product("Hähnch.Brustfilet", "5.99", 0.15, changes={"2026-06-01": "6.49"}),
    product("Gem. Hackfl. 500g", "3.49", 0.15),
    product("Salami geschn.", "1.49", 0.15),
    product("Bratwurst grob", "2.99", 0.30, months=(5, 6, 7, 8, 9)),
    product("Bio Tofu", "1.69", 0.10),
    # Sweets and snacks
    product("Vollmilchschokolade", "0.99", 0.30,
            changes={"2026-02-01": "1.49", "2026-07-01": "1.79"}),
    product("Chips Paprika 200g", "1.49", 0.12),
    product("Goldbären 200g", "0.99", 0.08),
    product("Eis Vanille 2l", "2.49", 0.30, months=(6, 7, 8)),
    product("Sitzhase Vollmilch", "1.49", 0.30, months=(3, 4)),
    product("Lebkuchen Schoko", "1.99", 0.30, months=(11, 12)),
    product("Kl. Weihnachtsmann", "0.99", 0.25, months=(11, 12), pieces=(1, 3)),
    # Alcohol
    product("Pils 0,5l", "0.79", 0.08, tax="A", pieces=(2, 6), deposit="0.08"),
    product("Christkindl Glühwein", "2.49", 0.25, tax="A", months=(11, 12)),
    product("Prosecco Frizzante", "3.99", 0.05, tax="A"),
    # Household and non-food
    product("Toilettenpapier 3lag", "3.49", 0.08, tax="A"),
    product("Küchenrolle 4er", "2.29", 0.05, tax="A"),
    product("Spülmittel Zitrone", "0.89", 0.05, tax="A"),
    product("Duschgel Sport", "0.99", 0.05, tax="A"),
    product("Grillkohle 3kg", "3.49", 0.12, tax="A", months=(5, 6, 7, 8)),
    product("Teelichter 50er", "2.99", 0.10, tax="A", months=(10, 11, 12)),
    product("Batterien AA 8er", "2.99", 0.02, tax="A"),
]


def fmt(value: Decimal, places: int = 2) -> str:
    """German-style number, as Lidl writes it: Decimal('1.99') -> '1,99'."""
    return f"{value:.{places}f}".replace(".", ",")


def lidl_price(value: Decimal) -> Decimal:
    """Round to a price ending in 9: 1.8432 -> 1.79."""
    return max(Decimal("0.19"), (value * 10).quantize(Decimal(1), ROUND_HALF_UP) / 10 - CENT)


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def add_drift(rng: random.Random) -> None:
    """Give most products without a story one or two price changes during the year."""
    for p in PRODUCTS:
        if p.changes or p.months or p.season or rng.random() > 0.7:
            continue
        price = p.price
        days = sorted(rng.sample(range(30, 330), rng.randint(1, 2)))
        for offset in days:
            price = lidl_price(price * Decimal(str(round(rng.uniform(0.88, 1.2), 3))))
            p.changes.append((FIRST_DAY + timedelta(days=offset), price))


def add_offers(rng: random.Random) -> None:
    """Put packaged products on offer for a week, up to three times a year."""
    weeks = [monday(FIRST_DAY) + timedelta(weeks=n) for n in range(1, 52)]
    for p in PRODUCTS:
        if p.season or p.months or p.kg:
            continue
        for week in rng.sample(weeks, rng.choice([0, 1, 2, 2, 3])):
            off = Decimal(str(rng.choice([0.7, 0.75, 0.8])))
            p.offers[week] = lidl_price(p.price_on(week) * off)


def article_code(p: Product) -> str:
    """A made-up but stable code: 5-digit PLU for weighed items, else a 13-digit EAN."""
    digits = int(hashlib.sha256(p.name.encode()).hexdigest(), 16)
    if p.kg:
        return f"{digits % 90000 + 10000}"
    return f"20{digits % 10**11:011d}"  # 20...: the EAN range for in-store codes


def item_line(rng: random.Random, p: Product, day: date) -> tuple[dict, Decimal]:
    """One line of the receipt and what it adds to the total."""
    unit_price = p.price_on(day)
    if p.kg:
        quantity = Decimal(str(round(rng.uniform(*p.kg), 3)))
        quantity_text = fmt(quantity, 3)
    else:
        quantity = Decimal(rng.randint(*p.pieces))
        quantity_text = str(quantity)
    original = (unit_price * quantity).quantize(CENT, ROUND_HALF_UP)

    discounts = []
    offer_price = p.offers.get(monday(day))
    if offer_price is not None:
        off = original - (offer_price * quantity).quantize(CENT, ROUND_HALF_UP)
        discounts.append({"description": "Preisvorteil", "amount": fmt(off)})
    elif rng.random() < 0.07:
        off = (original * rng.choice([20, 25, 30]) / 100).quantize(CENT, ROUND_HALF_UP)
        discounts.append({"description": "Lidl Plus Rabatt", "amount": fmt(off)})

    deposit = None
    deposit_amount = Decimal(0)
    if p.deposit:
        deposit_amount = p.deposit * quantity
        deposit = {
            "quantity": quantity_text,
            "taxGroupName": p.tax,
            "amount": fmt(deposit_amount),
            "description": "Pfand",
            "unitPrice": fmt(p.deposit),
        }

    line = {
        "currentUnitPrice": fmt(unit_price),
        "quantity": quantity_text,
        "isWeight": p.kg is not None,
        "originalAmount": fmt(original),
        "name": p.name,
        "taxGroupName": p.tax,
        "codeInput": article_code(p),
        "discounts": discounts,
        "deposit": deposit,
        "giftSerialNumber": None,
    }
    paid = original - sum((Decimal(d["amount"].replace(",", ".")) for d in discounts), Decimal(0))
    return line, paid + deposit_amount


def basket(rng: random.Random, day: date, size: float) -> list[Product]:
    """What is bought on one trip; size scales how full the basket is."""
    if day.month == 12:
        size *= 1.3  # Christmas shopping
    in_season = [p for p in PRODUCTS if not p.months or day.month in p.months]
    # An offer makes a product more than twice as likely to end up in the basket.
    chosen = [p for p in in_season
              if rng.random() < p.chance * size * (2.5 if monday(day) in p.offers else 1)]
    while len(chosen) < 3:
        extra = rng.choice(in_season)
        if extra not in chosen:
            chosen.append(extra)
    rng.shuffle(chosen)  # the order they were scanned in
    return chosen


def trips(rng: random.Random):
    """Yield (time of purchase, store, basket size) for every shopping trip."""
    day = FIRST_DAY
    while day <= LAST_DAY:
        if not VACATION[0] <= day <= VACATION[1]:
            weekday = day.weekday()
            if weekday == 5 and rng.random() < 0.9:  # the big weekly shop on Saturday
                at = time(rng.randint(9, 12), rng.randint(0, 59), rng.randint(0, 59))
                yield datetime.combine(day, at), STORES[0], 1.0
            elif weekday in (1, 3) and rng.random() < 0.5:  # a quick stop after work
                at = time(rng.randint(17, 19), rng.randint(0, 59), rng.randint(0, 59))
                store = STORES[1] if rng.random() < 0.7 else STORES[0]
                yield datetime.combine(day, at), store, 0.45
        day += timedelta(days=1)


def make_receipt(rng: random.Random, number: int, when: datetime, store: dict, size: float) -> dict:
    lines, total = [], Decimal(0)
    gross_by_tax: dict[str, Decimal] = {}
    for p in basket(rng, when.date(), size):
        line, amount = item_line(rng, p, when.date())
        lines.append(line)
        total += amount
        gross_by_tax[p.tax] = gross_by_tax.get(p.tax, Decimal(0)) + amount

    taxes = []
    for group, gross in sorted(gross_by_tax.items()):
        net = (gross * 100 / (100 + TAX_RATES[group])).quantize(CENT, ROUND_HALF_UP)
        taxes.append({
            "taxGroupName": group,
            "percentage": fmt(TAX_RATES[group]),
            "amount": fmt(gross - net),
            "taxableAmount": fmt(gross),
            "netAmount": fmt(net),
        })
    total_discount = sum(
        (Decimal(d["amount"].replace(",", ".")) for line in lines for d in line["discounts"]),
        Decimal(0),
    )
    return {
        "ticketType": "NATIVE",
        "id": f"99{when:%Y%m%d%H%M}{store['id'][-1]}{number:07d}",
        "date": when.isoformat(),
        "totalAmount": float(total),
        "totalAmountString": fmt(total),
        "totalDiscount": fmt(total_discount),
        "store": store,
        "currency": {"code": "EUR", "symbol": "€"},
        "itemsLine": lines,
        "taxes": taxes,
    }


def main() -> None:
    with CATALOG.open(encoding="utf-8-sig", newline="") as f:
        known = {row["receipt_name"] for row in csv.DictReader(f, delimiter=";")}
    missing = [p.name for p in PRODUCTS if p.name not in known]
    if missing:
        raise SystemExit(f"Not in {CATALOG.name}: {', '.join(missing)}")

    rng = random.Random(SEED)
    add_drift(rng)
    add_offers(rng)

    OUT_DIR.mkdir(exist_ok=True)
    for old in OUT_DIR.glob("*.json"):
        old.unlink()

    spent = Decimal(0)
    count = 0
    for count, (when, store, size) in enumerate(trips(rng), start=1):
        receipt = make_receipt(rng, count, when, store, size)
        spent += Decimal(receipt["totalAmountString"].replace(",", "."))
        path = OUT_DIR / f"{when:%Y-%m-%d_%H%M}.json"
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")

    print(f"{count} receipts written to {OUT_DIR.relative_to(ROOT)}, {fmt(spent)} € in total.")


if __name__ == "__main__":
    main()
