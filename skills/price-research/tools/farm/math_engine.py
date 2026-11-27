"""Unit, promotion and delivery math for the farm. Pure Python, no LLM.

Every offer variant is brought to one common denominator: the total cost of ownership (goods after
promotion and coupon, plus the cheapest delivery the user is entitled to) divided by the quantity
bought, in the category's comparison unit (zł/kg, zł/100 ml, zł/pranie).

Promotion mechanics (the Analyst extracts them from banner text, this module computes them):
  N+M          pay for N packs, get N+M (2+1, 1+1); "3 za 2" is read as 2+1
  second:-P%   the second pack P % cheaper
  second:X     the second pack for X
  each:N@X     each pack costs X when N are bought
  price:X      one pack at a promotional price
Coupons are a percentage off the goods total (`coupon_pct`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")

# quantity unit -> (base unit, factor to the base unit)
UNITS = {
    "mg": ("kg", Decimal("0.000001")), "g": ("kg", Decimal("0.001")), "dag": ("kg", Decimal("0.01")),
    "kg": ("kg", Decimal("1")),
    "ml": ("l", Decimal("0.001")), "cl": ("l", Decimal("0.01")), "dl": ("l", Decimal("0.1")),
    "l": ("l", Decimal("1")),
    "szt": ("pcs", Decimal("1")), "pcs": ("pcs", Decimal("1")), "kaps": ("pcs", Decimal("1")),
    "tab": ("pcs", Decimal("1")),
    "pran": ("wash", Decimal("1")), "prań": ("wash", Decimal("1")), "wash": ("wash", Decimal("1")),
}

# category -> comparison unit: base unit, how many base units one comparison unit holds, label
CATEGORIES = {
    "protein": {"base": "kg", "per": Decimal("1"), "label": "zł/kg", "name": "odżywka białkowa"},
    "deodorant": {"base": "l", "per": Decimal("0.1"), "label": "zł/100 ml", "name": "antyperspirant / dezodorant",
                  "weight_as_volume": True},
    "detergent": {"base": "wash", "per": Decimal("1"), "label": "zł/pranie", "name": "środek do prania"},
    "item": {"base": "pcs", "per": Decimal("1"), "label": "zł/szt.", "name": "produkt na sztuki"},
    "count": {"base": "pcs", "per": Decimal("1"), "label": "zł/szt.", "name": "produkt w sztukach (rolki, kapsułki)"},
    "weight": {"base": "kg", "per": Decimal("1"), "label": "zł/kg", "name": "produkt na wagę"},
    "volume": {"base": "l", "per": Decimal("0.1"), "label": "zł/100 ml", "name": "produkt na objętość"},
}


# Metrics an offer can be compared in. A product often has several at once: a multipack of cat food pouches has
# pieces and weight, washing capsules have pieces and washes. metric -> (base unit, base units per comparison unit, label)
METRICS = {
    "kg": ("kg", Decimal("1"), "zł/kg"),
    "l": ("l", Decimal("0.1"), "zł/100 ml"),
    "pran": ("wash", Decimal("1"), "zł/pranie"),
    "szt": ("pcs", Decimal("1"), "zł/szt."),
}
BASE_METRIC = {"kg": "kg", "l": "l", "wash": "pran", "pcs": "szt"}
CATEGORY_METRIC = {"protein": "kg", "deodorant": "l", "detergent": "pran", "item": "szt", "count": "szt",
                   "weight": "kg", "volume": "l"}
METRIC_CATEGORY = {"kg": "weight", "l": "volume", "pran": "detergent", "szt": "count"}


class MathError(ValueError):
    pass


def dec(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value).replace(",", ".").strip())
    except (InvalidOperation, ValueError) as error:
        raise MathError(f"not a number: {value!r}") from error


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def plain(value: Decimal) -> str:
    """50 for Decimal('50.0'), 12.5 for Decimal('12.50'): never scientific notation."""
    return f"{value.normalize():f}"


def zl(value) -> str:
    return f"{money(dec(value)):.2f}".replace(".", ",") + " zł"


# Membership programs: id -> name shown to the user
PROGRAMS = {"allegro-smart": "Allegro Smart!", "amazon-prime": "Amazon Prime"}
UNIT_NAMES = {"pran": "prań", "prań": "prań", "wash": "prań", "pcs": "szt.", "szt": "szt.", "kaps": "kaps.",
              "tab": "tabl."}


def number(value) -> str:
    return plain(dec(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)).replace(".", ",")


def pack_text(quantity, unit: str, pack_count=1) -> str:
    """One pack as the shop sells it: '900 g', '6 × 150 ml', '26 prań'."""
    one = f"{number(quantity)} {UNIT_NAMES.get(str(unit).strip().lower(), unit)}"
    count = int(dec(pack_count))
    return f"{count} × {one}" if count > 1 else one


def amount_text(base: str, amount: Decimal) -> str:
    """An amount in a base unit, readably: '2,7 kg', '900 g', '900 ml', '80 prań'."""
    if base == "kg":
        return f"{number(amount * 1000)} g" if amount < 1 else f"{number(amount)} kg"
    if base == "l":
        return f"{number(amount * 1000)} ml" if amount < 1 else f"{number(amount)} l"
    return f"{number(amount)} {UNIT_NAMES.get(base, base)}"


def base_quantity(quantity, unit: str, pack_count=1) -> tuple[str, Decimal]:
    """(base unit, amount in base units) of one purchasable pack."""
    key = str(unit).strip().lower().rstrip(".")
    if key not in UNITS:
        raise MathError(f"unknown unit {unit!r}; use one of {', '.join(sorted(UNITS))}")
    base, factor = UNITS[key]
    return base, dec(quantity) * factor * dec(pack_count)


def amounts(quantity, unit: str, pack_count=1, *, weight_as_volume: bool = False) -> dict[str, Decimal]:
    """Every metric one purchasable pack can be measured in: '80 x 85 g' -> {kg: 6.8, szt: 80};
    '52 szt.' -> {szt: 52}; '900 g' -> {kg: 0.9, szt: 1}."""
    base, total = base_quantity(quantity, unit, pack_count)
    found = {BASE_METRIC[base]: total}
    if base != "pcs":
        found["szt"] = dec(pack_count)
    if weight_as_volume and "kg" in found and "l" not in found:
        found["l"] = found["kg"]  # sticks sold by weight: 1 g taken as 1 ml
    return found


@dataclass
class Promo:
    kind: str = "none"          # none | bundle | second_pct | second_price | each | price
    paid: int = 1
    free: int = 0
    value: Decimal = Decimal(0)
    packs: int = 1
    code: str = ""

    def text(self) -> str:
        if self.kind == "bundle":
            return f"{self.paid}+{self.free} gratis"
        if self.kind == "second_pct":
            return f"drugi produkt -{plain(self.value)}%"
        if self.kind == "second_price":
            return f"drugi produkt za {zl(self.value)}"
        if self.kind == "each":
            return f"{self.packs} szt. po {zl(self.value)}"
        if self.kind == "price":
            return f"cena promocyjna {zl(self.value)}"
        return ""


def parse_mechanic(raw: str) -> Promo:
    """Read a stored mechanic string (2+1, second:-50%, each:3@9.89 ...)."""
    text = str(raw or "").strip().lower().replace(" ", "").replace(",", ".")
    if not text or text == "none":
        return Promo()
    if m := re.fullmatch(r"(\d+)\+(\d+)", text):
        return Promo("bundle", paid=int(m[1]), free=int(m[2]), packs=int(m[1]) + int(m[2]))
    if m := re.fullmatch(r"(\d+)za(\d+)", text):
        take, pay = int(m[1]), int(m[2])
        if take <= pay:
            raise MathError(f"'{raw}' is not a deal")
        return Promo("bundle", paid=pay, free=take - pay, packs=take)
    if m := re.fullmatch(r"second:-(\d+(?:\.\d+)?)%", text):
        return Promo("second_pct", value=dec(m[1]), packs=2)
    if m := re.fullmatch(r"second:(\d+(?:\.\d+)?)", text):
        return Promo("second_price", value=dec(m[1]), packs=2)
    if m := re.fullmatch(r"each:(\d+)@(\d+(?:\.\d+)?)", text):
        return Promo("each", value=dec(m[2]), packs=int(m[1]))
    if m := re.fullmatch(r"price:(\d+(?:\.\d+)?)", text):
        return Promo("price", value=dec(m[1]), packs=1)
    raise MathError(f"unreadable promo {raw!r}; use N+M, N za M, second:-P%, second:X, each:N@X or price:X")


def goods_total(price, promo: Promo) -> tuple[int, Decimal]:
    """(packs bought, goods total) for one pack price and a promotion."""
    item = dec(price)
    if promo.kind == "bundle":
        return promo.packs, item * promo.paid
    if promo.kind == "second_pct":
        return 2, item + money(item * (100 - promo.value) / 100)
    if promo.kind == "second_price":
        return 2, item + promo.value
    if promo.kind == "each":
        return promo.packs, promo.value * promo.packs
    if promo.kind == "price":
        return 1, promo.value
    return 1, item


@dataclass
class Delivery:
    price: Decimal | None = None          # None: unknown
    free_from: Decimal | None = None
    programs: dict = field(default_factory=dict)   # program -> delivery price for members
    in_store: bool = False                # a flyer offer: bought in the chain's shop, no delivery

    @classmethod
    def from_dict(cls, raw: dict | None) -> "Delivery":
        raw = raw or {}
        return cls(
            price=dec(raw["price"]) if raw.get("price") not in (None, "") else None,
            free_from=dec(raw["free_from"]) if raw.get("free_from") not in (None, "") else None,
            programs={k: dec(v) for k, v in (raw.get("programs") or {}).items()},
            in_store=bool(raw.get("in_store")),
        )

    def cost(self, goods: Decimal, memberships: set[str]) -> tuple[Decimal | None, str]:
        """Cheapest delivery the user gets for this basket, and why."""
        if self.in_store:
            return Decimal(0), "w sklepie stacjonarnym, bez dostawy"
        options = []
        if self.price is not None:
            options.append((self.price, f"dostawa {zl(self.price)}"))
        if self.free_from is not None and goods >= self.free_from:
            options.append((Decimal(0), f"dostawa gratis od {zl(self.free_from)}"))
        for program, price in self.programs.items():
            if program in memberships:
                name = PROGRAMS.get(program, program)
                options.append((price, f"dostawa gratis, bo masz {name}" if price == 0
                                else f"dostawa {zl(price)} z {name}"))
        if not options:
            return None, "koszt dostawy nieznany"
        return min(options, key=lambda pair: pair[0])


@dataclass
class Quote:
    packs: int
    goods: Decimal
    coupon: Decimal
    delivery: Decimal
    delivery_note: str
    total: Decimal
    quantity: Decimal           # in the category base unit, all packs
    unit_price: Decimal
    unit_label: str
    promo_text: str
    metric: str = ""
    amounts: dict = field(default_factory=dict)       # metric -> amount bought, all packs
    unit_prices: dict = field(default_factory=dict)   # metric -> price per comparison unit

    def as_dict(self) -> dict:
        return {
            "metric": self.metric,
            "unit_prices": {m: {"price": str(money(p)), "label": METRICS[m][2]} for m, p in self.unit_prices.items()},
            "packs": self.packs, "goods": str(money(self.goods)), "coupon": str(money(self.coupon)),
            "delivery": str(money(self.delivery)), "delivery_note": self.delivery_note,
            "total": str(money(self.total)), "quantity": plain(self.quantity),
            "unit_price": str(money(self.unit_price)), "unit_label": self.unit_label,
            "promo": self.promo_text,
        }


def quote(category: str, price, quantity, unit: str, *, pack_count=1, promo: Promo | None = None,
          coupon_pct=None, delivery: Delivery | None = None, memberships: set[str] | None = None,
          unknown_delivery_ok: bool = False, metrics: list[str] | None = None) -> Quote:
    """Total cost and unit price of buying one variant with the given promotion.

    `metrics` lists the metrics this product is compared in, best first (the analyst's product profile). The unit
    price is given in the first one the variant can be measured in, and in every other one it can as well.
    Without `metrics` only the category's own metric counts, as before."""
    if category not in CATEGORIES:
        raise MathError(f"unknown category {category!r}")
    spec = CATEGORIES[category]
    own = CATEGORY_METRIC[category]
    wanted = [m for m in (metrics or []) if m in METRICS] or [own]
    one_pack = amounts(quantity, unit, pack_count, weight_as_volume=bool(spec.get("weight_as_volume")))
    usable = [m for m in wanted if m in one_pack]
    if not usable:
        names = ", ".join(METRICS[m][2] for m in wanted)
        raise MathError(f"{unit} cannot be compared in {names}")
    if any(one_pack[m] <= 0 for m in usable):
        raise MathError("quantity must be positive")
    promo = promo or Promo()
    packs, goods = goods_total(price, promo)
    coupon = money(goods * dec(coupon_pct) / 100) if coupon_pct not in (None, "", 0) else Decimal(0)
    after_coupon = goods - coupon
    ship, note = (delivery or Delivery()).cost(after_coupon, memberships or set())
    if ship is None:
        if not unknown_delivery_ok:
            raise MathError("delivery cost unknown")
        ship, note = Decimal(0), "dostawa nie wliczona (jeszcze nieznana)"
    total = after_coupon + ship
    bought = {m: one_pack[m] * packs for m in usable}
    prices = {m: total / (bought[m] / METRICS[m][1]) for m in usable}
    main = usable[0]
    return Quote(packs, goods, coupon, ship, note, total, bought[main], prices[main], METRICS[main][2],
                 promo.text(), main, bought, prices)


def best_quote(category: str, price, quantity, unit: str, *, pack_count=1, promo: Promo | None = None,
               coupon_pct=None, delivery: Delivery | None = None,
               memberships: set[str] | None = None, unknown_delivery_ok: bool = False,
               metrics: list[str] | None = None) -> Quote:
    """The cheaper per unit of buying one pack or taking the promotion."""
    kwargs = dict(pack_count=pack_count, coupon_pct=coupon_pct, delivery=delivery, memberships=memberships,
                  unknown_delivery_ok=unknown_delivery_ok, metrics=metrics)
    single = quote(category, price, quantity, unit, **kwargs)
    if not promo or promo.kind == "none":
        return single
    deal = quote(category, price, quantity, unit, promo=promo, **kwargs)
    return deal if deal.unit_price < single.unit_price else single
