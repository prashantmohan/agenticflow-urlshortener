from app.codes import ALPHABET, CODE_LENGTH, generate_code, valid_alias


def test_code_shape_and_alphabet():
    code = generate_code()
    assert len(code) == CODE_LENGTH == 7
    assert set(code) <= set(ALPHABET)


def test_codes_are_not_sequential():
    assert len({generate_code() for _ in range(500)}) == 500


def test_alias_rules():
    assert valid_alias("my-link_1")
    assert not valid_alias("ab")
    assert not valid_alias("has space")
    assert not valid_alias("api")
