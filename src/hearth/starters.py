"""The sets of categories a household may start from (``docs/categories.md``, "Starting
from a set").

Each set is data, never derived from any household: its categories, by the ledger name each
is booked under, its groups, and the household's map of Plaid's own detailed categories onto
them. Choosing a set writes it into the household's log of acts on its categories as one
batch (``disclosure.categories.CategoryDesk.start``), and from then on the household's own
copy is what counts: a later hearth whose sets differ never shifts a household that chose one.

A Plaid category a set does not map, a transfer, a loan payment, or one Plaid adds later, is
booked as hearth names it (``booking.proposal``), as it was before any set. "Between my
accounts" is no category of any set: money between the household's own accounts is a move,
which nets to nothing (``docs/categories.md``, "Between your accounts"). "Saving and
investing" is money that leaves the household's sight, as a contribution taken from pay;
a move to an account the household holds is a move all the same.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from hearth.categories import Kind


class Start(StrEnum):
    """How a household starts its categories."""

    SIMPLE = "simple"
    DETAILED = "detailed"
    LEDGER = "ledger"
    """From the household's own ledger: nothing is made household-wide at once."""


@dataclass(frozen=True, slots=True)
class Starter:
    """One category of a set."""

    name: str
    """Its ledger name, its identity everywhere (``docs/categories.md``)."""
    kind: Kind
    group: str | None = None
    """The label of the set's group it is in, or None for none."""


@dataclass(frozen=True, slots=True)
class StarterSet:
    key: Start
    label: str
    summary: str
    categories: tuple[Starter, ...]
    groups: tuple[str, ...]
    """The labels of the groups it makes, all of spending, in order."""
    bank: Mapping[str, str]
    """Each of Plaid's detailed categories it maps, with the category of the set its rows go
    to: hearth's own name for it is merged into that one (``hearth.merging``)."""


