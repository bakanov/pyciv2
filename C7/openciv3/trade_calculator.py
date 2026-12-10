"""Price a shipment without mutating the map, the treasury, or the ledger."""

from dataclasses import dataclass

AGREEMENT_TURNS = 20
COMMISSION_UNIT = 4
REGULAR_IMPORT_PREMIUM = 50
TRADE_HARBOR_IMPORT_PREMIUM = 25


def automatic_commission(treasury: int, cities: int, net_income: int) -> int:
    """Quarter-gold per foreign party per turn, based on the operator's cash runway."""
    reserve = 12 + 4 * cities + 3 * max(0, -net_income)
    if treasury < (reserve + 1) // 2:
        return 3
    return 2 if treasury < reserve else 1


def commission_gold(rate: int, turns: int) -> int:
    return (rate * turns + COMMISSION_UNIT - 1) // COMMISSION_UNIT


def gold_rate(quarters: int) -> str:
    return f'{quarters / COMMISSION_UNIT:g}'


@dataclass(frozen=True)
class Freight:
    roads: int = 0
    water: int = 0
    domestic_ports: int = 0
    foreign_ports: int = 0
    cobblestone: int = 0
    discounted_water: int = 0
    rail: int = 0
    off_road: int = 0

    @property
    def weight(self) -> int:
        # Half units keep sea rates exact until the whole shipment is priced.
        return (6 * self.roads + 4 * (self.cobblestone + self.rail) + 2 * self.water - self.discounted_water
                + 4 * self.domestic_ports + 12 * self.foreign_ports + 24 * self.off_road)

    def __add__(self, other: 'Freight') -> 'Freight':
        return Freight(self.roads + other.roads, self.water + other.water,
                       self.domestic_ports + other.domestic_ports, self.foreign_ports + other.foreign_ports,
                       self.cobblestone + other.cobblestone, self.discounted_water + other.discounted_water,
                       self.rail + other.rail, self.off_road + other.off_road)

    @property
    def gold(self) -> int:
        return (self.weight + 11) // 12


@dataclass(frozen=True)
class CargoPrice:
    buyer_cost: int
    buyer_gain: int
    seller_gold: int
    seller_gain: int
    broker_gold: int
    market_fee: int
    freight: int
    handling: int
    corruption: int
    abstract_gold: int
    seller_price: int = 0
    seller_freight: int = 0
    seller_rate: int = 0
    buyer_rate: int = 0
    seller_commission: int = 0
    buyer_commission: int = 0
    minimum_ask: int = 0


@dataclass(frozen=True)
class SellingCosts:
    freight: int = 0
    handling: int = 0
    corruption: int = 0
    listing_fee: int = 0
    commission_rate: int = 0

    def loss(self, gross: int) -> int:
        return (gross * self.corruption + 199) // 200

    def net(self, gross: int, turns: int) -> int:
        return (gross - self.freight - self.handling - self.loss(gross) - self.listing_fee
                - commission_gold(self.commission_rate, turns))

    def floor(self, proceeds: int, turns: int) -> int:
        fixed = proceeds + self.freight + self.handling + self.listing_fee
        numerator = 200 * (fixed + commission_gold(self.commission_rate, turns))
        denominator = 200 - self.corruption
        return (numerator + denominator - 1) // denominator


