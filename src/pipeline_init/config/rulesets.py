"""Load naming rulesets from TOML with source locations for validation errors."""

import re
import tomllib
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path

from pipeline_init.config.names import NameRule, NameRuleError
from pipeline_init.config.project import ConfigWarning, ProjectConfig
from pipeline_init.config.templates import TemplateError, parse_template
from pipeline_init.config.tokens import (
    MAX_PATH_BYTES,
    MAX_SEGMENT_BYTES,
    Token,
    TokenKind,
    unsafe_path_reason,
)
from pipeline_init.errors import PipelineInitError
from pipeline_init.frozen import FrozenDict
from pipeline_init.messages import msg

BUNDLED_RULESETS: tuple[str, ...] = ("game-ue", "generic")
MAX_GLOB_LENGTH = 1024
MAX_RULESET_BYTES = 65536
MAX_TOKENS = 64
MAX_TEMPLATES = 64
MAX_EXCLUDES = 256
MAX_FOLDERS = 512
_FOLDER_PATTERN = re.compile(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*")


class RulesetError(PipelineInitError):
    """Invalid naming ruleset."""


# A compiled glob is one entry per segment; None stands for "**" (zero or more segments).
_Glob = tuple[str | None, ...]


@dataclass(frozen=True)
class Ruleset:
    """Hold naming tokens, read-only templates, and project folders."""

    name: str
    version: str
    tokens: tuple[Token, ...]
    templates: Mapping[str, NameRule]
    folders: tuple[str, ...] = ()
    placement: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    exclude: tuple[str, ...] = ()
    _exclude_patterns: tuple[_Glob, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "tokens", tuple(self.tokens))
        object.__setattr__(self, "templates", FrozenDict(self.templates))
        object.__setattr__(self, "folders", tuple(self.folders))
        object.__setattr__(self, "exclude", tuple(self.exclude))
        object.__setattr__(
            self, "_exclude_patterns", tuple(_compile_exclude(pattern) for pattern in self.exclude)
        )
        object.__setattr__(
            self,
            "placement",
            FrozenDict({key: tuple(value) for key, value in self.placement.items()}),
        )

    def tree_exclusion(self) -> "TreeExclusion":
        """Start incremental tree exclusion; call child once per name and prune on True."""
        return TreeExclusion(
            tuple(
                (pattern, _glob_expand(pattern, frozenset({0})))
                for pattern in self._exclude_patterns
            )
        )

    def is_excluded_tree(self, path: str) -> bool:
        """Return True if the path or one of its parent folders matches an exclusion pattern."""
        parts = _glob_path_parts(path, leading_only=True)
        if parts is None:
            return False
        return any(
            _glob_matches(pattern, parts, any_prefix=True) for pattern in self._exclude_patterns
        )

    def is_excluded(self, path: str) -> bool:
        """Return True if any pattern matches a project-relative POSIX file or folder path."""
        parts = _glob_path_parts(path)
        if parts is None:
            return False
        return any(_glob_matches(pattern, parts) for pattern in self._exclude_patterns)

    def allowed_extensions(self, folder: str) -> tuple[str, ...] | None:
        """Return the extensions allowed in a project-relative POSIX folder, or None if free.

        The rule for the deepest matching folder applies to that folder and its subfolders.
        """
        while folder:
            extensions = self.placement.get(folder)
            if extensions is not None:
                return extensions
            folder = folder.rpartition("/")[0]
        return None


def _compile_exclude(pattern: str, *, anchored: bool = False) -> _Glob:
    """Split a pattern into segment matchers.

    A pattern without "/" matches at any depth, unless it is anchored to the project root.
    """
    segments = pattern.split("/") if anchored or "/" in pattern else ["**", pattern]
    compiled: list[str | None] = []
    for segment in segments:
        if segment == "**":
            # Repeated "**" adds nothing, so keep one.
            if not compiled or compiled[-1] is not None:
                compiled.append(None)
        else:
            characters: list[str] = []
            for character in segment:
                if character != "*" or not characters or characters[-1] != "*":
                    characters.append(character)
            compiled.append("".join(characters))
    return tuple(compiled)


def _segment_matches(pattern: str, text: str) -> bool:
    """Match a slash-free segment iteratively, remembering only the most recent star."""
    if "?" not in pattern:
        # Common shapes (a literal, or one star) need no scan.
        stars = pattern.count("*")
        if stars == 0:
            return pattern == text
        if stars == 1:
            head, _, tail = pattern.partition("*")
            return (
                len(text) >= len(head) + len(tail) and text.startswith(head) and text.endswith(tail)
            )
    pattern_index = 0
    text_index = 0
    star_index = -1
    star_end = 0
    while text_index < len(text):
        if pattern_index < len(pattern) and pattern[pattern_index] == "*":
            star_index = pattern_index
            star_end = text_index
            pattern_index += 1
        elif pattern_index < len(pattern) and pattern[pattern_index] in {"?", text[text_index]}:
            pattern_index += 1
            text_index += 1
        elif star_index != -1:
            star_end += 1
            text_index = star_end
            pattern_index = star_index + 1
        else:
            return False
    while pattern_index < len(pattern) and pattern[pattern_index] == "*":
        pattern_index += 1
    return pattern_index == len(pattern)


def compile_glob(pattern: str) -> _Glob:
    """Compile a validated glob anchored to the project root, so "a.blend" is not "x/a.blend"."""
    return _compile_exclude(pattern, anchored=True)


def glob_matches(pattern: _Glob, path: str) -> bool:
    """Match an entire POSIX path using the exclusion glob syntax."""
    parts = _glob_path_parts(path)
    if parts is None:
        return False
    return _glob_matches(pattern, parts)


def _utf8_size(text: str) -> int:
    """Count the bytes of a name like os.fsencode, tolerating lone surrogates."""
    try:
        return len(text.encode("utf-8", errors="surrogateescape"))
    except UnicodeEncodeError:
        return len(text.encode("utf-8", errors="surrogatepass"))


def _glob_path_parts(path: str, *, leading_only: bool = False) -> list[str] | None:
    """Return bounded path segments, optionally keeping the valid leading run."""
    if leading_only:
        # A character is at least one byte, so a longer tail cannot change the leading run.
        path = path[: MAX_PATH_BYTES + 1]
    elif len(path) > MAX_PATH_BYTES:
        return None
    parts: list[str] = []
    total = 0
    for index, part in enumerate(path.split("/")):
        size = _utf8_size(part)
        total += size + (index > 0)
        if size > MAX_SEGMENT_BYTES or total > MAX_PATH_BYTES:
            return parts if leading_only and parts else None
        parts.append(part)
    return parts


def _glob_expand(glob: _Glob, states: frozenset[int]) -> frozenset[int]:
    """Include states reachable by matching zero segments with double stars."""
    result = set(states)
    for state in states:
        while state < len(glob) and glob[state] is None:
            state += 1
            result.add(state)
    return frozenset(result)


def _glob_step(glob: _Glob, states: frozenset[int], part: str) -> frozenset[int]:
    """Advance expanded pattern states by exactly one path segment."""
    following: set[int] = set()
    for state in states:
        if state < len(glob):
            matcher = glob[state]
            if matcher is None:
                following.add(state)
            elif _segment_matches(matcher, part):
                following.add(state + 1)
    return _glob_expand(glob, frozenset(following))


def _glob_matches(glob: _Glob, parts: list[str], *, any_prefix: bool = False) -> bool:
    """Walk path segments, optionally accepting a match at any parent prefix."""
    states = _glob_expand(glob, frozenset({0}))
    for part in parts:
        states = _glob_step(glob, states, part)
        if any_prefix and len(glob) in states:
            return True
        if not states:
            return False
    return len(glob) in states


@dataclass(frozen=True)
class TreeExclusion:
    """Carry immutable exclusion states for a directory whose ancestors were not excluded."""

    _patterns: tuple[tuple[_Glob, frozenset[int]], ...]
    _depth: int = 0
    _total: int = 0

    def child(self, name: str) -> tuple[bool, "TreeExclusion"]:
        """Consume one directory name, returning whether to prune and its traversal state."""
        if not self._patterns:
            return False, self
        size = _utf8_size(name)
        total = self._total + size + (self._depth > 0)
        if size > MAX_SEGMENT_BYTES or total > MAX_PATH_BYTES:
            # The leading run ends here; nothing below can be excluded by a parent match.
            return False, TreeExclusion(())
        patterns = tuple(
            (pattern, _glob_step(pattern, states, name)) for pattern, states in self._patterns
        )
        excluded = any(len(pattern) in states for pattern, states in patterns)
        live = tuple((pattern, states) for pattern, states in patterns if states)
        return excluded, TreeExclusion(live, self._depth + 1, total)


def glob_validation_reason(pattern: str) -> str | None:
    """Return the validation error for a project-relative exclusion glob, if any."""
    if len(pattern) > MAX_GLOB_LENGTH:
        return msg("ruleset.glob_length", max_length=MAX_GLOB_LENGTH)
    segments = pattern.split("/")
    reason = None
    if not pattern:
        reason = msg("ruleset.empty_pattern")
    elif pattern.startswith("/"):
        reason = msg("ruleset.leading_slash")
    elif "\\" in pattern:
        reason = msg("ruleset.backslash")
    elif "" in segments:
        reason = msg("ruleset.empty_segment")
    elif any(segment in {".", ".."} for segment in segments):
        reason = msg("ruleset.relative_segments")
    elif any("**" in segment and segment != "**" for segment in segments):
        reason = msg("ruleset.whole_segment")
    return reason


def _read_exclude(data: object, source: str) -> tuple[str, ...]:
    if isinstance(data, list) and len(data) > MAX_EXCLUDES:
        raise RulesetError(source, "exclude", msg("ruleset.excludes_limit", maximum=MAX_EXCLUDES))
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        raise RulesetError(source, "exclude", msg("ruleset.array_strings"))
    seen: set[str] = set()
    for index, pattern in enumerate(data):
        reason = glob_validation_reason(pattern)
        if reason is None and pattern in seen:
            reason = msg("ruleset.duplicate_pattern")
        if reason is not None:
            raise RulesetError(
                source, "exclude", msg("ruleset.exclude_reason", index=index, reason=reason)
            )
        seen.add(pattern)
    return tuple(data)


def _check_folder_case(folder: str, seen: dict[str, str], source: str, location: str) -> None:
    parts = folder.split("/")
    for length in range(1, len(parts) + 1):
        prefix = "/".join(parts[:length])
        previous = seen.get(prefix.casefold())
        if previous is not None and previous != prefix:
            raise RulesetError(
                source,
                location,
                msg("ruleset.folder_case", previous=repr(previous), prefix=repr(prefix)),
            )
        seen[prefix.casefold()] = prefix


def _validate_folder(folder: str, source: str, location: str) -> None:
    reason = unsafe_path_reason(folder)
    if reason is not None:
        raise RulesetError(
            source, location, msg("ruleset.folder_reason", folder=repr(folder), reason=reason)
        )
    if _FOLDER_PATTERN.fullmatch(folder) is None:
        raise RulesetError(source, location, msg("ruleset.invalid_folder", folder=repr(folder)))


def _read_layout(data: object, source: str) -> tuple[str, ...]:
    if not isinstance(data, dict):
        raise RulesetError(source, "layout", msg("ruleset.expected_table"))
    for key in data:
        if key != "folders":
            raise RulesetError(source, f"layout.{key}", msg("ruleset.unknown_key"))
    folders = data.get("folders")
    if isinstance(folders, list) and len(folders) > MAX_FOLDERS:
        raise RulesetError(
            source, "layout.folders", msg("ruleset.folders_limit", maximum=MAX_FOLDERS)
        )
    if not isinstance(folders, list) or not all(isinstance(item, str) for item in folders):
        raise RulesetError(source, "layout.folders", msg("ruleset.array_strings"))
    seen: dict[str, str] = {}
    seen_folders: set[str] = set()
    for folder in folders:
        _validate_folder(folder, source, "layout.folders")
        if folder in seen_folders:
            raise RulesetError(
                source, "layout.folders", msg("ruleset.duplicate_folder", folder=repr(folder))
            )
        seen_folders.add(folder)
        _check_folder_case(folder, seen, source, "layout.folders")
    return tuple(folders)


def _read_placement(data: object, source: str) -> dict[str, tuple[str, ...]]:
    if not isinstance(data, dict):
        raise RulesetError(source, "placement", msg("ruleset.expected_table"))
    if len(data) > MAX_FOLDERS:
        raise RulesetError(source, "placement", msg("ruleset.folders_limit", maximum=MAX_FOLDERS))
    placement: dict[str, tuple[str, ...]] = {}
    seen: dict[str, str] = {}
    for folder, extensions in data.items():
        location = f"placement.{folder}"
        _validate_folder(folder, source, location)
        _check_folder_case(folder, seen, source, location)
        if not isinstance(extensions, list) or not extensions:
            raise RulesetError(source, location, msg("ruleset.nonempty_extensions"))
        if not all(isinstance(ext, str) and re.fullmatch(r"[a-z0-9]+", ext) for ext in extensions):
            raise RulesetError(source, location, msg("ruleset.extension_pattern"))
        if len(set(extensions)) != len(extensions):
            raise RulesetError(source, location, msg("ruleset.duplicate_extension"))
        placement[folder] = tuple(extensions)
    return placement


def _read_ruleset(data: object, source: str) -> tuple[str, str]:
    if not isinstance(data, dict):
        raise RulesetError(source, "ruleset", msg("ruleset.expected_table"))
    name = data.get("name")
    if not isinstance(name, str):
        raise RulesetError(source, "ruleset.name", msg("ruleset.expected_string"))
    version = data.get("version")
    if (
        not isinstance(version, str)
        or re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,9}){2}", version) is None
    ):
        raise RulesetError(source, "ruleset.version", msg("ruleset.semantic_version"))
    return name, version


