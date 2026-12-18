from pipeline_init.adapters._json import render_json
from pipeline_init.registry import AdapterContext, OutputFile


class HoudiniAdapter:
    name = "houdini"

    def default_folders(self) -> tuple[str, ...]:
        return ("houdini/packages",)

    def rule_defaults(self) -> dict[str, object]:
        return {"project_variable": "JOB"}

    def output_files(self, context: AdapterContext) -> tuple[OutputFile, ...]:
        data = {
            "enable": True,
            "env": [
                {"JOB": "$HOUDINI_PACKAGE_PATH/../.."},
                {"PIPELINE_INIT_PROJECT": "$HOUDINI_PACKAGE_PATH/../.."},
                {"PIPELINE_INIT_NAME": context.project_name},
            ],
        }
        return (OutputFile("houdini/packages/pipeline_init.json", render_json(data)),)


def factory() -> HoudiniAdapter:
    return HoudiniAdapter()
