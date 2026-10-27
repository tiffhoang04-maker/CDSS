import pytest

from cdss.services.aliases import AliasTable

# Verified live-KG identity data (2026-10-26). The alias table must not disagree with it.
VERIFIED = {
    "DOID:0080158": ("herpes simplex virus keratitis", "MONDO:0015288", "viral"),
    "CUdisease:001": ("Acanthamoeba keratitis", "MONDO:0005629", "protozoal"),
    "CUdisease:002": ("Adenoviral keratitis", None, "viral"),
    "CUdisease:003": ("Atopic keratoconjunctivitis", "MONDO:0015599", "allergic_inflammatory"),
    "CUdisease:004": ("Bacterial keratitis", None, "bacterial"),
    "CUdisease:005": ("Fungal keratitis", "MONDO:0033821", "fungal"),
    "CUdisease:006": ("Mpox keratitis", None, "viral"),
    "CUdisease:007": ("Neurotrophic keratitis", "MONDO:0015290", "neurotrophic"),
    "CUdisease:008": ("Nocardia keratitis", None, "bacterial"),
    "CUdisease:009": ("Nontuberculous mycobacterial keratitis", None, "bacterial"),
    "CUdisease:010": ("Peripheral ulcerative keratitis", None, "immune_inflammatory"),
    "CUdisease:011": ("Pythium keratitis", None, "oomycete"),
    "DOID:10439": ("Mooren's ulcer", "MONDO:0001032", "immune_inflammatory"),
}


@pytest.fixture
def table(config_dir):
    return AliasTable.from_yaml(config_dir / "etiology_aliases.yaml")


def test_table_matches_verified_kg_identity(table):
    assert set(table.identifiers()) == set(VERIFIED)
    for e in table.entries:
        name, mondo, cls = VERIFIED[e["identifier"]]
        assert e["canonical_name"] == name
        assert e.get("mondo_id") == mondo, f"no fabricated MONDO for {e['identifier']}"
        assert e["etiology_class"] == cls


@pytest.mark.parametrize("text,ident,via", [
    ("DOID:10439", "DOID:10439", "identifier"),
    ("doid:10439", "DOID:10439", "identifier"),
    ("MONDO:0001032", "DOID:10439", "mondo"),
    ("Mooren ulcer", "DOID:10439", "alias"),
    ("Mooren’s ulcer", "DOID:10439", "name"),
    ("mooren's ulcer", "DOID:10439", "name"),
    ("HSK", "DOID:0080158", "alias"),
    ("Herpes simplex virus keratitis", "DOID:0080158", "name"),
    ("PUK", "CUdisease:010", "alias"),
    ("NTM keratitis", "CUdisease:009", "alias"),
    ("cudisease:004", None, None),      # identifier namespaces are case-sensitive except DOID/HP/MONDO
])
def test_canonicalize(table, text, ident, via):
    r = table.canonicalize(text)
    if ident is None:
        assert r is None
    else:
        assert r.identifier == ident and r.matched_via == via


def test_no_fuzzy_match(table):
    assert table.canonicalize("keratitis") is None
    assert table.canonicalize("Infectious keratitis") is None   # hierarchy node is not a target
    assert table.canonicalize("") is None
