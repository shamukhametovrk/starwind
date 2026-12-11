from pathlib import Path

from mkdocs.structure.files import File, Files


def on_files(files: Files, config, **kwargs):
    config_dir = Path(config.config_file_path).resolve().parent
    spec_path = config_dir / "backend" / "openapi.yaml"

    if not spec_path.is_file():
        raise FileNotFoundError(f"OpenAPI specification not found: {spec_path}")

    files.append(
        File.generated(
            config,
            "architecture/openapi.yaml",
            abs_src_path=str(spec_path),
        )
    )
    return files
