from pathlib import PurePosixPath

from pipeline_init.adapters._json import render_json
from pipeline_init.registry import AdapterContext, OutputFile


class BlenderAdapter:
    name = "blender"

    def default_folders(self) -> tuple[str, ...]:
        return ("blender/libraries", "blender/textures")

    def rule_defaults(self) -> dict[str, object]:
        return {"relative_paths": True}

    def output_files(self, context: AdapterContext) -> tuple[OutputFile, ...]:
        data = {
            "format": "pipeline-init-blender",
            "version": "1.0",
            "project": context.project_name,
            "relative_paths": self.rule_defaults()["relative_paths"],
            "folders": {PurePosixPath(folder).name: folder for folder in self.default_folders()},
        }
        return (OutputFile("blender/pipeline-init.json", render_json(data)),)


def factory() -> BlenderAdapter:
    return BlenderAdapter()
