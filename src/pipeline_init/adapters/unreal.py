from pipeline_init.adapters._json import render_json
from pipeline_init.registry import AdapterContext, OutputFile


class UnrealAdapter:
    name = "unreal"

    def default_folders(self) -> tuple[str, ...]:
        return (
            "Config",
            "Content/Blueprints",
            "Content/Characters",
            "Content/Environments",
            "Content/Materials",
            "Content/Props",
            "Content/Textures",
        )

    def rule_defaults(self) -> dict[str, object]:
        return {
            "asset_prefixes": {
                "static_mesh": "SM_",
                "skeletal_mesh": "SK_",
                "texture": "T_",
                "material": "M_",
                "material_instance": "MI_",
                "blueprint": "BP_",
            },
            "content_root": "Content",
        }

    def output_files(self, context: AdapterContext) -> tuple[OutputFile, ...]:
        defaults = self.rule_defaults()
        content_root = str(defaults["content_root"])
        data = {
            "format": "pipeline-init-unreal",
            "version": "1.0",
            "project": context.project_name,
            "content_root": content_root,
            "content_folders": [
                folder for folder in self.default_folders() if folder.startswith(content_root + "/")
            ],
            "asset_prefixes": defaults["asset_prefixes"],
        }
        return (OutputFile("Config/pipeline-init-unreal.json", render_json(data)),)


def factory() -> UnrealAdapter:
    return UnrealAdapter()