def _build_token(name: str, data: object, source: str) -> Token:
    location = f"tokens.{name}"
    if not isinstance(data, dict):
        raise RulesetError(source, location, msg("ruleset.expected_table"))
    for key in data:
        if key not in {"kind", "pattern", "values", "width", "overflow"}:
            raise RulesetError(source, f"{location}.{key}", msg("ruleset.unknown_key"))
    value = data.get("kind")
    try:
        kind = TokenKind(value)
    except ValueError as error:
        raise RulesetError(
            source, f"{location}.kind", msg("ruleset.invalid_kind", value=repr(value))
        ) from error
    if "overflow" in data and kind is not TokenKind.VERSION:
        raise RulesetError(source, f"{location}.overflow", msg("ruleset.version_only"))
    overflow = data.get("overflow", "grow")
    if not isinstance(overflow, str) or overflow not in ("grow", "fail"):
        raise RulesetError(source, f"{location}.overflow", msg("ruleset.overflow_policy"))
    pattern = data.get("pattern")
    if pattern is not None and not isinstance(pattern, str):
        raise RulesetError(source, f"{location}.pattern", msg("ruleset.expected_string"))
    values = data.get("values", [])
    if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
        raise RulesetError(source, f"{location}.values", msg("ruleset.array_strings"))
    width = data.get("width")
    if width is not None and (isinstance(width, bool) or not isinstance(width, int)):
        raise RulesetError(source, f"{location}.width", msg("ruleset.integer"))
    try:
        return Token(
            name, kind, pattern=pattern, values=tuple(values), width=width, overflow=overflow
        )
    except ValueError as error:
        raise RulesetError(
            source, location, msg("ruleset.token_error", detail=error.args[0])
        ) from error


