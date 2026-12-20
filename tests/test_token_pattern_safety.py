"""Reject common backtracking hazards before token patterns can be matched."""

import re
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import pytest

from pipeline_init.config.rulesets import RulesetError, load_ruleset
from pipeline_init.config.tokens import Token, TokenKind, token_pattern_risk
from pipeline_init.messages import msg, render

REJECTED = [
    pytest.param(pattern, id=name)
    for name, pattern in [
        ("consecutive-capturing", r"(a?b?)+"),
        ("consecutive-through-zero-width", r"(?:a?(?=b)b?)+"),
        ("consecutive-through-empty", r"(?:a?()b?)+"),
        ("consecutive-same", r"(?:a?a?)+"),
        ("consecutive-distinct", r"(?:a?b?)+"),
        ("consecutive-classes", r"(?:[a-z]?[0-9]?)+"),
        ("consecutive-fixed", r"(?:(?:a?){2})+"),
        ("optional-bounded", r"(?:a{0,2})+"),
        ("ignorecase-dotless", r"(?i)(?:\u0131a|ia)+"),
        ("ignorecase-dotted", r"(?i)(?:\u0130a|ia)+"),
        ("nullable-capturing-anchor", r"(?:(^)a+)+"),
        ("nullable-capturing-assertion", r"(?:((?=a))a+)+"),
        ("nullable-anchor", r"(?:(?:^)a+)+"),
        ("nullable-assertion", r"(?:(?:(?=a))a+)+"),
        ("nullable-fixed", r"(?:(?:x?){2}a+)+"),
        ("nullable-atomic", r"(?:(?>x?)a+)+"),
        ("review-version-false-positive", r"[a-z]+(?:_(?:v|ver)\d+)*"),
        ("review-direction-false-positive", r"[a-z]+(?:_(?:lf|lt|rt))*"),
        ("review-camel-false-positive", r"[a-z]+(?:[A-Z][a-z]*|\d+)*"),
        ("review-snake-number-false-positive", r"[a-z]+(?:_[a-z]+|\d+)*"),
        ("H1-optional-repeat", r"(?:(?:a+)?)+b"),
        ("H2-nullable-group", r"(?:(x?)a+)+"),
        ("H3-fixed-one", r"(?:(?:a+){1})+"),
        ("H4-atomic", r"(?:(?>(a+)+b))"),
        ("H4-possessive-plus", r"(?:(?:a+)+b)++"),
        ("H4-possessive-star", r"(?:(?:a+)+b)*+c"),
        ("H5-fixed-zero", r"(?:a{0}a+)+"),
        ("H6-assert", r"(?:(?=a)a+)+"),
        ("H6-assert-not", r"(?:(?!b)a+)+"),
        ("H6-anchor", r"(?:^a+)+"),
        ("H7-conditional", r"(x)?(?:(?(1)a+|a+))+"),
        ("H8-global-ignorecase", r"(?i)(?:ab|Ab)+"),
        ("H8-scoped-ignorecase", r"(?:ab|(?i:Ab))+"),
        ("H8-scoped-prefix", r"(?:A|(?i:a)x)+"),
        ("atomic-nested", r"(?>(a+)+)+"),
        ("possessive-nested", r"(?:(a+)+)++"),
        ("atomic-branches", r"(?>(a|ab)*)+"),
        ("fixed-outer", r"(?:a+){2}"),
        ("one-repeating-branch", r"(?:bc|a+)+"),
        ("nullable-branch-prefix", r"(?:(?:x|())a+)+"),
        ("nullable-conditional-prefix", r"(x)?(?:(?(1)b|)a+)+"),
        ("conditional-risk", r"(x)?(?(1)b|(a+)+)"),
        ("conditional-else-repeat", r"(x)?(?:(?(1)b|a+))+"),
        ("conditional-overlap", r"(x)?(?:(?(1)ab|ac))+"),
        ("five-unbounded", r"a*a*a*a*a*b"),
        ("five-lazy", r"a*?a*?a*?a*?a*?b"),
        ("five-in-branches", r"a*b*c*|d*e*"),
        ("zero-width-overlap", r"(?:(?=a)ab|ac)+"),
        ("known-snake-false-positive", r"(?:[a-z]+_)*[a-z]+"),
        ("known-decimal-false-positive", r"(?:\d+\.)*\d+"),
        ("known-foo-false-positive", r"(?:foo|bar|baz)+"),
        ("nested-plus", r"(a+)+"),
        ("nested-star", r"(a*)*"),
        ("word-space", r"(\w+\s?)+"),
        ("nested-any", r"(.*)*x"),
        ("noncapturing", r"(?:a+)+$"),
        ("bounded", r"(a{1,5}){2,}"),
        ("lazy-outer", r"(a+)+?"),
        ("lazy-inner", r"(a+?)+"),
        ("optional-prefix", r"(?:x?a+)+"),
        ("optional-lazy-prefix", r"(?:x??a+)+"),
        ("leading-group", r"(?:(a+))+"),
        ("leading-branch", r"(?:a+|bc)+"),
        ("duplicate-branch", r"(a|a)*"),
        ("overlapping-branch", r"(a|ab)*c"),
        ("empty-branch", r"(?:a|)+"),
        ("class-branches", r"(?:\d+|[a-z]+)*"),
        ("class-start", r"(?:[a-z]x|\dy)*"),
        ("any-start", r"(?:.x|ay)*"),
        ("shared-literal", r"(?:(a)b|acx|adx)*"),
        ("group-branch", r"(?:((a)b|acx|adx))*"),
        ("group-start-branch", r"(?:(a)b|ac)*"),
        ("optional-start-branch", r"(?:a?b|cd)*"),
        ("backreference", r"(a)\1"),
        ("atomic-backreference", r"(?>(a)\1)"),
        ("possessive-backreference", r"(?:(a)\1)++"),
        ("lookahead", r"(?=(a+)+)a"),
        ("negative-lookahead", r"(?!(a+)+)a"),
        ("lookbehind", r"(a)(?<=\1)b"),
        ("branch-walk", r"x|y(a+)+"),
        ("later-repeat", r"ab(a+)+"),
        ("after-atomic", r"(?>a+)(b+)+"),
        ("known-false-positive", r"(?:[a-z]+-)*[a-z]+"),
    ]
]
ACCEPTED = [
    pytest.param(pattern, id=name)
    for name, pattern in [
        ("nonnullable-fixed-prefix", r"(?:(?:a?b){2})+"),
        ("single-fixed-optional", r"(?:(?:a?){1})+"),
        ("zero-width-only-fixed", r"(?:(?:^){2})+"),
        ("optional-before-literal", r"(?:a?b)+"),
        ("zero-count-branch", r"(?:a{0}b|ac)+"),
        ("atomic-overlap-exempt", r"(?:(?>a|ab)c)+"),
        ("possessive-overlap-exempt", r"(?:(?:a|ab)*+c)+"),
        ("undetected-optional-overlap", r"(?:a[ab]?)+"),
        ("undetected-next-iteration", r"(?:ab?|b)+"),
        ("undetected-bounded-word", r"(?:a\w{0,3})+"),
        ("undetected-bounded-class", r"(?:[a-z][a-z0-9]{0,8})+"),
        ("undetected-flat-optionals", "a?" * 30 + "a{30}"),
        ("undetected-bounded-polynomial", "a{0,254}" * 5),
        ("undetected-fixed-outer-polynomial", r"(?:.a*a*){3}b"),
        ("undetected-later-repeat", r"(?:[a-z][a-z0-9]*)+"),
        ("undetected-literal-overlap", r"(aa*)+"),
        ("undetected-bounded-optional", r"(a?){25}a{25}"),
        ("rewritten-snake", r"[a-z]+(?:_[a-z]+)*"),
        ("rewritten-decimal", r"\d+(?:\.\d+)*"),
        ("rewritten-alternatives", r"(?:foo|ba[rz])+"),
        ("fixed-branch-start", r"(?:a{2}b|cd)+"),
        ("atomic-branch-start", r"(?:(?>ab)|cd)+"),
        ("empty-group-branch-start", r"(?:()ab|cd)+"),
        ("fixed-inner", r"(?:\d{2})+"),
        ("fixed-inner-separated", r"(?:[A-Z]{2}_)+[a-z]+"),
        ("zero-fixed-inner", r"(?:a{0}b)+"),
        ("four-unbounded", r"a*a*a*a*b"),
        ("possessive-not-counted", r"a*+a*+a*+a*+a*+b"),
        ("ignorecase-distinct", r"(?i)(?:ab|cd)+"),
        ("scoped-ignorecase-distinct", r"(?:ab|(?i:Cd))+"),
        ("zero-width-distinct", r"(?:(?=a)ab|cd)+"),
        ("alphanumeric", r"[A-Za-z0-9]+"),
        ("bounded", r"[a-z]{2,8}"),
        ("optional", r"(?:abc)?"),
        ("camel-case", r"[A-Z][a-z]+(?:[A-Z][a-z]+)*"),
        ("snake-case", r"[a-z]+(?:_[a-z]+)*"),
        ("decimal", r"\d+(?:\.\d+)?"),
        ("mixed-snake", r"[A-Za-z]+(?:_[A-Za-z0-9]+)*"),
        ("distinct-branches", r"(?:ab|cd)*"),
        ("unrepeated-branches", r"(foo|bar)"),
        ("possessive", r"(a+)++"),
        ("atomic", r"(?>a+)+"),
        ("possessive-branches", r"(?:a|ab)*+"),
        ("grouped-distinct-branches", r"(?:(a)b|(c)d)*"),
        ("optional-group", r"(?:(?:ab)?)+"),
        ("empty-group", r"(?:())+"),
        ("empty", r"(?:)"),
        ("assertion", r"(?=ab)ab"),
        ("polynomial", r"a*a*a*a*b"),
        ("conditional", r"(a)?(?(1)b|c)"),
        ("conditional-no-else", r"(a)?(?(1)b)"),
        ("single-repeat", r"(?:a{1})+"),
        ("literal-before-group", r"(?:a(bc))*"),
        ("optional-only", r"(?:a?)*"),
    ]
]