def quote_cargo(benchmark: int, buyer_value: int, seller: SellingCosts, buyer_freight: int, buyer_rate: int, *,
                seller_floor: int | None, cheapest_peer: int | None = None, markup: int | None = None,
                ask: int | None = None, turns: int = AGREEMENT_TURNS,
                import_premium: int = REGULAR_IMPORT_PREMIUM, local_peer: int | None = None) -> CargoPrice | None:
    """Price a minimum gross ask and a delivered bid against the same physical lot."""
    if (benchmark < 1 or buyer_value < 0 or not 1 <= turns <= AGREEMENT_TURNS
            or min(seller.freight, seller.handling, seller.listing_fee, buyer_freight) < 0
            or not 0 <= seller.corruption <= 100 or not 0 <= seller.commission_rate <= 3 or not 0 <= buyer_rate <= 3
            or (seller_floor is not None and seller_floor < 1)):
        return None
    buyer_commission = commission_gold(buyer_rate, turns)
    if seller_floor is None:
        goods = ((100 + import_premium) * max(benchmark, cheapest_peer or 0) + 99) // 100
        if local_peer is not None:
            goods = max(goods, local_peer + 1 - buyer_freight - buyer_commission)
        cost = goods + buyer_freight + buyer_commission
        return CargoPrice(cost, buyer_value - cost, 0, 0, 0, 0, buyer_freight, 0, 0, goods,
                          buyer_rate=buyer_rate, buyer_commission=buyer_commission)
    floor = seller.floor(seller_floor, turns)
    gross = max(floor, seller.floor(benchmark, turns)) if ask is None else ask
    if gross < floor:
        return None
    net = seller.net(gross, turns)
    margin = 0 if markup is None else max(1, ((max(3, benchmark - seller_floor) * markup) + 299) // 300)
    cost = gross + margin + buyer_freight + buyer_commission
    return CargoPrice(cost, buyer_value - cost, net, net - seller_floor, margin, seller.listing_fee, buyer_freight,
                      seller.handling, seller.loss(gross), 0, gross, seller.freight, seller.commission_rate, buyer_rate,
                      commission_gold(seller.commission_rate, turns), buyer_commission, floor)


def resource_benchmark(reference: int, project_shields: int) -> int:
    return reference if reference > 0 else min(40, max(12, (project_shields + 3) // 4))


def market_handling(population: int) -> int:
    return max(0, 3 - population // 3)


@dataclass(frozen=True)
class UnitImportPrice:
    training: int
    premium: int
    rank: int

    @property
    def total(self) -> int:
        return self.training + self.premium + self.rank


def quote_unit_import(shields: int, gold_per_shield: int, *, elite: bool, trade_harbor: bool) -> UnitImportPrice:
    """Price a trained unit above the normal cash hurry cost of its shields."""
    if shields < 1:
        raise ValueError('Unit training needs a positive shield cost.')
    training = shields * max(1, gold_per_shield)
    premium = TRADE_HARBOR_IMPORT_PREMIUM if trade_harbor else REGULAR_IMPORT_PREMIUM
    veteran_fee = (training + 3) // 4
    rank_fee = max(veteran_fee + 1, (training + 1) // 2) if elite else veteran_fee
    return UnitImportPrice(training, (training * premium + 99) // 100, rank_fee)


CUSTOMER_TERM = 12
FUNDING_TERM = 18


@dataclass(frozen=True)
class CreditPrice:
    principal: int
    funding_repayment: int
    customer_repayment: int

    @property
    def margin(self) -> int:
        return self.customer_repayment - self.funding_repayment


def quote_credit(principal: int, funding_rate: int, customer_rate: int,
                 income: int, reputation: int) -> CreditPrice | None:
    if principal < 8 or not 0 <= funding_rate < customer_rate <= 100 or not 50 <= reputation <= 100:
        return None
    quote = CreditPrice(principal, principal + (principal * funding_rate + 99) // 100,
                        principal + (principal * customer_rate + 99) // 100)
    expected_loss = (principal * ((100 - reputation) // 3) + 99) // 100
    installment = (quote.customer_repayment + CUSTOMER_TERM - 1) // CUSTOMER_TERM
    return quote if quote.margin > expected_loss and installment <= income // 2 else None


def vendor_offer(benchmark: int, costs: SellingCosts, turns: int) -> int:
    """Visiting merchants offer less than a competitive peer sale for immediate liquidity."""
    return max(0, costs.net(max(1, 85 * benchmark // 100), turns))