def _build_templates(data: object, tokens: tuple[Token, ...], source: str) -> dict[str, NameRule]:
    if not isinstance(data, dict):
        raise RulesetError(source, "templates", msg("ruleset.expected_table"))
    if len(data) > MAX_TEMPLATES:
        raise RulesetError(
            source, "templates", msg("ruleset.templates_limit", maximum=MAX_TEMPLATES)
        )
    templates: dict[str, NameRule] = {}
    for name, value in data.items():
        location = f"templates.{name}"
        if not isinstance(value, str):
            raise RulesetError(source, location, msg("ruleset.expected_string"))
        try:
            templates[name] = NameRule.build(parse_template(value), tokens)
        except (TemplateError, NameRuleError) as error:
            raise RulesetError(
                source, location, msg("ruleset.template_error", detail=error.args[0])
            ) from error
    return templates


def parse_ruleset(text: str, source: str = "<string>") -> Ruleset:
    if len(text.encode("utf-8")) > MAX_RULESET_BYTES:
        raise RulesetError(source, "ruleset", msg("ruleset.bytes_limit", maximum=MAX_RULESET_BYTES))
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise RulesetError(source, "syntax", str(error)) from error
    name, version = _read_ruleset(data.get("ruleset"), source)
    token_data = data.get("tokens")
    if not isinstance(token_data, dict):
        raise RulesetError(source, "tokens", msg("ruleset.expected_table"))
    if len(token_data) > MAX_TOKENS:
        raise RulesetError(source, "tokens", msg("ruleset.tokens_limit", maximum=MAX_TOKENS))
    tokens = tuple(_build_token(key, value, source) for key, value in token_data.items())
    templates = _build_templates(data.get("templates"), tokens, source)
    # [layout] is optional, so rulesets written before folders existed still load.
    folders = _read_layout(data["layout"], source) if "layout" in data else ()
    placement = _read_placement(data["placement"], source) if "placement" in data else {}
    exclude = _read_exclude(data.get("exclude", []), source)
    return Ruleset(name, version, tokens, templates, folders, placement, exclude)


