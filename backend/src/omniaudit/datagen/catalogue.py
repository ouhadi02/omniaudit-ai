"""Fictitious catalogue: buyer, suppliers and articles. No real company, person, ICE or IBAN."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class SupplierProfile:
    """A fictitious supplier and the article categories it sells."""

    name: str
    address: str
    city: str
    country: str
    ice: str
    currency: str
    categories: tuple[str, ...]


@dataclass(frozen=True)
class BuyerProfile:
    """The fictitious buyer company."""

    name: str
    address: str
    city: str
    country: str
    ice: str


@dataclass(frozen=True)
class Article:
    """A fictitious article with its base unit price (excluding tax)."""

    reference: str
    description: str
    unit: str
    unit_price: Decimal
    tax_rate: Decimal
    category: str


BUYER = BuyerProfile(
    name="Société Demo Industries SA",
    address="Zone industrielle Les Lauriers, lot 14",
    city="Casablanca",
    country="MA",
    ice="001000000000001",
)

SUPPLIERS: tuple[SupplierProfile, ...] = (
    SupplierProfile(
        "Atlas Fournitures SARL",
        "8 rue des Orangers",
        "Casablanca",
        "MA",
        "001100000000011",
        "MAD",
        ("papeterie", "emballage"),
    ),
    SupplierProfile(
        "Maghreb Pack SA",
        "21 avenue des Palmiers",
        "Tanger",
        "MA",
        "001200000000022",
        "MAD",
        ("emballage", "entretien"),
    ),
    SupplierProfile(
        "ProNet Services SARL",
        "5 rue des Jasmins",
        "Rabat",
        "MA",
        "001300000000033",
        "MAD",
        ("entretien", "cantine"),
    ),
    SupplierProfile(
        "Sahara Informatique SARL",
        "33 boulevard des Acacias",
        "Casablanca",
        "MA",
        "001400000000044",
        "MAD",
        ("informatique", "papeterie"),
    ),
    SupplierProfile(
        "Technimaint Maroc SA",
        "12 rue des Cèdres",
        "Kénitra",
        "MA",
        "001500000000055",
        "MAD",
        ("maintenance", "entretien"),
    ),
    SupplierProfile(
        "Cafés du Souss SARL",
        "47 avenue des Arganiers",
        "Agadir",
        "MA",
        "001600000000066",
        "MAD",
        ("cantine", "emballage"),
    ),
    SupplierProfile(
        "Lumière Bureautique SAS",
        "9 rue des Tilleuls",
        "Lyon",
        "FR",
        "001700000000077",
        "EUR",
        ("informatique", "papeterie", "maintenance"),
    ),
)


def _a(
    reference: str, description: str, unit: str, price: str, rate: str, category: str
) -> Article:
    """Build an article from text values."""
    return Article(reference, description, unit, Decimal(price), Decimal(rate), category)


ARTICLES: tuple[Article, ...] = (
    _a("BUR-0001", "Carton de 5 ramettes papier A4 80 g", "BOX", "145.00", "20.00", "papeterie"),
    _a("BUR-0002", "Stylos à bille bleus, boîte de 50", "BOX", "62.50", "20.00", "papeterie"),
    _a("BUR-0003", "Classeur à levier A4", "PCE", "18.90", "20.00", "papeterie"),
    _a("BUR-0004", "Cahier de registre 200 pages", "PCE", "34.00", "20.00", "papeterie"),
    _a("BUR-0005", "Livret de procédures imprimé", "PCE", "85.00", "0.00", "papeterie"),
    _a("EMB-0001", "Carton d'expédition 40 x 30 x 30 cm", "PCE", "6.80", "20.00", "emballage"),
    _a("EMB-0002", "Film étirable 500 mm", "KG", "38.50", "20.00", "emballage"),
    _a("EMB-0003", "Ruban adhésif d'emballage 50 mm", "M", "0.45", "20.00", "emballage"),
    _a("EMB-0004", "Palette bois 120 x 80 cm", "PAL", "95.00", "20.00", "emballage"),
    _a("EMB-0005", "Papier kraft en rouleau", "KG", "22.00", "20.00", "emballage"),
    _a("EMB-0006", "Sachets plastiques zip, boîte de 500", "BOX", "74.00", "20.00", "emballage"),
    _a("ENT-0001", "Détergent multi-surfaces", "L", "14.20", "20.00", "entretien"),
    _a("ENT-0002", "Savon liquide pour les mains", "L", "11.80", "20.00", "entretien"),
    _a("ENT-0003", "Eau de javel concentrée", "L", "6.40", "14.00", "entretien"),
    _a("ENT-0004", "Sacs poubelle 100 L, rouleau de 20", "PCE", "12.00", "20.00", "entretien"),
    _a("ENT-0005", "Essuie-tout industriel, carton de 6", "BOX", "96.00", "20.00", "entretien"),
    _a("ENT-0006", "Désinfectant de surfaces", "L", "28.00", "10.00", "entretien"),
    _a("INF-0001", "Souris optique USB", "PCE", "79.00", "20.00", "informatique"),
    _a("INF-0002", "Clavier AZERTY USB", "PCE", "129.00", "20.00", "informatique"),
    _a("INF-0003", "Câble réseau RJ45 catégorie 6", "M", "3.20", "20.00", "informatique"),
    _a("INF-0004", "Disque SSD externe 1 To", "PCE", "749.00", "20.00", "informatique"),
    _a("INF-0005", "Hub USB-C 7 ports", "PCE", "289.00", "20.00", "informatique"),
    _a("INF-0006", "Cartouche d'encre noire", "PCE", "215.00", "20.00", "informatique"),
    _a(
        "MAI-0001", "Maintenance préventive de climatisation", "H", "320.00", "20.00", "maintenance"
    ),
    _a("MAI-0002", "Intervention d'un électricien", "H", "280.00", "20.00", "maintenance"),
    _a("MAI-0003", "Contrôle annuel d'un extincteur", "PCE", "45.00", "20.00", "maintenance"),
    _a("MAI-0004", "Lubrifiant industriel", "L", "64.00", "20.00", "maintenance"),
    _a("MAI-0005", "Graisse multi-usage", "KG", "52.00", "20.00", "maintenance"),
    _a("MAI-0006", "Transport de matériel sur site", "H", "350.00", "14.00", "maintenance"),
    _a("CAN-0001", "Eau minérale 1,5 L, palette", "PAL", "1850.00", "7.00", "cantine"),
    _a("CAN-0002", "Café moulu", "KG", "98.00", "10.00", "cantine"),
    _a("CAN-0003", "Sucre en morceaux", "KG", "11.50", "10.00", "cantine"),
    _a("CAN-0004", "Gobelets carton 20 cl, carton de 1000", "BOX", "58.00", "20.00", "cantine"),
    _a("CAN-0005", "Thé vert en vrac", "KG", "64.00", "10.00", "cantine"),
    _a("CAN-0006", "Lait UHT 1 L, carton de 12", "BOX", "108.00", "7.00", "cantine"),
)

RECEIVERS: tuple[str, ...] = (
    "Yassine Berrada",
    "Salma Khattabi",
    "Omar Lahlou",
    "Nadia Benjelloun",
    "Karim Tazi",
)
"""Fictitious names of the people who receive the goods."""
