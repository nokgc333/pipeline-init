"""Keep English message values and render Japanese only at presentation boundaries."""

import sys
from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal

Language = Literal["en", "ja"]
_WINDOWS_LOCALE_NAME_MAX_LENGTH = 85

CATALOG: dict[str, dict[str, str]] = {
    "check.join": {"en": "{left}; {right}", "ja": "{left}、{right}"},
    "check.backslash": {"en": "Name contains a backslash", "ja": "名前にバックスラッシュを含む"},
    "check.more": {"en": "{shown} and {count} more", "ja": "{shown}、ほか {count} 件"},
    "check.case": {
        "en": "Names differ only in case: {names}",
        "ja": "大文字・小文字だけが異なる名前: {names}",
    },
    "check.length": {
        "en": "Path length {length} exceeds {limit} characters",
        "ja": "パス長 {length} が上限 {limit} 文字を超過",
    },
    "check.character": {
        "en": "Segment {segment} contains disallowed character {character}",
        "ja": "要素 {segment} に使用できない文字 {character}",
    },
    "check.extension": {
        "en": "Extension '{extension}' is not allowed in {folder} (allowed: {allowed})",
        "ja": "{folder} では拡張子 '{extension}' を使用不可 (使用可能: {allowed})",
    },
    "check.name": {
        "en": "File name does not match the template {template}: {reason}",
        "ja": "ファイル名がテンプレート {template} と不一致: {reason}",
    },
    "check.baselined": {"en": " [baselined]", "ja": " [ベースライン登録済み]"},
    "check.suggestion": {"en": "  suggestion: {path}", "ja": "  修正候補: {path}"},
    "check.summary": {"en": "{errors} errors", "ja": "{errors} 件のエラー"},
    "check.warnings": {"en": ", {warnings} warnings", "ja": "、{warnings} 件の警告"},
    "check.baseline_count": {
        "en": ", {count} baselined",
        "ja": "、{count} 件がベースライン登録済み",
    },
    "check.no_problems": {"en": "No problems found", "ja": "問題は見つかりませんでした"},
    "check.written_baseline": {
        "en": "Wrote baseline with {count} entries",
        "ja": "{count} 件のベースラインを書き込み",
    },
    "baseline.stale": {
        "en": "Baseline entry for {rule} no longer matches; run --write-baseline to remove it",
        "ja": "{rule} のベースライン登録に該当なし。--write-baseline で削除",
    },
    "exceptions.incomplete": {
        "en": "Exception {index} for {path} ({rule}) needs a non-empty reason and approver",
        "ja": "{path} ({rule}) の例外 {index} に空でない reason と approver が必要",
    },
    "exceptions.unused": {
        "en": "Exception {index} for {path} ({rule}) matches no finding",
        "ja": "{path} ({rule}) の例外 {index} に該当する検出結果なし",
    },
    "doctor.no_problems": {"en": "No problems found", "ja": "問題は見つかりませんでした"},
    "doctor.summary": {
        "en": "{errors} errors, {warnings} warnings",
        "ja": "{errors} 件のエラー、{warnings} 件の警告",
    },
    "doctor.missing_folder": {
        "en": "missing folder; run pipeline-init init --add-missing",
        "ja": "フォルダが不足。pipeline-init init --add-missing で追加",
    },
    "doctor.not_directory": {
        "en": "exists but is not a directory",
        "ja": "既存のパスがディレクトリ以外",
    },
    "doctor.incomplete": {
        "en": "Exception for {path} needs a non-empty reason and approver",
        "ja": "{path} の例外に空でない reason と approver が必要",
    },
    "doctor.expired": {
        "en": "Exception for {path} expired on {date}",
        "ja": "{path} の例外は {date} に期限切れ",
    },
    "doctor.baseline_missing": {
        "en": "path no longer exists (rule {rule})",
        "ja": "パスが存在しない (ルール {rule})",
    },
    "doctor.no_adapter": {"en": "no registered adapter", "ja": "登録済みアダプターなし"},
    "doctor.symlink": {"en": "is a symlink", "ja": "シンボリックリンク"},
    "doctor.escape": {
        "en": "resolves outside the project root",
        "ja": "解決先がプロジェクトルートの外",
    },
    "doctor.missing_output": {
        "en": "missing adapter output; run pipeline-init init --add-missing",
        "ja": "アダプター出力が不足。pipeline-init init --add-missing で追加",
    },
    "doctor.not_file": {
        "en": "exists but is not a regular file",
        "ja": "既存のパスが通常ファイル以外",
    },
    "doctor.refuse": {
        "en": "{reason}; init --add-missing would refuse",
        "ja": "{reason}。init --add-missing は拒否",
    },
    "doctor.no_config": {
        "en": "no pipeline.toml found from {path} upward",
        "ja": "{path} とその親に pipeline.toml が見つからない",
    },
    "doctor.version": {
        "en": "recorded version {recorded} differs from loaded version {loaded}",
        "ja": "記録された版 {recorded} と読み込んだ版 {loaded} が不一致",
    },
    "init.folder_conflict": {
        "en": "exists and is not a directory; nothing was written",
        "ja": "既存のパスがディレクトリ以外。書き込みなし",
    },
    "init.escape": {
        "en": "resolves outside the project; nothing was written",
        "ja": "解決先がプロジェクト外。書き込みなし",
    },
    "init.case_conflict": {
        "en": (
            "conflicts with '{path}' "
            "(differs only by case or Unicode normalization); nothing was written"
        ),
        "ja": "'{path}' と競合 (大文字・小文字または Unicode 正規化だけの違い)。書き込みなし",
    },
    "init.file_conflict": {
        "en": "already exists or conflicts with planned paths; nothing was written",
        "ja": "既存または作成予定のパスと競合。書き込みなし",
    },
    "init.missing_config": {
        "en": "not found; run init without --add-missing",
        "ja": "設定が見つからない。--add-missing を付けずに init を実行",
    },
    "init.utf8": {"en": "must be encodable as UTF-8", "ja": "UTF-8 で表現可能な文字列が必要"},
    "init.not_directory": {"en": "not a directory", "ja": "ディレクトリではない"},
    "init.exists": {
        "en": "already exists; nothing was written",
        "ja": "既存のパスと競合。書き込みなし",
    },
    "init.created": {"en": "created {path}", "ja": "作成: {path}"},
    "init.would_create": {"en": "would create {path}", "ja": "作成予定: {path}"},
    "init.nothing": {"en": "nothing to add", "ja": "追加する項目なし"},
    "bump.outside": {
        "en": "path is outside the project root",
        "ja": "パスがプロジェクトルートの外",
    },
    "bump.escape": {
        "en": "path or parent resolves outside the project root",
        "ja": "パスまたは親の解決先がプロジェクトルートの外",
    },
    "bump.source": {
        "en": "source must be an existing regular file, not a symlink",
        "ja": "コピー元には既存の通常ファイルが必要。シンボリックリンクは使用不可",
    },
    "bump.overflow": {"en": "version overflow", "ja": "版番号が上限を超過"},
    "bump.exists": {"en": "already exists", "ja": "既存のパスと競合"},
    "bump.no_template": {
        "en": "file template is not defined",
        "ja": "ファイル名テンプレートが未定義",
    },
    "bump.no_version": {
        "en": "file template has no version token",
        "ja": "ファイル名テンプレートに version トークンなし",
    },
    "bump.created": {"en": "Created: {path}", "ja": "作成: {path}"},
    "bump.next": {"en": "Next: {path}", "ja": "次の版: {path}"},
    "schema.wrote": {"en": "Wrote {path}", "ja": "書き込み: {path}"},
    "cli.internal": {
        "en": "unexpected internal error (run again with --debug for details)",
        "ja": "予期しない内部エラー (詳細は --debug を付けて再実行)",
    },
    "cli.one_path": {"en": "exactly one PATH is required", "ja": "PATH は 1 つだけ指定が必要"},
    "cli.one_input": {
        "en": "exactly one input source is required: PATH..., --stdin, or --all",
        "ja": "入力元は PATH...、--stdin、--all のいずれか 1 つを指定",
    },
    "cli.baseline_all": {
        "en": "--write-baseline requires --all",
        "ja": "--write-baseline には --all が必要",
    },
    "cli.nul_stdin": {"en": "-z is only valid with --stdin", "ja": "-z は --stdin と併用が必要"},
    "cli.add_missing": {
        "en": "--name and --dcc cannot be used with --add-missing",
        "ja": "--add-missing と --name、--dcc は併用不可",
    },
    "cli.required": {
        "en": "the following arguments are required: {options}",
        "ja": "次の引数が必要: {options}",
    },
    "cli.dcc": {
        "en": "argument --dcc: invalid choice: {dcc} (choose from {choices})",
        "ja": "引数 --dcc: 無効な選択: {dcc} (選択肢: {choices})",
    },
    "cli.path_nul": {
        "en": "{path}: NUL bytes are not allowed in paths",
        "ja": "{path}: パスに NUL バイトは使用不可",
    },
    "cli.path_directory": {
        "en": "{path}: pass files, not directories",
        "ja": "{path}: ディレクトリではなくファイルを指定",
    },
    "cli.path_outside": {
        "en": "{path}: path is outside the project root",
        "ja": "{path}: パスがプロジェクトルートの外",
    },
    "cli.path_backslash": {
        "en": "{path}: backslashes are not supported in file paths",
        "ja": "{path}: ファイルパスにバックスラッシュは使用不可",
    },
}


