from app.processing.vocab import (
    clean_phone,
    fold,
    match_option,
    normalize_energy_class,
    normalize_floor,
)


def test_fold_is_accent_and_case_insensitive():
    assert fold("Χαλάνδρι") == fold("ΧΑΛΑΝΔΡΙ") == fold("χαλανδρι")
    assert fold("Άνω Πάτημα") == "ΑΝΩ ΠΑΤΗΜΑ"
    assert fold(None) == ""


def test_normalize_floor_variants():
    assert normalize_floor("3ος") == "3ος"
    assert normalize_floor("Ισόγ.") == "Ισόγειο"
    assert normalize_floor("Ημιυπόγειο") == "Ημιυπόγειο"
    assert normalize_floor("Υπερυψ.") == "Υπερυψωμένο Ισόγειο"
    assert normalize_floor(0) == "Ισόγειο"
    assert normalize_floor(14) == "12+"
    assert normalize_floor(-1) == "-1ος"
    assert normalize_floor("") is None


def test_energy_class_accepts_latin_letters():
    assert normalize_energy_class("B+") == "Β+"
    assert normalize_energy_class("Α+") == "Α+"
    assert normalize_energy_class("C") == "Γ"
    assert normalize_energy_class("Εξαιρείται") == "Εξαιρείται"
    assert normalize_energy_class("nonsense") is None


def test_clean_phone():
    assert clean_phone("+30 697 123 4567") == "6971234567"
    assert clean_phone("0030 210 1234567") == "2101234567"
    assert clean_phone("+44 7700 900123") == "00447700900123"
    assert clean_phone(None) is None


def test_match_option_returns_exact_crm_spelling():
    # The CRM spells "Χωρίς" with a Latin X; users type a Greek one.
    assert match_option("heating_type", "Χωρίς θέρμανση") is None
    assert match_option("heating_type", "Xωρίς θέρμανση") == "Xωρίς θέρμανση"
    assert match_option("heating_medium", "φυσικο αεριο") == "Φυσικό αέριο"
