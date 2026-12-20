"""Reject common backtracking hazards before token patterns can be matched."""

from pathlib import Path
from time import perf_counter

import pytest

from pipeline_init.config.rulesets import RulesetError, load_ruleset
from pipeline_init.config.tokens import Token, TokenKind, token_pattern_risk
from pipeline_init.messages import render

REJECTED = [
    pytest.param(pattern, id=name)
    for name, pattern in [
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
    assert any(word in localized for word in ("後方参照", "入れ子の繰り返し", "選択肢", "4個"))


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