def load_ruleset(path: Path) -> Ruleset:
    try:
        with path.open("rb") as stream:
            content = stream.read(MAX_RULESET_BYTES + 1)
    except (OSError, ValueError) as error:
        raise RulesetError(str(path), "file", str(error)) from error
    if len(content) > MAX_RULESET_BYTES:
        raise RulesetError(str(path), "file", msg("ruleset.bytes_limit", maximum=MAX_RULESET_BYTES))
    try:
        text = content.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError as error:
        raise RulesetError(str(path), "file", str(error)) from error
    return parse_ruleset(text, str(path))


def load_bundled_ruleset(name: str) -> Ruleset:
    """Load a ruleset bundled with the package."""
    if name not in BUNDLED_RULESETS:
        available = ", ".join(BUNDLED_RULESETS)
        raise RulesetError(name, "ruleset", msg("ruleset.unknown_bundled", available=available))
    text = (files("pipeline_init") / "rulesets" / f"{name}.toml").read_text(encoding="utf-8")
    return parse_ruleset(text, f"bundled:{name}")


def is_ruleset_path(value: str) -> bool:
    """Identify file paths rather than bundled names."""
    return value.endswith(".toml") or "/" in value or "\\" in value


def resolve_ruleset(value: str) -> Ruleset:
    """Load a ruleset by bundled name or file path."""
    if is_ruleset_path(value):
        return load_ruleset(Path(value))
    return load_bundled_ruleset(value)


