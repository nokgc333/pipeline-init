# pipeline-init
[English](README.md) | 日本語

![CI](https://github.com/nokgc333/pipeline-init/actions/workflows/ci.yml/badge.svg)

ゲーム制作のパイプライン向けに、プロジェクトの雛形づくり・命名規則の検査・安全な版の繰り上げを行うCLIです（Unreal Engine・Houdini・Blender）。

## 状態

プレアルファ。リポジトリの土台のみで、利用できる機能はまだない。
現在のパッケージは `__version__` のみを公開し、CLIの入口は未実装。
v1.0は2026年12月下旬を予定。

## 予定する機能

- `init`: 規則セットからフォルダ構成とプロジェクト設定を作成。
- `check`: 命名・配置の違反と修正候補を表示。
- `bump`: 次の版をプレビューし、明示的な適用時にファイルをコピー。
- 後続のパイプラインツールが共通で読むプロジェクト設定 `pipeline.toml`。
- Houdini・Unreal Engine・Blender向けのDCCアダプター。Mayaは後から追加可能。

## 設計

対象範囲・構成・予定するインターフェースは[設計書](docs/design.md)を参照。

## 開発

前提: [uv](https://docs.astral.sh/uv/) と Python 3.11以上。

```sh
uv sync
uv run pytest
uv run ruff check
uv run mypy
```

## ライセンス

[MIT](LICENSE) © 2026 Naoki Kaneko。