class Msg(str):
    """Carry an English string with its catalog key and string parameters."""

    key: str
    params: Mapping[str, str]
    _nested: Mapping[str, "Msg"]

    def __new__(cls, key: str, **params: object) -> "Msg":
        converted = {name: str(value) for name, value in params.items()}
        instance = super().__new__(cls, CATALOG[key]["en"].format(**converted))
        instance.key = key
        instance.params = MappingProxyType(converted)
        instance._nested = {name: value for name, value in params.items() if isinstance(value, Msg)}
        return instance

    def __getnewargs_ex__(self) -> tuple[tuple[str], dict[str, str]]:
        """Reconstruct message metadata when copying or serializing Python objects."""
        return (self.key,), {**self.params, **self._nested}

    def __getstate__(self) -> None:
        """Use constructor arguments as the complete message state."""
        return None


def msg(key: str, **params: object) -> Msg:
    """Build an English message without interpreting parameter values as templates."""
    return Msg(key, **params)


def render(text: str, language: Language) -> str:
    """Translate a known message, preserving plain strings and unknown keys."""
    if not isinstance(text, Msg) or language == "en" or text.key not in CATALOG:
        return str(text)
    params = dict(text.params)
    params.update({name: render(value, language) for name, value in text._nested.items()})
    return CATALOG[text.key]["ja"].format(**params)


def _windows_locale() -> str | None:
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(_WINDOWS_LOCALE_NAME_MAX_LENGTH)
        if ctypes.__dict__["windll"].kernel32.GetUserDefaultLocaleName(buffer, len(buffer)):
            return buffer.value
    except Exception:
        return None
    return None


def resolve_language(environ: Mapping[str, str], platform: str = sys.platform) -> Language:
    """Select an explicit language, POSIX locale, Windows user locale, or English."""
    override = environ.get("PIPELINE_INIT_LANG", "")
    if override:
        code = override.lower().replace("-", "_").split(".", 1)[0].split("_", 1)[0]
        return "ja" if code == "ja" else "en"
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = environ.get(name, "")
        if value:
            return "ja" if value.lower().startswith("ja") else "en"
    if platform == "win32":
        return "ja" if (_windows_locale() or "").lower().startswith("ja") else "en"
    return "en"
