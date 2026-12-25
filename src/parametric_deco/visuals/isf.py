"""ISF sources and PNG data, without an invented proprietary Wire patch schema."""

from dataclasses import asdict, replace
from hashlib import sha256
from importlib import resources
import json
import math
from pathlib import Path
import shutil
import tempfile

from ..model import ExportResult


def shader_metadata(source):
    start = source.index("/*") + 2
    end = source.index("*/", start)
    data = json.loads(source[start:end])
    if data.get("ISFVSN") != "2":
        raise ValueError("ISFVSN must be 2")
    return data


def pulse_reference(coordinate, edge, time, speed, phase, width):
    w = max(width, 1e-5)
    delta = abs((coordinate - time * speed - phase + 0.5) % 1 - 0.5)

    def smooth(a, b, x):
        t = min(1.0, max(0.0, (x - a) / (b - a)))
        return t * t * (3 - 2 * t)

    result = (1 - smooth(w * 0.5, w, delta)) * (1 - smooth(0.01, 0.04, edge))
    if not math.isfinite(result):
        raise ValueError("nonfinite shader reference")
    return result


def projection_shader(projection):
    from .shader import isf_source
    return isf_source(projection)


def export_projector_map(assembly, atlas, projection, out_dir):
    """Projector-view inputs for the same shader; replaces per-face mapping with one slice."""
    from .projector import generate_projector_map

    images, record = generate_projector_map(
        assembly, atlas, projection.projector_mm, projection.projector_pixels)
    out = Path(out_dir) / "projector"
    out.mkdir(parents=True, exist_ok=True)
    for name, image in images.items():
        image.save(out / {**atlas.manifest["inputs"], "artworkImage": "artwork.png"}[name],
                   compress_level=1)
    (out / "projection.fs").write_text(projection_shader(projection))
    (out / "projection.json").write_text(json.dumps(asdict(projection), indent=2) + "\n")
    (out / "projector.json").write_text(json.dumps(record, indent=2, allow_nan=False) + "\n")
    return record


def export_isf_resources(atlas, out_dir, force=False, *, projection=None):
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()) and not force:
        raise FileExistsError(f"{out}: output exists; use --force")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".deco-visuals-", dir=out.parent) as tmp:
        stage = Path(tmp)
        for name, image in atlas.textures.items():
            image.save(stage / atlas.manifest["inputs"][name], compress_level=0)
        if projection is not None:
            mode = atlas.manifest['surface_selection']['mode']
            projection = replace(projection, atlas_width=atlas.manifest['dimensions'][0],
                                 atlas_height=atlas.manifest['dimensions'][1],
                                 surfaces=mode if mode != 'explicit' else projection.surfaces)
            selection = {**atlas.manifest['surface_selection'],
                         'surface_ids':[tile['tile_id'] for tile in atlas.manifest['tiles']]}
            (stage / 'projection-selection.json').write_text(json.dumps(selection, indent=2)+'\n')
            from .settings import projection_errors
            errors = list(projection_errors(projection))
            if errors:
                raise ValueError('; '.join(errors))
            (stage / 'projection.fs').write_text(projection_shader(projection))
            (stage / 'projection.json').write_text(json.dumps(asdict(projection), indent=2) + '\n')
        for name in ("calibration.fs", "edge-pulse.fs"):
            source = resources.files("parametric_deco.resources").joinpath(name).read_text()
            for entry in shader_metadata(source)["INPUTS"]:
                if entry["TYPE"] == "image" and entry["NAME"] not in atlas.manifest["inputs"]:
                    raise ValueError(f"{name}: missing image input {entry['NAME']}")
            (stage / name).write_text(source)
        (stage / "atlas.json").write_text(
            json.dumps(atlas.manifest, indent=2, allow_nan=False) + "\n"
        )
        out.mkdir(parents=True, exist_ok=True)
        for path in stage.iterdir():
            shutil.copy2(path, out / path.name)
    paths = tuple(sorted(p for p in out.iterdir() if p.is_file()))
    return ExportResult(
        paths,
        (),
        {p.name: sha256(p.read_bytes()).hexdigest() for p in paths},
    )
