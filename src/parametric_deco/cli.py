"""Small local CLI; no remote services or laser operation."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys

from .config import STYLE_PARAMETERS, config_from_dict, load_config
from .model import Assembly, Inventory


def main(argv=None):
    parser = argparse.ArgumentParser(prog="parametric-deco")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("styles", help="list styles and their default parameters; see docs/design.md")
    p = commands.add_parser("init", help="write a complete schema-v2 starter configuration")
    p.add_argument("--style", choices=tuple(STYLE_PARAMETERS), default="laminar")
    p.add_argument("--out", type=Path, required=True)
    for name in ("validate", "build", "reconfigure"):
        p = commands.add_parser(name)
        p.add_argument("config", type=Path)
        if name != "validate":
            p.add_argument("--out", type=Path, required=True)
            p.add_argument("--force", action="store_true")
        if name == "reconfigure":
            p.add_argument("--inventory", type=Path, required=True)
    p = commands.add_parser("gui", help="open optional Python desktop live CAD editor")
    p.add_argument("config", type=Path, nargs="?")
    p = commands.add_parser("preview")
    p.add_argument("directory", type=Path)
    p.add_argument("--port", type=int, default=8765)
    p = commands.add_parser("visuals")
    p.add_argument("directory", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--surfaces", choices=("broad", "exterior", "all"))
    p.add_argument(
        "--surface",
        action="append",
        dest="surface_ids",
        help="explicit INSTANCE--SURFACE tile ID; repeat to select faces before packing",
    )
    p.add_argument(
        "--visible-only",
        action="store_true",
        help="select sampled visible broad faces from the configured projector position",
    )
    p.add_argument('--projection-config', type=Path,
                   help='schema-v2 config whose projection settings configure ISF output')
    p.add_argument("--force", action="store_true")
    commands.add_parser("looks", help="list named projection looks for projection.preset")
    p = commands.add_parser("render", help="render the projection as a seamless loop, ready to "
                            "play on one slice")
    p.add_argument("directory", type=Path, help="exported build")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--look", help="use a named look instead of the build's own content")
    p.add_argument("--seconds", type=float, default=8.0,
                   help="loop length; speeds are rounded to whole cycles")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--size", type=int, help="longer side in pixels, at most projector_pixels")
    p.add_argument("--codec", choices=("h264", "prores", "hap", "png"), default="h264")
    p.add_argument("--on-artwork", action="store_true",
                   help="show the light on the plywood for a preview instead of projector content")
    p.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "gui":
            from .desktop import main as desktop_main
            return desktop_main([str(args.config)] if args.config else [])
        if args.command == "styles":
            print(json.dumps([{"style": style, "parameters": config_from_dict(
                {"style": style}).to_dict()["parameters"]} for style in STYLE_PARAMETERS], indent=2))
            return 0
        if args.command == "init":
            config = config_from_dict({"style": args.style})
            with args.out.open("x") as stream:
                stream.write(json.dumps(config.to_dict(), indent=2) + "\n")
            print(str(args.out))
            return 0
        if args.command == "looks":
            from .visuals.presets import PRESETS, names_parts
            for name, data in PRESETS.items():
                layers = [data, *data.get("layers", ())]
                print(f"{name}: " + " + ".join(layer.get("effect", "pulse") for layer in layers)
                      + (" (names parts of its own design)" if names_parts(name) else ""))
            return 0
        if args.command == "render":
            from .visuals.software import render_loop

            settings = None
            if args.look:
                from .visuals.presets import names_parts, preset_settings
                from .visuals.settings import projection_from_dict
                if names_parts(args.look):
                    raise ValueError(f"--look: {args.look} needs its own data images; set "
                                     "projection.preset in the config and build again")
                settings = projection_from_dict(preset_settings(args.look))
            print(json.dumps(render_loop(
                args.directory, args.out, seconds=args.seconds, fps=args.fps, longest=args.size,
                codec=args.codec, settings=settings, on_artwork=args.on_artwork,
                force=args.force), indent=2))
            return 0
        if args.command == "preview":
            directory = args.directory.resolve()
            if not (directory / "preview/index.html").is_file():
                raise ValueError("preview: directory must contain a generated preview/index.html")
            server = ThreadingHTTPServer(
                ("127.0.0.1", args.port),
                partial(SimpleHTTPRequestHandler, directory=str(directory)),
            )
            print(f"Preview: http://127.0.0.1:{server.server_port}/preview/", flush=True)
            try:
                server.serve_forever()
            finally:
                server.server_close()
            return 0
        if args.command == "visuals":
            from .visuals.atlas import atlas_for
            from .visuals.isf import export_isf_resources, export_projector_map

            assembly = Assembly.from_dict(
                json.loads((args.directory / "assembly.json").read_text())
            )
            settings = load_config(args.projection_config).projection if args.projection_config else None
            if settings is None and (args.directory / 'projection/projection.json').exists():
                from .visuals.settings import projection_from_dict
                settings = projection_from_dict(json.loads(
                    (args.directory / 'projection/projection.json').read_text()))
            if settings is None:
                from .visuals.settings import Projection
                settings = Projection(atlas_width=2048, atlas_height=2048)
            selected = args.surface_ids
            if args.visible_only:
                if selected:
                    raise ValueError("choose --visible-only or explicit --surface")
                from .visuals.visibility import projection_visibility

                selected = projection_visibility(
                    assembly, settings.projector_mm)["recommended_surface_ids"]
            atlas = atlas_for(assembly, settings, width=args.width, height=args.height,
                              surfaces=args.surfaces, surface_ids=selected)
            result = export_isf_resources(atlas, args.out, force=args.force, projection=settings)
            export_projector_map(assembly, atlas, settings, args.out)
            print(json.dumps({"files": len(result.paths), "out": str(args.out)}))
            return 0
        from .assembly import assemble

        config = load_config(args.config)
        inventory = Inventory.load(args.inventory) if args.command == "reconfigure" else None
        build = assemble(config, inventory)
        if args.command == "validate":
            print(json.dumps(build.report.to_dict(), indent=2))
            return 0 if build.report.digital_valid else 1
        from .export.manifest import export_build

        result = export_build(build, args.out, force=args.force)
        print(
            json.dumps(
                {"out": str(args.out), "files": len(result.paths), "warnings": result.warnings},
                indent=2,
            )
        )
        return 0
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"parametric-deco: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