def resolve_project_ruleset(value: str | None, project: ProjectConfig, config: str) -> Ruleset:
    """Resolve a project's ruleset and check its recorded name and version."""
    recorded = project.ruleset
    ruleset_file = project.ruleset_file
    from_file = value is None and ruleset_file is not None
    if value is None and ruleset_file is not None:
        value = str((Path(config).parent / ruleset_file).absolute())
    if value is None and recorded not in BUNDLED_RULESETS:
        raise RulesetError(
            config,
            "project.ruleset",
            msg("ruleset.not_bundled", recorded=repr(recorded)),
        )
    ruleset_value = value if value is not None else recorded
    try:
        resolved = resolve_ruleset(ruleset_value)
    except RulesetError as error:
        # Point at pipeline.toml when the path came from it, so users know what to fix.
        if from_file and error.location == "file":
            raise RulesetError(
                config,
                "project.ruleset_file",
                msg("ruleset.file_error", ruleset_file=repr(ruleset_file), reason=error.reason),
            ) from error
        raise
    if resolved.name != recorded:
        raise RulesetError(
            ruleset_value,
            "ruleset",
            msg("ruleset.ruleset_mismatch", name=repr(resolved.name), recorded=repr(recorded)),
        )
    recorded_version = tuple(map(int, project.ruleset_version.split(".")))
    loaded_version = tuple(map(int, resolved.version.split(".")))
    reason = msg(
        "ruleset.recorded_version",
        ruleset_version=project.ruleset_version,
        version=resolved.version,
    )
    if recorded_version[0] != loaded_version[0]:
        raise RulesetError(
            config, "project.ruleset_version", msg("ruleset.update_project", reason=reason)
        )
    if recorded_version != loaded_version:
        warnings.warn(f"{config}: project.ruleset_version: {reason}", ConfigWarning, stacklevel=3)
    return resolved
