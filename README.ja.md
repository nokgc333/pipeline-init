# pipeline-init
[English](README.md) | 日本語

![CI](https://github.com/nokgc333/pipeline-init/actions/workflows/ci.yml/badge.svg)

ゲーム制作のパイプライン向けに、プロジェクトの雛形づくり・命名規則の検査・安全な版の繰り上げを行うCLI（Unreal Engine・Houdini・Blender）。

## 状態

実DCCでの検証を除き、βの機能は実装済み。プロジェクトの初期化・ファイルの検査・版の繰り上げ・診断・スキーマ出力・共通設定の読み込みを利用できる。
v1.0は2026年12月下旬を予定。

実装済み:

- `doctor`: 書き込まずに設定とプロジェクトの問題をまとめて診断。
- `schema`: 同梱JSON Schemaを表示、または排他的に新規ファイルへ保存。
- `bump`: 次の版をプレビューし、`--apply` でコピーを作成。
- `check`: ファイルを書き換えず、命名・配置・大文字小文字の衝突・移植性を検査。
- `init`: フォルダと `pipeline.toml` を作成。`--dry-run` でプレビューし、`--add-missing` で不足するフォルダを追加できる。
- 同梱の `game-ue`・`generic` と、独自のTOMLルールセット。命名テンプレート・フォルダ構成・配置ルール・除外グロブに対応。
- 独自ルールセットの場所を指定する任意キー `project.ruleset_file`。読み込み時に記録されたルールセット名と版を照合する。メジャー版の不一致はエラー、それ以外の版の違いは警告。
- プロジェクトの読み込み・名前の生成と解析・DCC設定の取得・配置と除外の照会を行う公開Python API。
- プロジェクト設定とルールセットのJSON Schemaを同梱。スキーマで表せない制約は実行時にも検証する。
- 安全性の検査・書き込み失敗時のロールバック・読み込み後に変更できない設定。実行時の外部依存はなく、Python 3.11以上が必要。

Houdini・Unreal Engine・Blenderのアダプターを同梱し、外部アダプターにも対応済み。

## クイックスタート

[uv](https://docs.astral.sh/uv/)をインストールする。まだPyPIに公開していないので、uvがこのリポジトリから直接インストールする。
`sample-game` が存在しない作業用ディレクトリから実行する。

```sh
uvx --from git+https://github.com/nokgc333/pipeline-init pipeline-init init sample-game --name sample-game --ruleset game-ue --dcc unreal
cat sample-game/pipeline.toml
```
以下は `init` の出力の抜粋。その次のブロックが作成された設定。

```text
created sample-game
created sample-game/assets
...
created sample-game/pipeline.toml
```

```toml
[pipeline]
schema_version = "1.0"

[project]
name = "sample-game"
ruleset = "game-ue"
ruleset_version = "0.4.0"

[dcc.unreal]
enabled = true
```

## ファイルの検査

クイックスタート後、`sample-game` 内から実行する。共通オプションは `check` より前に指定する。
ファイル名だけを検査するので、ファイルは存在しなくてもよい。

```sh
pipeline-init check assets/tree_model_v001.blend
pipeline-init --format json check assets/tree_model_v001.blend
```

最初のコマンドは `No problems found` と表示し、終了コード `0` を返す。
入力元は `PATH...`・`--stdin`・`--all` のいずれか1つだけを指定する。
`--stdin` は改行区切りで、現在のディレクトリからの相対パスまたは絶対パスを読み込む。
`-z` を付けるとNUL区切りになり、名前に含まれる改行も保持する。空の項目は読み飛ばす。
`--all` はサブディレクトリから実行しても、見つかったプロジェクトルートから走査する。
隠しディレクトリ・除外対象・ディレクトリへのシンボリックリンクには入らない。
ファイルへのシンボリックリンクは名前だけを検査する。
一覧を取得できないディレクトリがあれば、終了コード `3` で停止する。

たとえば `game-ue` では、次のコマンドは終了コード `1` を返し、以下の修正候補を表示する。
候補は同じ検査に合格し、ほかの入力パスとも一致しない。ファイル名の変更は行わない。

```sh
pipeline-init check assets/props/Tree_Model_v3.blend
```

```text
  suggestion: assets/props/tree_model_v003.blend
```

コミット前の検査では、プロジェクト内のGitリポジトリのルートから実行する:

```sh
git diff --cached --name-only --diff-filter=d -z | pipeline-init check --stdin -z
```

## 例外

プロジェクトルートの `pipeline.toml` と同じ場所に `pipeline-exceptions.toml` を作成する:

```toml
[[exception]]
path = "source/vendor/**"
rule = "PI-N001"
reason = "Marketplace asset"
approver = "TA name"
# 期限日は当日を含む。期限なしにする場合は expires を省略する。
# expires = 2027-03-31
```

```sh
pipeline-init check source/vendor/Tree_Model_v3.blend
```

`game-ue` では、このファイルが無いと同じコマンドは `PI-N001` を報告し、有ると
`No problems found` と表示する。
ファイルがなければ例外なしとして扱う。パスはルールセットの `exclude` と同じ
POSIXグロブ構文で、プロジェクトの最上位からのパス全体と照合する。`Bad.blend` は最上位のファイルだけに当たる。
子孫には `dir/**`、どの深さでも `**/*.blend` を使う。
各項目は指定したルール（`PI-N001`・`PI-P001`・`PI-C001`・`PI-L001`・`PI-K001`）だけを抑制する。
ほかの違反は表示されたままになる。
`reason` と `approver` には空白以外の文字が必要。未レビューの項目は元の違反を残し、
エラー `PI-X001` を追加する。承認者は記録された名前であり、認証された本人情報ではない。
任意の `expires` はTOMLの日付型で指定する。当日まで有効で、翌日以降は違反が再表示される。
使われなかった有効な例外は、`check --all` のときだけ警告 `PI-X002` になる。
警告は通常出力とJSONの両方に含まれ、警告だけなら終了コード `0` を返す。

## Baseline

既存の違反を記録し、新しいエラーだけで検査を失敗させる。
新しい `game-ue` プロジェクトのルートから実行する:

```sh
touch source/Tree_Model_v3.blend
pipeline-init check --all --write-baseline
pipeline-init check --all
touch source/Rock_Model_v3.blend
pipeline-init check --all
```

書き込みは `Wrote baseline with 1 entries` と表示し、終了コード `0` を返す。
次の検査は既存違反に `[baselined]` を付け、`0 errors, 1 baselined` と表示して
終了コード `0` を返す。新しい違反を追加した後の検査は
`1 errors, 1 baselined` と表示し、終了コード `1` を返す。
配置ルールのあるフォルダを使う。`assets/vendor` には配置ルールがなく、何も報告されない。

- `.pipeline/baseline.json` をコミットし、チームとCIで共有する。
- 例外を先に適用し、その後でプロジェクトからの相対パスとルールIDの組を完全一致で照合する。
- `check --all --no-baseline` はベースラインを読まず、残っている全エラーを報告する。
- `--write-baseline` は未検査ファイルの項目を落とさないよう `--all` を必須とし、
  `--no-baseline` とは併用できない。項目が空でもファイルを安全に置き換える。
  未レビューの例外（`PI-X001`）がある場合は書き込まない。
- 解消済みの項目は `--all` のときだけ警告 `PI-B001` になる。
  `check --all --write-baseline` を再実行して取り除く。

## Bump

次の例は新しい `game-ue` プロジェクトで実行確認したもの。
作業用ディレクトリから実行する:

```sh
pipeline-init init bump-demo --name bump-demo --ruleset game-ue
cd bump-demo
touch assets/props/tree_model_v001.blend \
  assets/props/tree_model_v002.blend assets/props/tree_model_v003.blend
pipeline-init bump assets/props/tree_model_v001.blend
pipeline-init bump assets/props/tree_model_v001.blend --apply
```

```text
Next: assets/props/tree_model_v004.blend
Created: assets/props/tree_model_v004.blend
```

既定では作成予定だけを表示する。`--apply` は v001 を v004 にコピーし、元の版をすべて残す。
以前の作業を保持するため、移動や改名はしない。
同じフォルダの通常ファイルのうち、版以外の全トークン値が一致するものだけを数える。
ディレクトリとシンボリックリンクは数えない。
ゼロ埋めの桁数にかかわらず、版を整数として比較し、最大値に1を足す。
パスは現在のディレクトリからの相対パスまたは絶対パスで指定する。
プロジェクトの探索と `--ruleset R` の解決方法は `check` と同じ。
元ファイルは存在する通常ファイルに限り、元ファイルのシンボリックリンクや、
親の解決先がプロジェクト外になるパスは拒否する。
大文字小文字を区別しない名前の衝突も含め、作成先が既存なら拒否する。
1 MiBずつコピーし、権限ビットは保持するが、更新日時は新しくなる。
コピーに失敗した場合は途中まで作ったファイルを削除する。

独自ルールセットでは、`kind = "version"` のトークンだけに
`overflow = "grow"`（既定値）または `overflow = "fail"` を指定できる。
`width` はゼロ埋めの最小桁数で、v999 の次は grow なら v1000、
fail なら `version overflow` エラーになる。
この設定は版の繰り上げに適用し、`check` は引き続き `width` を超える版を受け付ける。

`pipeline-init --format json bump PATH` は通常の `result` 内に
`source`・`next`・`version`（整数）・`applied` を返す。
終了コードは成功 `0`、入力や作成先が不適切（桁あふれを含む）なら `2`、
設定・ルールセットの問題（ファイルテンプレートに版トークンがない場合を含む）なら `3`、
競合なら `4`、内部エラーなら `5`。プレビュー時や処理を拒否した場合は書き込まない。

## Doctor

クイックスタート後、`sample-game` 内から実行する:

```sh
pipeline-init doctor
pipeline-init --format json doctor . --ruleset game-ue
```

`doctor [PATH]` はPATH（既定値 `.`）から親へ、最も近い通常ファイルの `pipeline.toml` を探す。
書き込みは一切行わない。設定・ルールセット・フォルダ構成・例外・ベースライン・有効なアダプターの順で、問題をまとめて報告する。
検査に失敗しても、依存しない検査は続ける。設定を読めなくても、明示された `--ruleset` は検証する。
不足するフォルダやアダプター出力には `pipeline-init init --add-missing` を案内する。
アダプター出力の種類の衝突・シンボリックリンク・プロジェクト外へ解決されるパスはエラーとなる。
これらは `init --add-missing` でも拒否される。
例外のレビュー情報の不足はエラー、期限切れやベースラインの存在しないパスは警告。
新しいスキーマのマイナー版と、ルールセットのマイナー・パッチ版の違いは警告になる。
ルールセットのメジャー版の違いは `check` と同じくエラーとなり、プロジェクトの更新を要求する。
未知の有効なアダプター名は警告、アダプターの読み込み・出力検証の失敗はエラー。

通常出力は表示できない文字をエスケープし、1問題1行で `severity: check: location: message` を列挙し、最後に `N errors, M warnings` を表示する。
問題がなければ `No problems found`。JSONは通常のエンベロープ内に
`result.problems`（`check`・`severity`・`location`・`message`）と
`result.summary`（`error`・`warning`）を持つ。検査順・場所・メッセージの順で安定して並ぶ。
エラーがあれば終了コード `3`、警告だけ、または問題がなければ `0`。

## Schema

`project.schema.json` が存在しない作業用ディレクトリで実行する:

```sh
pipeline-init schema project --output project.schema.json
pipeline-init schema ruleset
pipeline-init --format json schema project
```

`schema NAME` は `project` または `ruleset` の同梱Draft 2020-12文書を出力する。
`--output` がなければ、どちらの出力形式でもエンベロープなしでスキーマそのものを表示する。
`--output FILE` はUTF-8・LF改行で保存し、`Wrote <path>` と表示する。
JSONモードでは通常のエンベロープの `result` に `name`・`path` を返す。
相対パスの起点は現在のディレクトリ。親フォルダは作成せず、不足していれば終了コード `2`。
ディレクトリやリンク切れを含む既存の保存先は拒否する（終了コード `4`）。
不正な保存先・権限不足・長すぎる名前は終了コード `2`、その他の入出力エラーは `5`。
書き込み失敗時は途中のファイルを削除する。成功時は終了コード `0`。

## アダプター

外部パッケージは `pyproject.toml` で、引数なしのファクトリ（クラスまたは関数）を登録する。

```toml
[project.entry-points."pipeline_init.adapters"]
dummy = "dummy_adapter:factory"
```

ファクトリが返すアダプターは `name = "dummy"` と、次のメソッドを持つ。

- `default_folders() -> tuple[str, ...]`: プロジェクトからの相対フォルダ。
- `output_files(context: AdapterContext) -> tuple[OutputFile, ...]`: 移植可能なテキストファイル。
- `rule_defaults() -> Mapping[str, object]`: JSON互換の命名規則の既定値。現段階の `init` では適用しない。

`AdapterContext` と `OutputFile(path, content)` は `pipeline_init.registry` からインポートする。
コンテキストは `project_name`・`ruleset_name`・`ruleset_version` のみを持ち、絶対パスは含まない。
名前は `[a-z][a-z0-9_-]{0,31}` に従う。パスは200文字以下の相対POSIXパスで、
空・`.`・`..` の要素、バックスラッシュ、コロン、制御文字を含めない。
登録の重複と不正な出力は書き込み前に拒否する。
CLIと同じPython環境にパッケージをインストールし、`--dcc dummy` で選択する。

アダプターはインストール済みパッケージのPythonコードである。信頼できないフォルダ内で
`python -m pipeline_init` を実行すると、Pythonの `-m` の性質により、
カレントディレクトリにある配布パッケージからアダプターをインポートする可能性がある。
`pipeline-init` コンソールスクリプトには、この挙動はない。

アダプターはフォルダとファイルの生成だけを行い、DCCは起動しない。

### 同梱アダプター

`--dcc houdini`・`--dcc unreal`・`--dcc blender` で選択し、併用するときは `--dcc` を繰り返す。
選択したルールセットのフォルダに加えて、以下を作成する。

- Houdini: `houdini/packages/` と `houdini/packages/pipeline_init.json`。
  起動前に `HOUDINI_PACKAGE_DIR` を `<project>/houdini/packages` に向ける。
  パッケージは `JOB` と `PIPELINE_INIT_PROJECT` を `$HOUDINI_PACKAGE_PATH/../..` に設定する。
  絶対パスを使わず、移動可能にする。
- Unreal Engine: `Config/` と `Content/Blueprints/`・`Content/Characters/`・
  `Content/Environments/`・`Content/Materials/`・`Content/Props/`・`Content/Textures/`、
  および `ue-import-validator` 向けの `Config/pipeline-init-unreal.json`。
  JSONはコンテンツフォルダとアセット接頭辞を持つ。`check` はこの接頭辞を検査しない。
- Blender: `blender/libraries/`・`blender/textures/` と `blender/pipeline-init.json`。
  JSONはツールやアドオンが読む既定値を記述し、パスはプロジェクトルートからの相対パス。
  起動スクリプトは生成せず、Blender内で何も実行しない。

`init` は生成ファイルとフォルダを書き込む際、ルールセットに照らした検査を行わない。
カスタムルールセットの `[placement]` が `houdini`・`Config`・`Content`・`blender` を対象にすると、
`check --all` がこれらの出力を報告することがある。その場合はトップレベルの `exclude` に次のglobを追加する。

```toml
exclude = ["Config/**", "houdini/**", "blender/**", "Content/**"]
```

生成ファイルは **実際のDCC内では未検証**。作者による確認待ち。
[アダプター出力の手動確認](docs/dcc-check.md#adapter-output-check)を参照。

`init` は既存の出力先を拒否し、`--dry-run` は同じ順序の作成予定を表示する。
`--add-missing` は `pipeline.toml` 内で有効なDCCを使い、不足するフォルダとアダプターファイルを追加する。
編集済みを含む既存の通常ファイルは保持する。出力先のシンボリックリンクとディレクトリは競合になる。

## Python API

クイックスタート後、同じディレクトリから実行する。
`load()` は開始ディレクトリとその親から、最も近い通常ファイルの `pipeline.toml` を探す。
`parse()` はパスの最後の要素を解析する。版を含め、トークンの値は文字列で扱う。

```sh
uv run --no-project --with git+https://github.com/nokgc333/pipeline-init python - <<'PYTHON'
import pipeline_init

project = pipeline_init.load("sample-game")
name = project.format(asset="tree", task="model", version="001", ext="blend")
print(name)
print(project.parse(name))
print(project.dcc("unreal").enabled)
print(project.ruleset.allowed_extensions("exports"))
print(project.ruleset.is_excluded("assets/backup/tree.blend"))
PYTHON
```

```text
tree_model_v001.blend
{'asset': 'tree', 'task': 'model', 'version': '001', 'ext': 'blend'}
True
('fbx', 'usd', 'abc')
True
```

## CLIリファレンス

`init`・`check`・`bump`・`doctor`・`schema` が利用できる。
共通オプションはサブコマンドより前に指定する。

- `init [path]`: プロジェクトを作成。パスの既定値は `.`。`--add-missing` 使用時を除き `--name` と `--ruleset` が必須。
- `check [--ruleset RULESET] PATH...`: 1つ以上のファイルパスを書き換えずに検査。現在のディレクトリから親へ設定を探索する。パスは現在のディレクトリからの相対パスまたは絶対パスで、ファイルは存在しなくてもよい。ディレクトリとプロジェクト外のパスは拒否する。
- `doctor [PATH] [--ruleset R]`: 書き込まずに診断。PATHの既定値は `.`。
- `schema {project,ruleset} [--output FILE]`: スキーマを表示、または新規ファイルへ保存。
- `bump PATH [--apply] [--ruleset R]`: 次の版のパスを表示。`--apply` でコピーを作成。
- `check --stdin`: 標準入力から改行区切りでファイルパスを読む。各行末のCRを1つ除き、空の項目を読み飛ばす。PATH・`--all` との併用不可。
- `check --stdin -z`: 改行の代わりにNUL区切りでパスを読む。`-z` は `--stdin` が必須。
- `check --all`: 見つかったルートからプロジェクトのファイルを検査。隠しディレクトリ・除外対象・ディレクトリへのシンボリックリンクには入らない。一覧を取得できないディレクトリがあれば終了コード `3`。PATH・`--stdin` との併用不可。
- `--name NAME`: プロジェクト名を指定。
- `--ruleset RULESET`: `game-ue`・`generic` またはTOMLファイルのパスを指定。
- `--dcc NAME`: `houdini`・`unreal`・`blender` または検出されたアダプターを設定内で有効にする。複数指定する場合は繰り返す。
- `--dry-run`: 書き込まずに作成予定のパスを表示。
- `--add-missing`: 既存プロジェクトに不足するルールセット・アダプターのフォルダとアダプターファイルを追加し、既存の通常ファイルは保持。`pipeline.toml` は変更しない。任意の `--ruleset` で読み込むルールセットを指定できるが、その名前は `project.ruleset` と一致する必要がある。`--name` と `--dcc` は併用不可。
- `--format {human,json}`: 共通オプション。既定値は `human`。
- `--debug`: 共通オプション。予期しないエラーのトレースバックを表示。
- `--version`: パッケージの版を表示。
- `-h`, `--help`: CLI・各サブコマンドのヘルプを表示。

`--format json` はコマンドの結果と処理済みエラーを、1つのJSON文書として標準出力に書き出す。
キーは `schema_version`・`command`・`exit_code`・`result`・`error`。
`check` の `result` は、UTCの作成時刻・集計・検出結果を持つIF-003の `pipeline-report`。
通常出力は検出結果の後にエラー件数を表示し、問題がなければ `No problems found` と表示する。
`--output` のない `schema` はJSONモードでもスキーマそのものを表示する。
診断は標準エラー出力に送る。引数エラーとヘルプはJSONモードでもargparseのテキストになる。

終了コード:

- `0`: 成功。`doctor` はエラーなし（警告は可）。
- `1`: `check` がエラーを検出。
- `2`: コマンドの使い方・引数が不正、入力を繰り上げできない、またはスキーマ保存先が利用できない。
- `3`: 設定・ルールセット・アダプターが不正、または `doctor` がエラーを検出。
- `4`: ファイルシステム上の競合。上書きや安全でないフォルダ作成を防ぐために停止。
- `5`: 予期しない内部エラー。

## 安全性

- 初期設定ファイルは排他的に新規作成する。ベースラインの更新にはアトミックな置換を使う。
- 書き込みに失敗すると、その実行で作成したパスを巻き戻す。既存パスと空でないフォルダは残す。削除失敗はエラーに付記する。
- 命名とルールセットのフォルダ検証で、安全でないパスやWindowsで使えない名前を拒否する。新規作成予定のフォルダの解決先はプロジェクト内に限定する。
- 検証する名前とルールセットのフォルダパスは、UTF-8で各要素255バイト、相対パス全体4096バイトを上限とする。
- 読み込んだ設定とルールセットは変更できない。DCCとツールの入れ子の設定も対象。

## 設計

対象範囲・構成・実装済みの契約・予定するインターフェースは[設計書](docs/design.md)を参照。

## 開発

DCC 同梱 Python での手動検証は [DCC 受け入れ確認](docs/dcc-check.md) を参照。

前提: uvとPython 3.11以上。リポジトリのルートから実行する。

```sh
uv sync
uv run pytest -q
uv run pytest --cov --cov-report=term-missing --cov-report=json
uv run python scripts/coverage_gate.py coverage.json --lines 90 --branches 80
uv run ruff check .
uv run mypy
```

## ライセンス

[MIT](LICENSE) © 2026 Naoki Kaneko。
