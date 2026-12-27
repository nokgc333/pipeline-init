# Security policy

## Supported versions

Only the latest released version receives security fixes.

In 1.x, a security fix may reject input previously accepted unsafely, including in a patch
release. Any such compatibility exception is named in the release notes and this policy.

## Reporting a vulnerability

Please do not open a public issue for a vulnerability. Use GitHub's private reporting instead:

1. Open the [Security tab](https://github.com/nokgc333/pipeline-init/security) of this repository.
2. Choose **Report a vulnerability** and describe the problem.

Include the affected version (`pipeline-init --version`), your operating system and Python version,
the smallest input that reproduces the problem (a `pipeline.toml`, a ruleset, or a file list), and
the effect you observed.

This is a small project maintained by one person, so there is no guaranteed response time. Reports
are read on a best-effort basis. A confirmed vulnerability is fixed in a new release, and you may be
credited in the release notes if you wish.

## Scope

`pipeline-init` has no network access, no credentials, and no personal data. It reads project
files and writes only below the project root, apart from `schema --output FILE`, which writes the
file you name and never overwrites an existing path. Reports are in scope when they show that:

- a path built from a template, token, adapter output or command-line argument can leave the
  project root, or that an existing file other than the baseline (`check --all --write-baseline`
  replaces it atomically) can be overwritten;
- a malicious `pipeline.toml`, ruleset, exceptions file or baseline can run code, read files
  outside the project (other than the ruleset file that `--ruleset` or `project.ruleset_file`
  selects, which is read from wherever it points by design), or make a command hang or exhaust
  memory (for example through a crafted glob pattern);
- `check --all` follows a symbolic link out of the project root.

Glob pattern and path limits bound each single glob match. Ruleset size and count limits
bound aggregate ruleset work, but do not bound the link check in `check --all` on very deep
directory chains or token regex matching time.

Token `pattern` entries use Python `re`. TOML rulesets and Python-built tokens reject
these shapes at load time:

- nested ambiguous repetition at the start of a repeated body, seen through leading optional,
  empty-matching and zero-width elements and fixed-count repeats;
- two or more consecutive optional elements at the start of a repeated body; each nullable
  element counts once, a fixed-count repeat of a nullable body counts its repetitions,
  zero-width items are transparent, and counting stops at the first non-nullable element;
- overlapping or empty alternatives inside repetition, conservatively requiring distinct
  literal starts; when IGNORECASE appears globally or in any scope, starts overlap if Python
  `re` matches either escaped literal against the other with IGNORECASE (rather than Unicode
  casefold equality);
- backreferences;
- more than four unbounded non-possessive repeats (`max == unlimited`) in one pattern,
  including groups and branches;
- patterns longer than 512 characters, checked before compilation (so a deeply nested pattern
  cannot overflow the parser first). A `RecursionError` during compilation or structural analysis
  is converted to a localized rejection for excessive nesting.

An ambiguous inner repeat has a maximum greater than one and different minimum and maximum.
Fixed-count inner repeats such as `(?:\d{2})+` and `(?:[A-Z]{2}_)+[a-z]+` are accepted,
while `(a+){2}` is rejected. `(?:a?a?)+`, `(?:a?b?)+`, `(?:[a-z]?[0-9]?)+` and
`(?:(?:a?){2})+` are rejected, while `(?:a?)*`, `(?:(?:ab)?)+` and `(?:a?b)+` are accepted.
Atomic groups and possessive repeats are checked inside for nested repeats and first-position
rules. A possessive repeat's own body-start checks are exempt, and an atomic group shields its
inner repeat from being treated as a leading ambiguous repeat by an outside repeat.
The overlapping-alternatives check for an enclosing repeat does **not** descend inside atomic
groups or possessive repeats: `(?:(?>a|ab)c)+` and `(?:(?:a|ab)*+c)+` are accepted.
Repeats nested inside those constructs are still analyzed individually: `(a+)++` and
`(?>a+)+` are accepted, but `(?:(?:a+)+b)++`, `(?>(a+)+b)` and `(?>(a|ab)*)+` are rejected.

This is a best-effort structural check, not a proof of bounded matching time. Known leaks include:

- a repeated body whose first element overlaps a later optional or bounded repeat, or an
  alternative of the next iteration: `(?:[a-z][a-z0-9]*)+`, `(aa*)+`, `(?:a[ab]?)+`,
  `(?:ab?|b)+`, `(?:a\w{0,3})+` and `(?:[a-z][a-z0-9]{0,8})+`;
- an optional element followed by an overlapping mandatory element in a repeated body, such as
  `(?:a?a)+` and `(?:\d?\d)+` (only two or more consecutive optional elements are rejected);
- bounded optional repeats such as `(a?){25}a{25}` and a flat concatenation of 30 `a?` elements
  followed by `a{30}`;
- polynomial growth through bounded repeats, such as five concatenated `a{0,254}` elements:
  the cap counts only unbounded repeats, and on a 255-byte name `{0,254}` behaves like `*`;
- fixed outer counts multiplying inner repeats, such as `(?:.a*a*){3}b`.

Ruleset size and count limits bound total ruleset work: 64 KiB of UTF-8 text, 64 tokens,
64 templates, 256 exclude patterns, 512 layout folders, 512 placement entries, and 256 values
per enum token. File reads stop after 65,537 bytes and oversized input is rejected before parsing.
These limits do not guarantee bounded token regex matching time.

These accepted forms can still take seconds to effectively forever on names near the 255-byte
limit. The name limit bounds input size, not elapsed time. Four unbounded repeats in
`a*a*a*a*b` are accepted, while five in `a*a*a*a*a*b` exceed the cap.
A review fuzzing run against an earlier version of this check (before the consecutive-optional
rule and the length cap) reported 15,151 generated patterns, 12,631 accepted and 25 accepted
patterns slower than one second (about 0.2% of accepted patterns). This is a reported sample, not
a bound, and not reproduced by the regression tests. A linear-time matcher was evaluated and is not part of 1.x;
see "Token matcher evaluation" in [docs/design.md](docs/design.md).

Known false positives and accepted rewrites are:

- `(?:[a-z]+_)*[a-z]+` → `[a-z]+(?:_[a-z]+)*`;
- `(?:\d+\.)*\d+` → `\d+(?:\.\d+)*`;
- `(?:a?b?c)+` is rejected (two consecutive optional elements) although it is linear; rewrite it
  so that no two optional elements are adjacent;
- `(?:foo|bar|baz)+` → `(?:foo|ba[rz])+`;
- `[a-z]+(?:_(?:v|ver)\d+)*` → `[a-z]+(?:_v(?:er)?\d+)*` (the parser factors the
  original shared prefix into an empty alternative);
- `[a-z]+(?:_(?:lf|lt|rt))*` → `[a-z]+(?:_(?:l[ft]|rt))*`;
- `[a-z]+(?:[A-Z][a-z]*|\d+)*` → `[a-z]+\d*+(?:[A-Z][a-z]*\d*+)*`;
- `[a-z]+(?:_[a-z]+|\d+)*` → `[a-z]+\d*+(?:_[a-z]+\d*+)*`.

Each rewrite was checked for acceptance and brute-force match equivalence on a small alphabet:
respectively `ab_` through length 7, `01.` through length 7, `fobarz` through length 6,
`aver_1` through length 7, `alftr_` through length 6, `abAB01` through length 6 and `ab_01`
through length 6. These finite checks are not a proof for all inputs.
Rulesets written for 0.1.0 containing a rejected shape must be rewritten before loading;
acceptance does not guarantee bounded matching time.

A crafted ruleset can still make a command slow or hang. Untrusted rulesets should not be run
in CI without a time limit. These limits are also described in docs/design.md; other ways to
make a command hang remain in scope.

Out of scope:

- Adapters are Python packages that the user installed. They run as normal Python code, so a
  malicious installed adapter is a supply-chain problem, not a flaw in this tool. Note that
  `python -m pipeline_init` run inside an untrusted folder can import adapters from distributions
  in the current directory; this is a property of `python -m` and is documented in the README.
- Findings that need write access to the user's own Python environment or to the project files
  the user already controls.