@pytest.mark.parametrize("pattern", REJECTED)
def test_reject_token_pattern(pattern: str) -> None:
    assert token_pattern_risk(pattern) is not None
    with pytest.raises(ValueError, match="token asset: pattern may take excessive time"):
        Token("asset", TokenKind.NAME, pattern=pattern)


@pytest.mark.parametrize("pattern", ACCEPTED)
def test_accept_token_pattern(pattern: str) -> None:
    assert token_pattern_risk(pattern) is None
    assert Token("asset", TokenKind.NAME, pattern=pattern).pattern == pattern


@pytest.mark.parametrize("pattern", REJECTED)
def test_reject_ruleset_pattern(tmp_path: Path, pattern: str) -> None:
    path = tmp_path / "unsafe.toml"
    path.write_text(
        '[ruleset]\nname = "test"\nversion = "0.1.0"\n'
        f"[tokens.asset]\nkind = 'name'\npattern = '{pattern}'\n"
        '[templates]\nfile = "{asset}"\n',
        encoding="utf-8",
    )
    with pytest.raises(RulesetError) as caught:
        load_ruleset(path)
    assert caught.value.source == str(path)
    assert caught.value.location == "tokens.asset"
    assert "token asset: pattern may take excessive time" in str(caught.value)
    localized = render(caught.value.reason, "ja")
    reason = token_pattern_risk(pattern)
    assert reason is not None
    assert render(reason, "ja") in localized
    assert any(
        word in localized
        for word in ("後方参照", "入れ子の繰り返し", "選択肢", "4個", "連続する省略可能")
    )
    assert "この危険を避けるように書き直してください" in localized