DETAILED_CATEGORIES = (
    "INCOME_DIVIDENDS",
    "INCOME_INTEREST_EARNED",
    "INCOME_RETIREMENT_PENSION",
    "INCOME_TAX_REFUND",
    "INCOME_UNEMPLOYMENT",
    "INCOME_WAGES",
    "INCOME_OTHER_INCOME",
    "BANK_FEES_ATM_FEES",
    "BANK_FEES_FOREIGN_TRANSACTION_FEES",
    "BANK_FEES_INSUFFICIENT_FUNDS",
    "BANK_FEES_INTEREST_CHARGE",
    "BANK_FEES_OVERDRAFT_FEES",
    "BANK_FEES_OTHER_BANK_FEES",
    "ENTERTAINMENT_CASINOS_AND_GAMBLING",
    "ENTERTAINMENT_MUSIC_AND_AUDIO",
    "ENTERTAINMENT_SPORTING_EVENTS_AMUSEMENT_PARKS_AND_MUSEUMS",
    "ENTERTAINMENT_TV_AND_MOVIES",
    "ENTERTAINMENT_VIDEO_GAMES",
    "ENTERTAINMENT_OTHER_ENTERTAINMENT",
    "FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR",
    "FOOD_AND_DRINK_COFFEE",
    "FOOD_AND_DRINK_FAST_FOOD",
    "FOOD_AND_DRINK_GROCERIES",
    "FOOD_AND_DRINK_RESTAURANT",
    "FOOD_AND_DRINK_VENDING_MACHINES",
    "FOOD_AND_DRINK_OTHER_FOOD_AND_DRINK",
    "GENERAL_MERCHANDISE_BOOKSTORES_AND_NEWSSTANDS",
    "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES",
    "GENERAL_MERCHANDISE_CONVENIENCE_STORES",
    "GENERAL_MERCHANDISE_DEPARTMENT_STORES",
    "GENERAL_MERCHANDISE_DISCOUNT_STORES",
    "GENERAL_MERCHANDISE_ELECTRONICS",
    "GENERAL_MERCHANDISE_GIFTS_AND_NOVELTIES",
    "GENERAL_MERCHANDISE_OFFICE_SUPPLIES",
    "GENERAL_MERCHANDISE_ONLINE_MARKETPLACES",
    "GENERAL_MERCHANDISE_PET_SUPPLIES",
    "GENERAL_MERCHANDISE_SPORTING_GOODS",
    "GENERAL_MERCHANDISE_SUPERSTORES",
    "GENERAL_MERCHANDISE_TOBACCO_AND_VAPE",
    "GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE",
    "HOME_IMPROVEMENT_FURNITURE",
    "HOME_IMPROVEMENT_HARDWARE",
    "HOME_IMPROVEMENT_REPAIR_AND_MAINTENANCE",
    "HOME_IMPROVEMENT_SECURITY",
    "HOME_IMPROVEMENT_OTHER_HOME_IMPROVEMENT",
    "MEDICAL_DENTAL_CARE",
    "MEDICAL_EYE_CARE",
    "MEDICAL_NURSING_CARE",
    "MEDICAL_PHARMACIES_AND_SUPPLEMENTS",
    "MEDICAL_PRIMARY_CARE",
    "MEDICAL_VETERINARY_SERVICES",
    "MEDICAL_OTHER_MEDICAL",
    "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS",
    "PERSONAL_CARE_HAIR_AND_BEAUTY",
    "PERSONAL_CARE_LAUNDRY_AND_DRY_CLEANING",
    "PERSONAL_CARE_OTHER_PERSONAL_CARE",
    "GENERAL_SERVICES_ACCOUNTING_AND_FINANCIAL_PLANNING",
    "GENERAL_SERVICES_AUTOMOTIVE",
    "GENERAL_SERVICES_CHILDCARE",
    "GENERAL_SERVICES_CONSULTING_AND_LEGAL",
    "GENERAL_SERVICES_EDUCATION",
    "GENERAL_SERVICES_INSURANCE",
    "GENERAL_SERVICES_POSTAGE_AND_SHIPPING",
    "GENERAL_SERVICES_STORAGE",
    "GENERAL_SERVICES_OTHER_GENERAL_SERVICES",
    "GOVERNMENT_AND_NON_PROFIT_DONATIONS",
    "GOVERNMENT_AND_NON_PROFIT_GOVERNMENT_DEPARTMENTS_AND_AGENCIES",
    "GOVERNMENT_AND_NON_PROFIT_TAX_PAYMENT",
    "GOVERNMENT_AND_NON_PROFIT_OTHER_GOVERNMENT_AND_NON_PROFIT",
    "TRANSPORTATION_BIKES_AND_SCOOTERS",
    "TRANSPORTATION_GAS",
    "TRANSPORTATION_PARKING",
    "TRANSPORTATION_PUBLIC_TRANSIT",
    "TRANSPORTATION_TAXIS_AND_RIDE_SHARES",
    "TRANSPORTATION_TOLLS",
    "TRANSPORTATION_OTHER_TRANSPORTATION",
    "TRAVEL_FLIGHTS",
    "TRAVEL_LODGING",
    "TRAVEL_RENTAL_CARS",
    "TRAVEL_OTHER_TRAVEL",
    "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY",
    "RENT_AND_UTILITIES_INTERNET_AND_CABLE",
    "RENT_AND_UTILITIES_RENT",
    "RENT_AND_UTILITIES_SEWAGE_AND_WASTE_MANAGEMENT",
    "RENT_AND_UTILITIES_TELEPHONE",
    "RENT_AND_UTILITIES_WATER",
    "RENT_AND_UTILITIES_OTHER_UTILITIES",
)
"""Plaid's detailed personal finance categories that say what money was for: every one hearth
names a category for (``booking.proposal``); transfers, loan payments and "other" say only
where money went, and are asked as "Where did it go?" instead."""


def _by_primary(
    rules: Mapping[str, str], exceptions: Mapping[str, str] | None = None
) -> Mapping[str, str]:
    """Each detailed category whose primary, or the category itself, `rules` or `exceptions`
    name, with the category it goes to: an exception before its primary's rule."""
    found: dict[str, str] = {}
    for detailed in DETAILED_CATEGORIES:
        target = (exceptions or {}).get(detailed)
        if target is None:
            target = next((t for p, t in rules.items() if detailed.startswith(f"{p}_")), None)
        if target:
            found[detailed] = target
    return MappingProxyType(found)


HOUSING, GROCERIES, TRANSPORT, SHOPPING = (
    "Expenses:Housing",
    "Expenses:Groceries",
    "Expenses:Transport",
    "Expenses:Shopping",
)
PAY, TAX, SAVING = "Income:Pay", "Expenses:Tax", "Expenses:SavingAndInvesting"

