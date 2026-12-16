from pathlib import Path

import pytest

import pipeline_init
from pipeline_init.config.rulesets import (
    BUNDLED_RULESETS,
    Ruleset,
    RulesetError,
    is_ruleset_path,
    load_bundled_ruleset,
    resolve_ruleset,
)


@pytest.mark.parametrize("name", [pytest.param(name, id=name) for name in BUNDLED_RULESETS])
def test_load_bundled_ruleset(name: str) -> None:
    ruleset: Ruleset = load_bundled_ruleset(name)
    assert ruleset.name == name
    assert ruleset.version == "0.4.0"


def test_bundled_templates() -> None:
    assert load_bundled_ruleset("game-ue").templates["file"].parse("chair_model_v003.blend") == {
        "asset": "chair",
        "task": "model",
        "version": "003",
        "ext": "blend",
    }
    assert load_bundled_ruleset("generic").templates["file"].parse("tree_v001.png") == {
        "asset": "tree",
        "version": "001",
        "ext": "png",
    }


def test_bundled_files() -> None:
    directory: Path = Path(pipeline_init.__file__).parent / "rulesets"
    assert sorted(path.stem for path in directory.glob("*.toml")) == sorted(BUNDLED_RULESETS)


def test_unknown_bundled_ruleset() -> None:
    with pytest.raises(RulesetError) as error:
        load_bundled_ruleset("game")
    assert error.value.location == "ruleset"
    assert "game-ue, generic" in str(error.value)


@pytest.mark.parametrize(
    "value, expected",
    [
        pytest.param("a.toml", True, id="toml"),
        pytest.param("dir/x", True, id="slash"),
        pytest.param("dir\\x", True, id="backslash"),
        pytest.param("game-ue", False, id="game-ue"),
        pytest.param("generic", False, id="generic"),
    ],
)
def test_is_ruleset_path(value: str, expected: bool) -> None:
    assert is_ruleset_path(value) is expected


def test_resolve_ruleset(tmp_path: Path) -> None:
    assert resolve_ruleset("game-ue").name == "game-ue"
    with pytest.raises(RulesetError) as error:
        resolve_ruleset(str(tmp_path / "missing.toml"))
    assert error.value.location == "file"
    path: Path = tmp_path / "custom.toml"
    path.write_text(
        '[ruleset]\nname = "custom"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}"\n',
        encoding="utf-8",
    )
    assert resolve_ruleset(str(path)).name == "custom"


@pytest.mark.parametrize(
    "name, folders",
    [
        pytest.param(
            "game-ue",
            (
                "assets/characters",
                "assets/props",
                "assets/environments",
                "source",
                "exports",
                "renders",
                "docs",
            ),
            id="game-ue",
        ),
        pytest.param("generic", ("assets", "exports", "docs"), id="generic"),
    ],
)
def test_bundled_folders(name: str, folders: tuple[str, ...]) -> None:
    assert load_bundled_ruleset(name).folders == folders


def test_bundled_placement() -> None:
    ruleset = load_bundled_ruleset("game-ue")
    asset_extensions = ("blend", "hip", "fbx", "usd", "abc")
    assert ruleset.placement == {
        "assets/characters": asset_extensions,
        "assets/props": asset_extensions,
        "assets/environments": asset_extensions,
        "source": ("blend", "hip"),
        "exports": ("fbx", "usd", "abc"),
        "renders": ("png",),
    }
    for folder, extensions in ruleset.placement.items():
        assert ruleset.allowed_extensions(folder) == extensions
        assert ruleset.allowed_extensions(f"{folder}/nested") == extensions
    assert ruleset.allowed_extensions("docs") is None
    generic = load_bundled_ruleset("generic")
    assert generic.placement == {
        "assets": ("blend", "hip", "fbx", "usd", "abc", "png"),
        "exports": ("fbx", "usd", "abc", "png"),
    }
    for folder, extensions in generic.placement.items():
        assert generic.allowed_extensions(folder) == extensions
        assert generic.allowed_extensions(f"{folder}/nested") == extensions
    assert generic.allowed_extensions("docs") is None


@pytest.mark.parametrize("name", ["game-ue", "generic"])
def test_bundled_exclusions(name: str) -> None:
    ruleset = load_bundled_ruleset(name)
    assert ruleset.exclude == ("**/backup/**", "*.blend1")
    assert ruleset.is_excluded("backup") is True
    assert ruleset.is_excluded("assets/backup/crate.blend") is True
    assert ruleset.is_excluded("assets/crate.blend1") is True
    assert ruleset.is_excluded("assets/crate.blend") is False