@pytest.mark.parametrize(
    ("pattern", "value"),
    [
        pytest.param(r"[A-Z][a-z]+(?:[A-Z][a-z]+)*", "A" + "a" * 253 + "!", id="camel"),
        pytest.param(r"[a-z]+(?:_[a-z]+)*", "a" * 254 + "!", id="snake"),
    ],
)
def test_realistic_pattern_time(pattern: str, value: str) -> None:
    token = Token("asset", TokenKind.NAME, pattern=pattern)
    assert len(value) == 255
    start = perf_counter()
    assert not token.matches(value)
    assert perf_counter() - start < 0.5


@pytest.mark.parametrize("pattern", REJECTED)
def test_rejection_precedes_matching(monkeypatch: pytest.MonkeyPatch, pattern: str) -> None:
    def unexpected_match(self: Token, value: str) -> bool:
        pytest.fail(f"Rejected pattern must never match a {len(value)}-character value")

    monkeypatch.setattr(Token, "matches", unexpected_match)
    with pytest.raises(ValueError, match="pattern may take excessive time"):
        token = Token("asset", TokenKind.NAME, pattern=pattern)
        token.matches("a" * 25 + "!")


@pytest.mark.parametrize("length", [512, 513])
def test_token_pattern_length(length: int) -> None:
    pattern = "[a-z]" * (length // 5) + "a" * (length % 5)
    assert len(pattern) == length
    if length == 512:
        assert Token("asset", TokenKind.NAME, pattern=pattern).pattern == pattern
    else:
        with pytest.raises(ValueError, match="512"):
            Token("asset", TokenKind.NAME, pattern=pattern)


def test_deep_pattern_within_length_limit() -> None:
    pattern = "(?:" * 120 + "a" + ")" * 120
    assert len(pattern) <= 512
    try:
        token = Token("asset", TokenKind.NAME, pattern=pattern)
    except ValueError:
        pass
    else:
        assert token.pattern == pattern


def test_pattern_risk_recursion_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from pipeline_init.config import tokens

    tree: list[tuple[object, object]] = []
    for _ in range(2000):
        tree = [(tokens._Constants.SUBPATTERN, (None, 0, 0, tree))]
    monkeypatch.setattr(tokens._Parser, "parse", lambda pattern: tree)
    assert token_pattern_risk("a") == msg("tokens.pattern_too_deep")
    reason = token_pattern_risk("a")
    assert reason is not None
    assert render(reason, "ja") == "パターンの入れ子が深すぎる"


@pytest.mark.parametrize(
    "pattern", [r"(?:a?a?)+", r"(?:a?b?)+", r"(?:[a-z]?[0-9]?)+", r"(?:(?:a?){2})+"]
)
def test_consecutive_optional_reason(pattern: str) -> None:
    assert token_pattern_risk(pattern) == msg("tokens.pattern_consecutive_optional")


@pytest.mark.parametrize(
    "pattern",
    [r"(?:(?:^)a+)+", r"(?:(?:(?=a))a+)+", r"(?:(?:x?){2}a+)+", r"(?:(?>x?)a+)+"],
)
def test_nullable_prefix_nested_repeat_reason(pattern: str) -> None:
    assert token_pattern_risk(pattern) == msg("tokens.pattern_nested_repeat")


@pytest.mark.parametrize("depth", [257, 500, 5000])
def test_deep_pattern_is_rejected_before_compilation(depth: int) -> None:
    """Reject a deeply nested pattern by length, so compiling it cannot overflow the stack."""
    pattern = "(" * depth + "a" + ")" * depth
    assert len(pattern) > 512
    with pytest.raises(ValueError, match="exceeds 512 characters"):
        Token("asset", TokenKind.NAME, pattern=pattern)


def test_deep_pattern_in_a_ruleset_is_a_ruleset_error(tmp_path: Path) -> None:
    """Report an over-long pattern in a TOML ruleset as a RulesetError, English and Japanese."""
    pattern = "(" * 500 + "a" + ")" * 500
    path = tmp_path / "deep.toml"
    path.write_text(
        '[ruleset]\nname = "test"\nversion = "0.1.0"\n'
        f"[tokens.asset]\nkind = 'name'\npattern = '{pattern}'\n"
        '[templates]\nfile = "{asset}"\n',
        encoding="utf-8",
    )
    with pytest.raises(RulesetError) as caught:
        load_ruleset(path)
    assert caught.value.location == "tokens.asset"
    assert "exceeds 512 characters" in str(caught.value)
    assert "512 文字を超過" in render(caught.value.reason, "ja")


def test_compile_recursion_error_is_a_rejection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn a RecursionError raised by re.compile into the localized too-deep rejection."""
    from pipeline_init.config import tokens

    def overflow(pattern: str) -> None:
        raise RecursionError

    monkeypatch.setattr(
        tokens, "re", SimpleNamespace(compile=overflow, error=re.error, fullmatch=re.fullmatch)
    )
    with pytest.raises(ValueError) as caught:
        Token("asset", TokenKind.NAME, pattern="[a-z]+")
    assert str(msg("tokens.pattern_too_deep")) in str(caught.value)
