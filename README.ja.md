# pipeline-init
[English](README.md) | 日本語

![CI](https://github.com/nokgc333/pipeline-init/actions/workflows/ci.yml/badge.svg)

ゲーム制作のパイプライン向けに、プロジェクトの雛形づくり・命名規則の検査・安全な版の繰り上げを行うCLI（Unreal Engine・Houdini・Blender）。

## 状態

1.0.0は最初の安定版。v1.0で予定した機能はすべて実装済み。
`init`・`check`・`bump`・`doctor`・`schema`、除外・例外・ベースライン、
Houdini・Unreal Engine・Blenderのアダプター、共通設定の読み込み、JSON出力、
バージョン管理連携の例、英語・日本語のコマンドメッセージと設定エラーの理由に対応する。
IF-001〜IF-005と公開Python APIは、[Interface stability (1.x)](docs/design.md#interface-stability-1x)で定めた範囲で1.xを通じて凍結する。

スモークスクリプトはBlender 4.5.3とHoudini 22.0.508でヘッドレス実行に成功した。
Blenderのアダプター出力はPyPI公開済みの1.0.0 wheelで確認済み。出力を読むツールは未検証。
PerforceはローカルのHelix Core 2026.2サーバーで1回確認済み。他の構成は未検証。
Unreal Engine 5.5.4のスモークとアダプター出力は、2026-12-26にmacOSの1台でリリースブランチからビルドした1.0.1 wheelを使い、ヘッドレスで確認した。5.4、GUIセッション、下流ツールによるJSONの読み込みは未検証。
Houdini 20.5とHoudiniのGUIセッションは確認待ち。
Perforceの自動テストには偽の `p4` を使っている。
Unreal Engine 5.1に同梱されるPython 3.9.7はサポート範囲を下回る。
検証したチェックアウト・wheelと範囲は[DCC検証記録](docs/dcc-check.md)、残る検証上の制約は
[Known gaps](docs/traceability.md#known-gaps)を参照。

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

[uv](https://docs.astral.sh/uv/)をインストールする。
`sample-game` が存在しない作業用フォルダから実行する。

```sh
uvx pipeline-init init sample-game --name sample-game --ruleset game-ue --dcc unreal
cd sample-game
uvx pipeline-init check assets/props/Tree_Model_v3.blend
```

以下は `init` の出力の抜粋:

```text
created sample-game
created sample-game/assets
...
created sample-game/pipeline.toml
```

`check` は、名前が規則に合わないファイルを見つけ、修正候補を表示して、終了コード `1` を返す。
確認するのはファイル名だけなので、ファイルは存在しなくてよい:

```text
assets/props/Tree_Model_v3.blend: PI-N001 File name does not match the template {asset}_{task}_v{version}.{ext}
  suggestion: assets/props/tree_model_v003.blend
1 errors
```

![クイックスタートの端末出力: 初期化、修正候補付きの検査失敗、修正後の検査成功](https://raw.githubusercontent.com/nokgc333/pipeline-init/main/docs/images/quickstart.svg)

修正候補の名前で同じコマンドを実行すると、`No problems found` が表示され、終了コードは `0` になる。
`init` が作成した設定は `sample-game/pipeline.toml`:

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

## 言語

通常出力は英語と日本語に対応。この節以外の出力例は英語を選択した場合。

- 空でない `PIPELINE_INIT_LANG` は OS 設定より優先。未設定または空の場合は
  `LC_ALL`・`LC_MESSAGES`・`LANG` の順で最初の空でない値を採用。`LANGUAGE` は読まない。
- 4 変数は全て同じ規則で判定。小文字化し、`.encoding` と `@modifier` を除き、
  `_` または `-` より前の言語部分を取り出す。`ja` または `japanese` だけが日本語で、
  その他は英語。`ja`・`ja_JP`・`ja_JP.UTF-8`・`ja_JP.eucJP`・`ja-JP`・`ja@x`・
  `japanese` は日本語。`jav_ID`・`jam_JM`・`jaa`・`en_US`・`C`・`POSIX` は英語。
- Windows で 4 変数が全て未設定または空の場合は、地域の書式設定ではなく
  `GetUserDefaultUILanguage` による表示言語を使用。取得失敗時の既定値は英語。
- 通常出力は、標準出力のテキスト・標準エラーのエラー行・argparse エラーごとに判定。
  日本語の出力全体を出力先の文字コードで厳密に符号化できない場合、その出力を英語にする。
  UTF-8・cp932・euc-jp は日本語を維持し、ASCII・Latin-1・cp1252 は英語に切り替わる。
  文字コードが未指定の場合は UTF-8 として扱う。表現できないパスの文字はエスケープする。
- JSON・レポート (IF-002/IF-003)・生のスキーマ・Python API の値・例外文字列は英語を維持。
  パス・ルール ID・オプション・コマンド名も変更しない。
- argparse のヘルプ・usage・標準の引数診断は英語。
  argparse のエラーテキストは、制御文字をエスケープする点を除いて変更しない。
  アプリケーション自身が書く引数の理由は翻訳。
- 設定・ルールセット・トークン・名前・テンプレート・ベースライン・例外のエラー理由と、
  アダプターや操作のエラー理由も翻訳。TOML/JSON パーサーの詳細・OS のエラー文字列・
  アダプター自身のメッセージなど、外部由来のテキストはそのまま表示。
  Python の警告文は英語を維持。doctor が取り込んだスキーマのマイナー版警告は翻訳。

クイックスタート後、`sample-game` 内で実行。終了コードは `0`:

```sh
PIPELINE_INIT_LANG=ja pipeline-init check assets/tree_model_v001.blend
```

```text
問題は見つかりませんでした
```

不明なルールセットを指定すると日本語のエラーを表示。終了コードは `3`:

```sh
PIPELINE_INIT_LANG=ja pipeline-init check assets/tree_model_v001.blend --ruleset missing
```

```text
error: missing: ruleset: 不明な同梱ルールセット。使用可能: game-ue, generic
```

## ファイルの検査

クイックスタート後、`sample-game` 内から実行する。共通オプションは `check` より前に指定する。
以下の節では `pipeline-init` と書く。`uvx` の場合は各コマンドの前に `uvx` を付けるか、
`uv tool install pipeline-init` で一度インストールする。
ファイル名だけを検査するので、ファイルは存在しなくてもよい。

```sh
pipeline-init check assets/tree_model_v001.blend
pipeline-init --format json check assets/tree_model_v001.blend
```

最初のコマンドは `No problems found` と表示し、終了コード `0` を返す。
入力元は `PATH...`・`--stdin`・`--all` のいずれか1つだけを指定する。
`--stdin` は改行区切りで、現在のフォルダからの相対パスまたは絶対パスを読み込む。
`-z` を付けるとNUL区切りになり、名前に含まれる改行も保持する。空の項目は読み飛ばす。
`--all` はサブフォルダから実行しても、見つかったプロジェクトルートから走査する。
隠しフォルダ・除外対象・フォルダへのシンボリックリンクには入らない。
ファイルへのシンボリックリンクは名前だけを検査する。
一覧を取得できないフォルダがあれば、終了コード `3` で停止する。

クイックスタートで見たとおり、`game-ue` では次のコマンドは終了コード `1` を返し、以下の修正候補を表示する。
候補は同じ検査に合格し、ほかの入力パスとも一致しない。ファイル名の変更は行わない。

```sh
pipeline-init check assets/props/Tree_Model_v3.blend
```

```text
  suggestion: assets/props/tree_model_v003.blend
```

コミット前の検査では、プロジェクト内のGitリポジトリのルートから Bash で実行する:

```sh
set -o pipefail
git diff --cached --name-only --diff-filter=d -z | pipeline-init check --stdin -z
```

## バージョン管理連携

### pre-commit

pre-commit 3.2.0 以上を別途インストールし、Git リポジトリに `.pre-commit-config.yaml` を追加する。
フック環境には Python 3.11 以上が必要。必要に応じて利用側の設定で、
各フックに `language_version: python3.11` を指定する。
`v1.0.1` は執筆時点の最新リリースである。固定したいリリースのタグを指定する。

```yaml
repos:
  - repo: https://github.com/nokgc333/pipeline-init
    rev: v1.0.1 # Use a released tag
    hooks:
      - id: pipeline-init-check
      - id: pipeline-init-check-all
```

```sh
pre-commit install
pre-commit run --hook-stage manual
```

通常フックは、ステージ済みの存在するファイルとシンボリックリンクを Git ルート相対の引数として受け取る。
標準入力は使わない。手動フックはファイル名の引数なしでプロジェクト全体を検査する。
実行時の cwd は Git ルートなので、`pipeline.toml` はそこか上位に必要。
独自ルールセットも参照可能にする。Git ルートの下にあるプロジェクトは発見できない。
`-` で始まるファイル名は引数解析で拒否され（終了コード `2`）、コミットを止める。

緊急時は `SKIP=pipeline-init-check git commit` で通常フックだけをスキップできる。
`git commit --no-verify` は Git フックを迂回するため、許可するかはチームで決める。
CLI 故障時の NFR-001 復旧手順は、設定からフックの項目を削除するか、
`pre-commit uninstall` を実行すること。修復後に戻す。

### GitHub Actions

[ワークフロー例](examples/github-actions/pipeline-init.yml) を利用先の
`.github/workflows/` にコピーする。この場所では無効で、既存 CI は変更しない。
Git ルートから上位に設定を発見できる構成にする。
checkout と setup-uv は既存 CI と同じ SHA・版コメントに固定してあり、更新時も固定を保つ。
PR ジョブは全履歴を取得し、`github.base_ref` を `env` の `BASE_REF` に渡す。
シェルのスクリプトへ式を直接埋め込まない。毎週・手動のジョブは全件を検査する。
次の同等コマンドは Bash で実行し、`BASE_REF` に PR の取り込み先ブランチ名を設定する。
`pipefail` により diff の失敗も検査を止める。

```sh
set -o pipefail
git diff --name-only -z --diff-filter=d "origin/${BASE_REF}...HEAD" | \
  uvx pipeline-init check --stdin -z
uvx pipeline-init check --all
```

バージョンを指定しない場合は最新リリースを追従する。再現性のため、
`uvx pipeline-init@1.0.1` でバージョンを固定する。
変更ファイルのテストは一時 Git リポジトリの diff を
`python -B -m pipeline_init check --stdin -z` に渡す。
正常名は `0`、違反名は `1` で終了し、削除済みの違反名は除外される。
リモートからの導入と Actions の実行にはネットワークが必要で、ローカル同等テストでは
そのサービス自体を検証しない。

### Perforce

[submit_trigger.py](examples/perforce/submit_trigger.py) をサーバーにコピーし、
Python 3.11 以上と CLI を用意する。次の折り返しを空白でつなぎ、
triggers テーブルの1行として登録する:

```text
pipeline-init change-submit //depot/game/...
  "python3 /opt/triggers/submit_trigger.py --changelist %changelist%
  --depot-root //depot/game/ --project-dir /opt/pipeline-project"
```

先頭フィールドの `pipeline-init` はトリガー名、第2フィールドは `change-submit` の種別。
サーバーにワークスペースは不要。`/opt/pipeline-project` に `pipeline.toml` と
独自ルールセットのコピーを置く。名前だけを調べるので、対象ファイルの実体は不要。
`p4 -G describe -s <changelist>` の全 marshal レコードを読み、
`delete`・`move/delete`・`purge`・`archive` を除外する。
`//depot/game/` のパス要素単位の接頭辞だけを採用し、`//depot/game2/` は採用しない。
ルートは `//` で始める。末尾の `/` と `...` は省略可能。
照合は大文字・小文字を区別する。区別しないサーバーでも、サーバーが保存する表記に合わせる。
depot パスの `%40`・`%23`・`%2A`・`%25` だけを1回復号してから照合し、相対パスを作る
（`%2540` は `%40` になる）。
接頭辞を除いた `/` 区切りの相対パスを NUL 区切りで
`pipeline-init check --stdin -z` に渡し、プロジェクトフォルダを cwd とする。
名前に改行があっても1件として保持する。NUL は depot のファイル名に含められない。

`--p4` の既定値は `p4`、`--pipeline-init` は `pipeline-init`。
両方とも Windows を含め POSIX 形式の `shlex` で分割し、シェルを使わず引数リストで起動する。
手動実行やラッパー内では `--p4 "p4 -p <port> -u svc_pipeline"` や
`--pipeline-init "uvx pipeline-init@1.0.1"` のようなコマンド文字列を指定できる。
検証したサーバーでは、試した 2 通りの書き方（単一引用符、バックスラッシュでエスケープした二重引用符）では、
トリガーテーブルの引数値に空白を含められなかった。Perforce の `%quote%` トリガー変数は試していない。
回避策として、`--p4` と `--pipeline-init` には、空白のない実行可能なラッパーのパスを指定する
（shebang 行、実行権限、`p4` や `uvx` の絶対パスが必要）。ラッパー内で
`p4 -p <port> -u svc_pipeline "$@"` を実行できる。`uvx pipeline-init@1.0.1 "$@"` を実行するラッパーは
サーバー上では **未検証** で、初回の `uvx` が `--timeout` を超えると全ての送信が拒否される。
インストール済みの `pipeline-init` を絶対パスで指定するほうがよい。`%serverport%` の展開自体は未検証で、
検証したラッパーはポートを固定した。
認証：検証したサーバーはログインを要求し（セキュリティレベル 1）、トリガーの `p4` は `p4d` の環境から
継承した `P4TICKETS` でチケットを見つけた。有効なままのチケットを持つ専用サービスユーザーを使う
（例：Timeout が無制限のグループ）。期限切れの挙動とこの助言は未検証。トリガーは失敗時に拒否する
側へ倒れるため、チケットが期限切れ・無効になると、トリガー対象パスの全ての送信が、更新するか
トリガーの行を消すまで拒否される。
`--timeout SECONDS` は各子プロセスに適用する正の有限秒数で、既定値は `60`。
タイムアウト時は送信を拒否する。検査側は環境変数を継承し、`PYTHONUTF8=1` を設定する。
ファイルなし・無視する操作だけ・検査の終了 `0` は送信を許可する。
無視しないファイルがあり、ルートに1件も一致しない場合は、ルートの設定不備として拒否する。
終了 `1` は標準出力へ結果を表示して拒否する。
その他の終了値・コマンド不在・p4 失敗・marshal 不正も、
`pipeline-init trigger:` で始まる1行の診断を出して拒否する。
describe のエラーレコードは data を1行にして200文字まで表示し、
p4 の終了値が非ゼロなら標準エラー出力の先頭行がある場合に表示する。
NFR-001 の緊急復旧では、管理者が CLI 修復までトリガー行を削除する。

テストは `python -B` で偽 p4 を起動し、実際の `marshal.dumps` 出力を使う。
depot ファイルのない一時プロジェクトで実 CLI も起動する。
2026-12-22、PyPI公開済みの1.0.0 wheelと `main` d674da8のトリガーを使い、
macOS arm64上の使い捨てローカルHelix Core 2026.2サーバーで1回確認した。
正常な送信、命名違反の拒否、正常・不正ファイルの混在、削除のみの変更、トリガーパスの対象外、
コマンド不在時の拒否、トリガー削除による復旧を確認済み。[Perforce検証記録](docs/dcc-check.md#perforce-check)を参照。
本番環境、LDAP/SSO、他のサーバーバージョン、Windows、大文字・小文字を区別しないサーバー、
非ASCII名、非常に大きな変更は未検証。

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
作業用フォルダから実行する:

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
フォルダとシンボリックリンクは数えない。
ゼロ埋めの桁数にかかわらず、版を整数として比較し、最大値に1を足す。
パスは現在のフォルダからの相対パスまたは絶対パスで指定する。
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
設定・ルールセットの問題（ファイル名テンプレートに版トークンがない場合を含む）なら `3`、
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

`project.schema.json` が存在しない作業用フォルダで実行する:

```sh
pipeline-init schema project --output project.schema.json
pipeline-init schema ruleset
pipeline-init --format json schema project
```

`schema NAME` は `project` または `ruleset` の同梱Draft 2020-12文書を出力する。
`--output` がなければ、どちらの出力形式でもエンベロープなしでスキーマそのものを表示する。
`--output FILE` はUTF-8・LF改行で保存し、`Wrote <path>` と表示する。
JSONモードでは通常のエンベロープの `result` に `name`・`path` を返す。
相対パスの起点は現在のフォルダ。親フォルダは作成せず、不足していれば終了コード `2`。
フォルダやリンク切れを含む既存の保存先は拒否する（終了コード `4`）。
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
カレントフォルダにある配布パッケージからアダプターをインポートする可能性がある。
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

Houdini のパッケージは Houdini 22.0.508 の `hython` で確認済み。`JOB` と `PIPELINE_INIT_PROJECT` は
プロジェクトの根を指し、プロジェクトを移動して `HOUDINI_PACKAGE_DIR` を直せば、追従する。
変数は実プロセスの環境に必要。`houdini.env` に設定してもパッケージは読み込まれない。
Steam版GUIは、端末の環境変数が届かず、試したSteam起動オプションも失敗したため確認待ち。
Blender 4.5.3 LTSのバックグラウンド実行では、PyPI公開済みの1.0.0 wheelで生成ファイル、
相対フォルダパス、起動スクリプトがないこと、`use_relative_paths` が変わらないことを確認した。
JSONを読む実際のアドオン・ツールは未検証で、同梱もしていない。JSON単体ではBlenderを設定しない。
Unreal Engine 5.5.4のスモークとアダプター出力は、2026-12-26にmacOSの1台でリリースブランチからビルドした1.0.1 wheelを使い、ヘッドレスで確認した。5.4、GUIセッション、下流ツールによるJSONの読み込みは未検証。
Houdini 20.5とHoudiniのGUIセッションは確認待ち。
[アダプター出力の手動確認](docs/dcc-check.md#adapter-output-check)を参照。

`init` は既存の出力先を拒否し、`--dry-run` は同じ順序の作成予定を表示する。
`--add-missing` は `pipeline.toml` 内で有効なDCCを使い、不足するフォルダとアダプターファイルを追加する。
編集済みを含む既存の通常ファイルは保持する。出力先のシンボリックリンクとフォルダは競合になる。

## Python API

クイックスタート後、`sample-game` を含むフォルダから実行する（先に `cd ..` する）。
`load()` は開始フォルダとその親から、最も近い通常ファイルの `pipeline.toml` を探す。
`parse()` はパスの最後の要素を解析する。版を含め、トークンの値は文字列で扱う。

```sh
uv run --no-project --with pipeline-init python - <<'PYTHON'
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
- `check [--ruleset RULESET] PATH...`: 1つ以上のファイルパスを書き換えずに検査。現在のフォルダから親へ設定を探索する。パスは現在のフォルダからの相対パスまたは絶対パスで、ファイルは存在しなくてもよい。フォルダとプロジェクト外のパスは拒否する。
- `doctor [PATH] [--ruleset R]`: 書き込まずに診断。PATHの既定値は `.`。
- `schema {project,ruleset} [--output FILE]`: スキーマを表示、または新規ファイルへ保存。
- `bump PATH [--apply] [--ruleset R]`: 次の版のパスを表示。`--apply` でコピーを作成。
- `check --stdin`: 標準入力から改行区切りでファイルパスを読む。各行末のCRを1つ除き、空の項目を読み飛ばす。PATH・`--all` との併用不可。
- `check --stdin -z`: 改行の代わりにNUL区切りでパスを読む。`-z` は `--stdin` が必須。
- `check --all`: 見つかったルートからプロジェクトのファイルを検査。隠しフォルダ・除外対象・フォルダへのシンボリックリンクには入らない。一覧を取得できないフォルダがあれば終了コード `3`。PATH・`--stdin` との併用不可。
- `--name NAME`: プロジェクト名を指定。
- `--ruleset RULESET`: `game-ue`・`generic` またはTOMLファイルのパスを指定。
- `--dcc NAME`: `houdini`・`unreal`・`blender` または検出されたアダプターを設定内で有効にする。複数指定する場合は繰り返す。
- `--dry-run`: 書き込まずに作成予定のパスを表示。
- `--add-missing`: 既存プロジェクトに不足するルールセット・アダプターのフォルダとアダプターファイルを追加し、既存の通常ファイルは保持。`pipeline.toml` は変更しない。任意の `--ruleset` で読み込むルールセットを指定できるが、その名前は `project.ruleset` と一致する必要がある。`--name` と `--dcc` は併用不可。
- `--format {human,json}`: 共通オプション。既定値は `human`。翻訳対象は通常出力のみ。
- `PIPELINE_INIT_LANG=en|ja`: 通常出力の言語を選択する環境変数。[言語](#言語)を参照。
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
- ルールセットはUTF-8で64 KiB、トークン64件、テンプレート64件、除外パターン256件、配置フォルダ512件、placementエントリー512件、各列挙トークンの値256件を上限とする。トークン正規表現の実行時間の対策はベストエフォート。
- 読み込んだ設定とルールセットは変更できない。DCCとツールの入れ子の設定も対象。
- 脆弱性の報告は [SECURITY.md](SECURITY.md)（英語）に従う。公開のIssueではなく、非公開の報告を使う。

## 設計

対象範囲・構成・実装済みの契約は[設計書](docs/design.md)を参照。

## 開発

DCC 同梱 Python での手動検証は [DCC 受け入れ確認](docs/dcc-check.md) を参照。

前提: uvとPython 3.11以上。リポジトリのルートから実行する。

```sh
uv sync
uv run pytest -q
uv run pytest --cov --cov-report=term-missing --cov-report=json
uv run python scripts/coverage_gate.py coverage.json --lines 90 --branches 80
uv run ruff check .
uv run ruff format --check
uv run mypy
```

## ライセンス

[MIT](LICENSE) © 2026 Naoki Kaneko。