SIMPLE = StarterSet(
    Start.SIMPLE,
    "Simple",
    "8 categories, no groups",
    (
        Starter(HOUSING, Kind.SPENDING),
        Starter(GROCERIES, Kind.SPENDING),
        Starter("Expenses:Bills", Kind.SPENDING),
        Starter(TRANSPORT, Kind.SPENDING),
        Starter("Expenses:EatingOut", Kind.SPENDING),
        Starter(SHOPPING, Kind.SPENDING),
        Starter("Expenses:Health", Kind.SPENDING),
        Starter("Expenses:EverythingElse", Kind.SPENDING),
        Starter(PAY, Kind.PAY),
        Starter("Income:OtherIncome", Kind.OTHER_INCOME),
        Starter(TAX, Kind.TAX),
        Starter(SAVING, Kind.NOT_SPENDING),
    ),
    (),
    _by_primary(
        {
            "INCOME": "Income:OtherIncome",
            "BANK_FEES": "Expenses:EverythingElse",
            "ENTERTAINMENT": "Expenses:EverythingElse",
            "FOOD_AND_DRINK": "Expenses:EatingOut",
            "GENERAL_MERCHANDISE": SHOPPING,
            "HOME_IMPROVEMENT": HOUSING,
            "MEDICAL": "Expenses:Health",
            "PERSONAL_CARE": "Expenses:EverythingElse",
            "GENERAL_SERVICES": "Expenses:EverythingElse",
            "GOVERNMENT_AND_NON_PROFIT": "Expenses:EverythingElse",
            "TRANSPORTATION": TRANSPORT,
            "TRAVEL": "Expenses:EverythingElse",
            "RENT_AND_UTILITIES": "Expenses:Bills",
        },
        {
            "INCOME_WAGES": PAY,
            "FOOD_AND_DRINK_GROCERIES": GROCERIES,
            "FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR": GROCERIES,
            "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS": "Expenses:Health",
            "GENERAL_SERVICES_AUTOMOTIVE": TRANSPORT,
            "GENERAL_SERVICES_INSURANCE": "Expenses:Bills",
            "GENERAL_SERVICES_STORAGE": HOUSING,
            "GOVERNMENT_AND_NON_PROFIT_TAX_PAYMENT": TAX,
            "RENT_AND_UTILITIES_RENT": HOUSING,
        },
    ),
)

ESSENTIALS, LIFESTYLE = "Essentials", "Lifestyle"

DETAILED = StarterSet(
    Start.DETAILED,
    "Detailed",
    "Groups, like Essentials and Lifestyle",
    (
        Starter(HOUSING, Kind.SPENDING, ESSENTIALS),
        Starter(GROCERIES, Kind.SPENDING, ESSENTIALS),
        Starter("Expenses:Utilities", Kind.SPENDING, ESSENTIALS),
        Starter(TRANSPORT, Kind.SPENDING, ESSENTIALS),
        Starter("Expenses:Dining", Kind.SPENDING, LIFESTYLE),
        Starter(SHOPPING, Kind.SPENDING, LIFESTYLE),
        Starter("Expenses:Fitness", Kind.SPENDING, LIFESTYLE),
        Starter("Expenses:Pets", Kind.SPENDING, LIFESTYLE),
        Starter("Expenses:Gifts", Kind.SPENDING, LIFESTYLE),
        Starter(PAY, Kind.PAY),
        Starter("Income:Interest", Kind.INVESTMENT_INCOME),
        Starter(TAX, Kind.TAX),
        Starter(SAVING, Kind.NOT_SPENDING),
    ),
    (ESSENTIALS, LIFESTYLE),
    _by_primary(
        {
            "FOOD_AND_DRINK": "Expenses:Dining",
            "GENERAL_MERCHANDISE": SHOPPING,
            "HOME_IMPROVEMENT": HOUSING,
            "TRANSPORTATION": TRANSPORT,
            "RENT_AND_UTILITIES": "Expenses:Utilities",
        },
        {
            "INCOME_WAGES": PAY,
            "INCOME_INTEREST_EARNED": "Income:Interest",
            "FOOD_AND_DRINK_GROCERIES": GROCERIES,
            "FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR": GROCERIES,
            "GENERAL_MERCHANDISE_GIFTS_AND_NOVELTIES": "Expenses:Gifts",
            "GENERAL_MERCHANDISE_PET_SUPPLIES": "Expenses:Pets",
            "MEDICAL_VETERINARY_SERVICES": "Expenses:Pets",
            "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS": "Expenses:Fitness",
            "GENERAL_SERVICES_AUTOMOTIVE": TRANSPORT,
            "GENERAL_SERVICES_STORAGE": HOUSING,
            "GOVERNMENT_AND_NON_PROFIT_TAX_PAYMENT": TAX,
            "RENT_AND_UTILITIES_RENT": HOUSING,
        },
    ),
)

SETS: Mapping[Start, StarterSet] = MappingProxyType({SIMPLE.key: SIMPLE, DETAILED.key: DETAILED})
"""Every set a household may start from, by its key; "From my ledger" is no set."""

LEDGER_LABEL = "From my ledger"
LEDGER_SUMMARY = "What your beancount ledger already uses"
