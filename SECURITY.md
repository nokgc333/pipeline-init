# Security policy

## Supported versions

Only the latest released version receives security fixes, and before
1.0.0 a fix may require a new `0.Y.Z` release rather than a patch to an older one.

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

Glob pattern and path limits bound each single glob match, not total work from ruleset size
or the link check in `check --all` on very deep directory chains. Token regular expressions
reject the following shapes at load time:

- nested ambiguous repetition at the start of a repeated body, looking through optional,
  empty-matching and zero-width leading elements (including conditional arms);
- overlapping or empty alternatives inside repetition, conservatively requiring distinct
  literal starts and comparing them with Unicode casefold when IGNORECASE occurs anywhere;
- backreferences;
- more than four unbounded non-possessive repeats anywhere in the tree, including branches.

Fixed-count inner repeats such as `(?:\d{2})+` and `(?:[A-Z]{2}_)+[a-z]+` are accepted;
`(a+){2}` is rejected. Atomic groups and possessive repeats are checked inside: `(a+)++` and
`(?>a+)+` are accepted, but `(?:(?:a+)+b)++` and `(?>(a+)+b)` are rejected. Only the possessive
repeat node's own body-start checks are exempt; an atomic group shields its inner repeat from
being treated as a leading ambiguous repeat by an outside repeat.

This best-effort check is not a proof of bounded matching time. It does not detect a repeated
body whose first element overlaps a later repeat, such as `(?:[a-z][a-z0-9]*)+` and `(aa*)+`,
or bounded optional repetition such as `(a?){25}a{25}`. These still take exponential time.
Polynomial patterns remain possible too: four unbounded repeats in `a*a*a*a*b` are accepted,
while five in `a*a*a*a*a*b` are rejected. The 255-byte name limit does not bound elapsed time.
Known false positives are `(?:[a-z]+_)*[a-z]+`, `(?:\d+\.)*\d+` and `(?:foo|bar|baz)+`;
rewrite them as `[a-z]+(?:_[a-z]+)*`, `\d+(?:\.\d+)*` and `(?:foo|ba[rz])+`, respectively.
A crafted ruleset can still make a command slow. These limits are also described in
docs/design.md; other ways to make a command hang remain in scope.

Out of scope:

- Adapters are Python packages that the user installed. They run as normal Python code, so a
  malicious installed adapter is a supply-chain problem, not a flaw in this tool. Note that
  `python -m pipeline_init` run inside an untrusted folder can import adapters from distributions
  in the current directory; this is a property of `python -m` and is documented in the README.
- Findings that need write access to the user's own Python environment or to the project files
  the user already controls.
