"""Keep English message values and render Japanese only at presentation boundaries."""

import sys
from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal

Language = Literal["en", "ja"]

CATALOG: dict[str, dict[str, str]] = {
    "check.join": {"en": "{left}; {right}", "ja": "{left}; {right}"},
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
    "check.name_shape": {
        "en": "File name does not match the template {template}",
        "ja": "ファイル名がテンプレート {template} と不一致",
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
        "ja": "既存のパスがフォルダ以外",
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
        "ja": "既存のパスがフォルダ以外。書き込みなし",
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
    "init.not_directory": {"en": "not a directory", "ja": "フォルダではない"},
    "init.exists": {
        "en": "already exists; nothing was written",
        "ja": "同名のパスが既に存在。書き込みなし",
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
    "bump.exists": {"en": "already exists", "ja": "同名のパスが既に存在"},
    "bump.no_template": {
        "en": "file template is not defined",
        "ja": "ファイル名テンプレートが未定義",
    },
    "bump.no_version": {
        "en": "file template has no version token",
        "ja": "ファイル名テンプレートに 版トークンなし",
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
        "ja": "--add-missing では --name と --dcc を併用不可",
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
        "ja": "{path}: フォルダではなくファイルを指定",
    },
    "cli.path_outside": {
        "en": "{path}: path is outside the project root",
        "ja": "{path}: パスがプロジェクトルートの外",
    },
    "cli.path_backslash": {
        "en": "{path}: backslashes are not supported in file paths",
        "ja": "{path}: ファイルパスにバックスラッシュは使用不可",
    },
    "api.undefined_template": {
        "en": "not defined; available: {names}",
        "ja": "テンプレートが未定義。使用可能: {names}",
    },
    "api.unknown_dcc": {"en": "unknown DCC; known: {known}", "ja": "不明な DCC。使用可能: {known}"},
    "baseline_config.baseline_format": {"en": "expected {format}", "ja": "{format} が必要"},
    "baseline_config.baseline_version": {
        "en": "expected a supported N.M version (major 1)",
        "ja": "対応する N.M 形式の版が必要 (メジャー版 1)",
    },
    "baseline_config.duplicate_pair": {
        "en": "duplicate path/rule_id pair",
        "ja": "path/rule_id の組が重複",
    },
    "baseline_config.expected_string": {"en": "expected string", "ja": "文字列が必要"},
    "baseline_config.links_forbidden": {
        "en": "links and paths outside root are forbidden",
        "ja": "リンクとルート外のパスは使用不可",
    },
    "baseline_config.list_objects": {
        "en": "expected list of objects",
        "ja": "オブジェクトのリストが必要",
    },
    "baseline_config.not_baselinable": {
        "en": "rule cannot be baselined",
        "ja": "このルールはベースラインに登録不可",
    },
    "baseline_config.object": {"en": "expected object", "ja": "オブジェクトが必要"},
    "baseline_config.pipeline_folder": {
        "en": "the .pipeline entry is not a folder",
        "ja": ".pipeline がフォルダ以外",
    },
    "baseline_config.relative_posix": {
        "en": "expected project-relative POSIX path",
        "ja": "プロジェクト相対の POSIX パスが必要",
    },
    "baseline_config.unknown_key": {"en": "unknown key", "ja": "不明なキー"},
    "bump.invalid_reason": {"en": "{reason}", "ja": "作成先: {reason}"},
    "bump.name_error": {"en": "{reason}", "ja": "版の繰り上げ不可: {reason}"},
    "check.missing_template": {"en": "missing file template", "ja": "ファイル名テンプレートが不足"},
    "config.expected_boolean": {"en": "expected boolean", "ja": "真偽値が必要"},
    "config.expected_table": {"en": "expected table", "ja": "テーブルが必要"},
    "config.newer_minor": {
        "en": "{source}: newer minor version {version}; unknown fields are ignored",
        "ja": "{source}: 新しいマイナー版 {version}。不明なフィールドは無視",
    },
    "config.nonempty_string": {"en": "expected non-empty string", "ja": "空でない文字列が必要"},
    "config.not_found": {
        "en": "not found in this directory or any parent",
        "ja": "このフォルダと親フォルダに設定が見つからない",
    },
    "config.schema_version": {
        "en": "expected MAJOR.MINOR (at most 9 digits per number)",
        "ja": "MAJOR.MINOR 形式が必要 (各数値は最大 9 桁)",
    },
    "config.semantic_version": {
        "en": "expected semantic version (at most 9 digits per number)",
        "ja": "版が必要 (MAJOR.MINOR.PATCH 形式、各数値は最大 9 桁)",
    },
    "config.unsupported_major": {
        "en": "unsupported major version {version} (supported: {value}.x)",
        "ja": "未対応のメジャー版 {version} (対応: {value}.x)",
    },
    "exceptions_config.array_tables": {
        "en": "expected array of tables",
        "ja": "テーブルの配列が必要",
    },
    "exceptions_config.expected_string": {"en": "expected string", "ja": "文字列が必要"},
    "exceptions_config.invalid_reason": {"en": "{reason}", "ja": "例外パターンが無効: {reason}"},
    "exceptions_config.local_date": {
        "en": "expected TOML local date",
        "ja": "TOML のローカル日付が必要",
    },
    "exceptions_config.unknown_key": {"en": "unknown key", "ja": "不明なキー"},
    "exceptions_config.unknown_rule": {"en": "unknown rule ID", "ja": "不明なルール ID"},
    "names.ambiguous_values": {
        "en": "ambiguous values: {name} splits into different values",
        "ja": "値が曖昧: {name} は異なる値に分割される",
    },
    "names.duplicate_token": {"en": "duplicate token: {name}", "ja": "トークンが重複: {name}"},
    "names.invalid_name": {
        "en": "invalid name: {name} ({reason})",
        "ja": "無効な名前: {name} ({reason})",
    },
    "names.invalid_pattern": {"en": "invalid pattern: {detail}", "ja": "無効なパターン: {detail}"},
    "names.invalid_value": {
        "en": "invalid value: {name}: {value}",
        "ja": "無効な値: {name}: {value}",
    },
    "names.invalid_value_reason": {
        "en": "invalid value: {name}: {value} ({reason})",
        "ja": "無効な値: {name}: {value} ({reason})",
    },
    "names.missing_value": {"en": "missing value: {name}", "ja": "値が不足: {name}"},
    "names.name_mismatch": {
        "en": "{name}: does not match {source}",
        "ja": "{name}: テンプレート {source} と不一致",
    },
    "names.undefined_token": {"en": "undefined token: {name}", "ja": "未定義のトークン: {name}"},
    "names.unknown_value": {"en": "unknown value: {name}", "ja": "不明な値: {name}"},
    "registry.adapter_contract": {
        "en": "invalid adapter contract",
        "ja": "無効なアダプターのインターフェース",
    },
    "registry.adapter_exception": {
        "en": "{exception_type}: {detail}",
        "ja": "アダプターエラー {exception_type}: {detail}",
    },
    "registry.invalid_path": {
        "en": "invalid or duplicate path: {value}",
        "ja": "無効または重複するパス: {value}",
    },
    "registry.mapping": {"en": "expected Mapping: {value}", "ja": "Mapping が必要: {value}"},
    "registry.output_file": {
        "en": "expected OutputFile: {value}",
        "ja": "OutputFile が必要: {value}",
    },
    "registry.output_tuples": {
        "en": "expected tuples of folders and files",
        "ja": "フォルダとファイルのタプルが必要",
    },
    "registry.registered_twice": {
        "en": "registered more than once",
        "ja": "アダプターの登録が重複",
    },
    "registry.str_content": {
        "en": "expected str content: {value}",
        "ja": "内容には str が必要: {value}",
    },
    "registry.unknown_adapter": {
        "en": "unknown adapter; available: {value}",
        "ja": "不明なアダプター。使用可能: {value}",
    },
    "ruleset.file_error": {
        "en": "{ruleset_file}: {reason}",
        "ja": "ルールセットファイル {ruleset_file}: {reason}",
    },
    "ruleset.array_strings": {"en": "expected array of strings", "ja": "文字列の配列が必要"},
    "ruleset.backslash": {"en": "backslash is not allowed", "ja": "バックスラッシュは使用不可"},
    "ruleset.duplicate_extension": {"en": "duplicate extension", "ja": "拡張子が重複"},
    "ruleset.duplicate_folder": {
        "en": "duplicate folder: {folder}",
        "ja": "フォルダが重複: {folder}",
    },
    "ruleset.duplicate_pattern": {"en": "duplicate pattern", "ja": "パターンが重複"},
    "ruleset.empty_pattern": {"en": "empty pattern", "ja": "空のパターン"},
    "ruleset.empty_segment": {"en": "empty segment", "ja": "空の要素"},
    "ruleset.glob_length": {
        "en": "glob pattern must not exceed {max_length} characters",
        "ja": "glob パターンは {max_length} 文字以内で指定",
    },
    "ruleset.exclude_reason": {
        "en": "exclude[{index}]: {reason}",
        "ja": "除外パターン exclude[{index}]: {reason}",
    },
    "ruleset.bytes_limit": {
        "en": "ruleset must not exceed {maximum} bytes",
        "ja": "ルールセットは {maximum} バイト以内が必要",
    },
    "ruleset.tokens_limit": {
        "en": "tokens must not exceed {maximum} entries",
        "ja": "トークンは {maximum} 件以内が必要",
    },
    "ruleset.templates_limit": {
        "en": "templates must not exceed {maximum} entries",
        "ja": "テンプレートは {maximum} 件以内が必要",
    },
    "ruleset.excludes_limit": {
        "en": "exclude must not exceed {maximum} patterns",
        "ja": "除外パターンは {maximum} 件以内が必要",
    },
    "ruleset.folders_limit": {
        "en": "folders must not exceed {maximum} entries",
        "ja": "フォルダは {maximum} 件以内が必要",
    },
    "ruleset.placement_limit": {
        "en": "placement must not exceed {maximum} entries",
        "ja": "placement は {maximum} 件以内が必要",
    },
    "ruleset.enum_values_limit": {
        "en": "enum values must not exceed {maximum} entries",
        "ja": "列挙値は {maximum} 件以内が必要",
    },
    "ruleset.expected_string": {"en": "expected string", "ja": "文字列が必要"},
    "ruleset.expected_table": {"en": "expected table", "ja": "テーブルが必要"},
    "ruleset.extension_pattern": {
        "en": "extensions must be strings matching [a-z0-9]+",
        "ja": "拡張子には [a-z0-9]+ に一致する文字列が必要",
    },
    "ruleset.folder_case": {
        "en": "folders differ only in case: {previous}, {prefix}",
        "ja": "大文字・小文字だけが異なるフォルダ: {previous}, {prefix}",
    },
    "ruleset.folder_reason": {
        "en": "invalid folder: {folder}: {reason}",
        "ja": "無効なフォルダ: {folder}: {reason}",
    },
    "ruleset.integer": {"en": "expected integer", "ja": "整数が必要"},
    "ruleset.invalid_folder": {"en": "invalid folder: {folder}", "ja": "無効なフォルダ: {folder}"},
    "ruleset.invalid_kind": {"en": "invalid kind: {value}", "ja": "無効なトークン種別: {value}"},
    "ruleset.leading_slash": {"en": "leading / is not allowed", "ja": "先頭の / は使用不可"},
    "ruleset.nonempty_extensions": {
        "en": "expected non-empty array of extensions",
        "ja": "空でない拡張子の配列が必要",
    },
    "ruleset.not_bundled": {
        "en": (
            "{recorded} is not a bundled ruleset; pass its file with --ruleset or ruleset="
            " or set project.ruleset_file"
        ),
        "ja": (
            "{recorded} は同梱ルールセット以外。--ruleset または ruleset= でファイルを指定するか"
            " project.ruleset_file を設定"
        ),
    },
    "ruleset.overflow_policy": {
        "en": "expected 'grow' or 'fail'",
        "ja": "'grow' または 'fail' が必要",
    },
    "ruleset.recorded_version": {
        "en": "recorded version {ruleset_version} differs from loaded version {version}",
        "ja": "記録された版 {ruleset_version} と読み込んだ版 {version} が不一致",
    },
    "ruleset.relative_segments": {
        "en": ". and .. segments are not allowed",
        "ja": ". と .. の要素は使用不可",
    },
    "ruleset.ruleset_mismatch": {
        "en": "{name} does not match {recorded} in pipeline.toml",
        "ja": "{name} が pipeline.toml の {recorded} と不一致",
    },
    "ruleset.semantic_version": {
        "en": "expected semantic version (at most 9 digits per number)",
        "ja": "版が必要 (MAJOR.MINOR.PATCH 形式、各数値は最大 9 桁)",
    },
    "ruleset.template_error": {"en": "{detail}", "ja": "テンプレート: {detail}"},
    "ruleset.token_error": {"en": "{detail}", "ja": "トークンが無効: {detail}"},
    "ruleset.unknown_bundled": {
        "en": "unknown bundled ruleset; available: {available}",
        "ja": "不明な同梱ルールセット。使用可能: {available}",
    },
    "ruleset.unknown_key": {"en": "unknown key", "ja": "不明なキー"},
    "ruleset.update_project": {
        "en": "{reason}; project must be updated",
        "ja": "{reason}。プロジェクトの更新が必要",
    },
    "ruleset.version_only": {
        "en": "only valid for version tokens",
        "ja": "版トークンでのみ指定可能",
    },
    "ruleset.whole_segment": {
        "en": "** must be a whole segment",
        "ja": "** は要素全体として指定が必要",
    },
    "template.absolute_template": {
        "en": "absolute path in template",
        "ja": "テンプレートに絶対パスあり",
    },
    "template.adjacent_fields": {"en": "adjacent fields", "ja": "フィールドが隣接"},
    "template.backslash_template": {
        "en": "backslash in template; use /",
        "ja": "テンプレートにバックスラッシュあり。/ を使用",
    },
    "template.closing_brace": {"en": "unmatched closing brace", "ja": "対応する開き波括弧がない"},
    "template.duplicate_field": {"en": "duplicate field", "ja": "フィールドが重複"},
    "template.empty_path_segment": {"en": "empty path segment", "ja": "空のパス要素"},
    "template.empty_template": {"en": "empty template", "ja": "空のテンプレート"},
    "template.invalid_field": {"en": "invalid field name", "ja": "無効なフィールド名"},
    "template.invalid_reason": {"en": "{reason}", "ja": "テンプレートが無効: {reason}"},
    "template.relative_component": {"en": "relative path component", "ja": "相対パス要素"},
    "template.unclosed_field": {"en": "unclosed field", "ja": "閉じていないフィールド"},
    "template.windows_character": {
        "en": "contains a character not allowed on Windows: {value}",
        "ja": "Windows で使用できない文字を含む: {value}",
    },
    "tokens.absolute_path": {"en": "is an absolute path", "ja": "絶対パス"},
    "tokens.digit_options": {
        "en": "{name}: digit tokens require no pattern and empty values",
        "ja": "{name}: 数値トークンには空の values が必要。pattern は指定不可",
    },
    "tokens.duplicate_values": {
        "en": "{name}: values contain duplicates",
        "ja": "{name}: values に重複あり",
    },
    "tokens.empty_path": {"en": "has an empty path segment", "ja": "空のパス要素を含む"},
    "tokens.empty_token_pattern": {
        "en": "{name}: pattern must not be empty",
        "ja": "{name}: pattern は空にできない",
    },
    "tokens.enum_options": {
        "en": "{name}: ENUM requires no pattern or width",
        "ja": "{name}: ENUM に pattern と width は指定不可",
    },
    "tokens.enum_values": {
        "en": "{name}: values must be non-empty and contain no empty string",
        "ja": "{name}: values には空文字列を含まない空でない配列が必要",
    },
    "tokens.invalid_token": {"en": "{name}: invalid token name", "ja": "{name}: 無効なトークン名"},
    "tokens.invalid_token_pattern": {
        "en": "{name}: invalid pattern: {detail}",
        "ja": "{name}: 無効なパターン: {detail}",
    },
    "tokens.unsafe_token_pattern": {
        "en": "token {name}: pattern may take excessive time ({reason}); "
        "rewrite it to avoid that risk",
        "ja": "トークン {name}: パターンの処理に過大な時間がかかる可能性あり ({reason})。"
        "この危険を避けるように書き直してください",
    },
    "tokens.pattern_consecutive_optional": {
        "en": "consecutive optional elements in repetition",
        "ja": "繰り返し内の連続する省略可能な要素",
    },
    "tokens.pattern_too_long": {
        "en": "token {name}: pattern exceeds {maximum} characters",
        "ja": "トークン {name}: パターンが {maximum} 文字を超過",
    },
    "tokens.pattern_too_deep": {
        "en": "pattern nesting is too deep",
        "ja": "パターンの入れ子が深すぎる",
    },
    "tokens.pattern_nested_repeat": {
        "en": "nested repetition",
        "ja": "入れ子の繰り返し",
    },
    "tokens.pattern_alternatives": {
        "en": "overlapping or empty alternatives in repetition",
        "ja": "繰り返し内の重なる選択肢または空の選択肢",
    },
    "tokens.pattern_many_repeats": {
        "en": "more than {maximum} unbounded repetitions",
        "ja": "上限のない繰り返しが {maximum}個を超過",
    },
    "tokens.pattern_backreference": {
        "en": "backreference",
        "ja": "後方参照",
    },
    "tokens.name_options": {
        "en": "{name}: NAME requires empty values and no width",
        "ja": "{name}: NAME には空の values が必要。width は指定不可",
    },
    "tokens.path_backslash": {"en": "contains a backslash", "ja": "バックスラッシュを含む"},
    "tokens.path_length": {
        "en": "is longer than {max_path_bytes} bytes",
        "ja": "パスが {max_path_bytes} バイトを超過",
    },
    "tokens.relative_path": {
        "en": "contains a relative path component",
        "ja": "相対パス要素を含む",
    },
    "tokens.relative_value": {"en": "is a relative path component", "ja": "相対パス要素"},
    "tokens.reserved_windows": {"en": "is a reserved name on Windows", "ja": "Windows の予約名"},
    "tokens.segment_length": {
        "en": "path segment is longer than {max_segment_bytes} bytes",
        "ja": "パス要素が {max_segment_bytes} バイトを超過",
    },
    "tokens.separator": {"en": "contains a path separator", "ja": "パス区切り文字を含む"},
    "tokens.trailing_dot_space": {"en": "ends with a dot or space", "ja": "末尾がドットまたは空白"},
    "tokens.unsafe_values": {
        "en": "{name}: values must not contain {value}: {reason}",
        "ja": "{name}: values に {value} は使用不可: {reason}",
    },
    "tokens.width": {
        "en": "{name}: width must be an int >= 1",
        "ja": "{name}: width には 1 以上の整数が必要",
    },
    "tokens.windows_character": {
        "en": "contains a character not allowed on Windows: {char}",
        "ja": "Windows で使用できない文字を含む: {char}",
    },
    "template.error": {
        "en": "{source}: column {column}: {reason}",
        "ja": "{source}: 列 {column}: {reason}",
    },
    "baseline_config.path_error": {
        "en": "{source}: {location}: {reason}",
        "ja": "{source}: {location}: ベースラインが無効: {reason}",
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


def _windows_locale() -> int:
    try:
        import ctypes

        return int(ctypes.__dict__["windll"].kernel32.GetUserDefaultUILanguage())
    except Exception:
        return 0


def _locale_language(value: str) -> Language:
    code = value.lower().split(".", 1)[0].split("@", 1)[0]
    code = code.replace("-", "_").split("_", 1)[0]
    return "ja" if code in {"ja", "japanese"} else "en"


def resolve_language(environ: Mapping[str, str], platform: str = sys.platform) -> Language:
    """Select an explicit language, POSIX locale, Windows UI language, or English."""
    for name in ("PIPELINE_INIT_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = environ.get(name, "")
        if value:
            return _locale_language(value)
    if platform == "win32":
        return "ja" if (_windows_locale() & 0x3FF) == 0x11 else "en"
    return "en"
