"""Strict JSON configuration. Manufacturing dimensions never scale with envelope."""

from dataclasses import asdict, dataclass, fields, replace
import json
import math
from pathlib import Path

from .hardware import FRONT_HARDWARE_MM, REAR_HARDWARE_MM
from .visuals.settings import Projection, projection_errors, projection_from_dict

from .model import Issue, ValidationReport, canonical, safe_id


@dataclass(frozen=True)
class Envelope:
    width_mm: float = 1000
    height_mm: float = 1000
    depth_mm: float = 200


@dataclass(frozen=True)
class Material:
    nominal_mm: float = 6
    measured_mm: float = 6
    measurement_status: str = "assumed_unmeasured"
    clearance_mm: float = 0.2
    grade: str | None = None
    finish: str | None = None


@dataclass(frozen=True)
class Grid:
    pitch_x_mm: float = 50
    pitch_y_mm: float = 25 * math.sqrt(3)
    offset_mm: float = 25
    origin_x_mm: float = 0
    origin_y_mm: float = 0
    hole_diameter_mm: float = 6.5
    edge_margin_mm: float = 15


@dataclass(frozen=True)
class Backplate:
    sides: int = 8
    rotation_deg: float = 22.5


@dataclass(frozen=True)
class ModuleRecipe:
    length_mm: float = 300
    spine_separation_mm: float = 60
    spine_height_mm: float = 80
    joint_datum_mm: float = 45
    rib_top_mm: float = 116
    rib_bottom_mm: float = 10
    stations_mm: tuple = (70, 130, 190, 250)
    rib_widths_mm: tuple = (130, 160, 190, 160)


@dataclass(frozen=True)
class Mounting:
    rear_clearance_mm: float = 10
    hardware_outward_mm: float = 12
    washer_radius_mm: float = 9
    root_half_span_mm: float = 25 * math.sqrt(3)
    # None keeps the historical grid-hole search. A number is the bolt centre's
    # distance from the piece exterior: positive outside, negative inside.
    bolt_edge_offset_mm: float | None = None


@dataclass(frozen=True)
class ModulePlacement:
    module_id: str = "m1"
    x_mm: float = 25
    y_mm: float = 0
    angle_deg: float = 0
    rib_order: tuple = (0, 1, 2, 3)
    station_indices: tuple = (0, 1, 2, 3)
    spine_instance_ids: tuple[str, ...] = ()
    closure_instance_id: str | None = None
    rib_instance_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class CuttingBed:
    width_mm: float
    height_mm: float
    spacing_mm: float = 5


@dataclass(frozen=True)
class RadialWeave:
    radius_mm: float = 300
    amplitude_mm: float = 65
    opening_radius_mm: float = 180
    lobes: int = 3
    ribs_per_module: int = 9
    rotation_deg: float = 90
    rib_permutation: tuple = (0, 1, 2, 3, 4, 5, 6, 7, 8)


@dataclass(frozen=True)
class CreatureMask:
    limb_count: int = 4
    cavity_count: int = 6
    ribs_per_limb: int = 6
    shell_layers: int = 6
    limb_layers: int = 4
    limb_reach: float = 1.0
    limb_width: float = 1.0
    rib_height_mm: float = 65.0
    asymmetry: float = 0.08
    scale: float = 1.0
    curl: float = 1.0
    posture: str = "rest"
    hollow: bool = False


@dataclass(frozen=True)
class Organism:
    arrangement: str = "whorl"
    focal_count: int = 6
    branching: int = 2
    anatomy_phase_deg: float = 0.0
    phase_deg: float = 17.0
    spread: float = 1.0
    symmetry: str = "rotational"
    complexity: int = 0
    secondary_lobes: int | None = None
    channels: int | None = None
    segmentation: int | None = None
    curvature: float = 1.0
    taper: float = 1.0
    swelling: float = 1.0
    angularity: float = 0.0
    asymmetry: float = 0.12


@dataclass(frozen=True)
class Mandala:
    petals: int = 6
    tiers: int = 3
    petal_width: float = 1.0
    pointedness: float = 0.7
    twist: float = 0.35
    counter_twist: bool = False
    openwork: int = 2
    rosette: float = 1.0
    rotation_deg: float = 0.0
    profile: str = "dome"


@dataclass(frozen=True)
class Moth:
    wing_lift: float = 0.35
    tail: float = 0.75
    scallop: float = 0.5
    lattice: bool = True
    veins: int = 6
    cross_veins: int = 1
    eye_spots: int = 2
    eye_size: float = 1.0
    abdomen: float = 1.0
    segments: int = 7
    antennae: float = 1.0


@dataclass(frozen=True)
class Strata:
    seed: int = 7
    peaks: int = 3
    basins: int = 1
    layers: int = 7
    ruggedness: float = 0.5
    slope: float = 0.9
    hollow: bool = True


@dataclass(frozen=True)
class Shards:
    seed: int = 4
    shards: int = 15
    irregularity: float = 0.5
    focus: float = 0.6
    gap_mm: float = 10.0
    relief: str = "burst"
    facets: float = 0.5
    facet_ribs: int = 1
    cores: float = 0.35


@dataclass(frozen=True)
class Vortex:
    arms: int = 9
    layers: int = 2
    sweep_deg: float = 120.0
    blade_width: float = 0.8
    taper: float = 0.6
    counter: bool = True
    stepped: bool = True
    slits: int = 0
    hub: float = 1.0
    rotation_deg: float = 0.0


@dataclass(frozen=True)
class Moire:
    pattern: str = "swirl"
    layers: int = 2
    pitch_mm: float = 30.0
    bar_mm: float = 12.0
    turn_deg: float = 6.0
    shift_mm: float = 0.0
    spokes: int = 5
    step: float = 0.08
    separation: float = 0.6


@dataclass(frozen=True)
class RibStudy:
    recipe: ModuleRecipe = ModuleRecipe()
    placements: tuple[ModulePlacement, ...] = (ModulePlacement(),)


STYLE_PARAMETERS = {
    "laminar": Organism,
    "layered-creature": CreatureMask,
    "radial-weave": RadialWeave,
    "rib-study": RibStudy,
    "mandala": Mandala,
    "moth": Moth,
    "strata": Strata,
    "shards": Shards,
    "vortex": Vortex,
    "moire": Moire,
}
# Abstract compositions; each plate may use more than two clamps.
ABSTRACT_STYLES = ("strata", "shards", "vortex", "moire")
# Styles made of single plates on tube clamps; they share one assembly pipeline.
PLATE_STYLES = ("laminar", "mandala", "moth", *ABSTRACT_STYLES)
# Styles that always repeat exactly at 120 degrees.
THREEFOLD_STYLES = ("mandala", "vortex")

# (low, high) for floats and integers, or the allowed values. Shared by validation,
# the desktop editor's hints and the documentation test.
FIGURE_LIMITS = {
    "mandala": {
        "petals": (6, 9, 12), "tiers": range(2, 5), "petal_width": (0.75, 1.1),
        "pointedness": (0.0, 1.0), "twist": (-0.6, 0.6), "counter_twist": (False, True),
        "openwork": range(0, 4), "rosette": (0.8, 1.25), "rotation_deg": (-30.0, 30.0),
        "profile": ("dome", "bowl"),
    },
    "moth": {
        "wing_lift": (-0.5, 1.0), "tail": (0.0, 1.0), "scallop": (0.0, 1.0),
        "lattice": (False, True), "veins": range(3, 9), "cross_veins": range(0, 3),
        "eye_spots": range(0, 3), "eye_size": (1.0, 1.4), "abdomen": (0.6, 1.2),
        "segments": range(3, 11), "antennae": (0.0, 1.1),
    },
    "strata": {
        "seed": range(0, 1000), "peaks": range(1, 6), "basins": range(0, 4),
        "layers": range(4, 9), "ruggedness": (0.0, 1.0), "slope": (0.6, 1.5),
        "hollow": (False, True),
    },
    "shards": {
        "seed": range(0, 1000), "shards": range(6, 23), "irregularity": (0.0, 1.0),
        "focus": (0.0, 1.0), "gap_mm": (6.0, 30.0),
        "relief": ("burst", "crater", "wave", "scatter"), "facets": (0.0, 1.0),
        "facet_ribs": range(1, 3), "cores": (0.0, 1.0),
    },
    "vortex": {
        "arms": (3, 6, 9), "layers": range(1, 4), "sweep_deg": (30.0, 150.0),
        "blade_width": (0.5, 1.0), "taper": (0.0, 1.0), "counter": (False, True),
        "stepped": (False, True), "slits": range(0, 6), "hub": (0.8, 1.3),
        "rotation_deg": (-30.0, 30.0),
    },
    "moire": {
        "pattern": ("rings", "waves", "rays", "swirl"), "layers": range(2, 4),
        "pitch_mm": (26.0, 48.0), "bar_mm": (11.0, 18.0), "turn_deg": (0.0, 30.0),
        "shift_mm": (0.0, 80.0), "spokes": range(3, 10), "step": (0.0, 0.2),
        "separation": (0.2, 1.0),
    },
}


# Purchased reusable tie maxima shared by validation and lighting geometry.
LED_TIE_THICKNESS_MM = 1.0
LED_TIE_HEAD_MM = (5.0, 5.0, 3.0)


@dataclass(frozen=True)
class Lighting:
    enabled: bool = False
    strip_width_mm: float = 10
    strip_thickness_mm: float = 2
    led_pitch_mm: float = 16.666667
    clearance_mm: float = 0.5
    segment_leds: int = 1
    max_segments: int = 12
    voltage_v: float = 5
    current_per_led_ma: float = 60
    injection_limit_a: float = 2
    wire_slack_mm: float = 50
    # "backwash": emitters face -Z onto the board/lower artwork beneath the host, so no
    # front observer can see an emitter and the host edge gains a reflected halo.
    # "underside": legacy layout, emitters face +Z into the host underside.
    # "auto": backwash wherever it fits, underside elsewhere (e.g. tight layer stacks).
    emission: str = "auto"
    # Shortest strip accepted where a full segment_leds strip cannot fit; null = fixed.
    min_segment_leds: int | None = None
    # Backwash only: clear space required beneath the strip before the first surface.
    min_throw_mm: float = 10
    # Per-conductor copper resistance (22 AWG ~ 53 mOhm/m); drops count V+ and GND.
    wire_mohm_per_m: float = 53
    max_voltage_drop_pct: float = 8
    # "rails": long strips on curved rails bolted to the board, wires behind it.
    # "clamps": short separate strips clamped to the edges of the artwork.
    # "auto": rails where the design hides enough of them, else clamps.
    layout: str = "auto"
    # Rails only: LEDs in total, and shortest and longest single strip.
    max_leds: int = 180
    min_run_leds: int = 5
    max_run_leds: int = 60
    # Rails only: up to this angle from straight ahead no LED can be seen.
    min_hidden_deg: float = 45


@dataclass(frozen=True)
class DesignConfig:
    schema_version: int = 2
    units: str = "mm"
    style: str = "laminar"
    parameters: Organism | CreatureMask | RadialWeave | (
        RibStudy | Mandala | Moth | Strata | Shards | Vortex | Moire) = Organism()
    envelope: Envelope = Envelope()
    material: Material = Material()
    grid: Grid = Grid()
    backplate: Backplate = Backplate()
    mounting: Mounting = Mounting()
    cutting_bed: CuttingBed | None = None
    lighting: Lighting = Lighting()
    projection: Projection = Projection()

    @property
    def module(self):
        return self.parameters.recipe if isinstance(self.parameters, RibStudy) else ModuleRecipe()

    @property
    def placements(self):
        return self.parameters.placements if isinstance(self.parameters, RibStudy) else ()

    def to_dict(self):
        return asdict(self)


def mounting_settings(mounting):
    """Mounting record stored in manufactured inventories.

    A null bolt-edge offset is omitted so inventories cut before that field
    still match the same placement.
    """
    data = asdict(mounting) if not isinstance(mounting, dict) else dict(mounting)
    if data.get("bolt_edge_offset_mm") is None:
        data.pop("bolt_edge_offset_mm", None)
    return data


def _sculptural_modules(c):
    """Modules that host lighting carriers, known from parameters alone (or None)."""
    p = c.parameters
    try:
        if c.style == "laminar":
            secondary = min(p.complexity, 1) if p.secondary_lobes is None else p.secondary_lobes
            return p.focal_count * (1 + secondary)
        if c.style == "layered-creature":
            return 1 + p.limb_count
        if c.style == "mandala":
            return p.petals * p.tiers + 1
        if c.style == "moth":
            return 5 + 4 * p.lattice + 2 * p.eye_spots
        if c.style == "vortex":
            return p.arms * p.layers + 1
        if c.style == "moire":
            return p.layers
        if c.style == "strata":
            return p.layers
        if c.style == "shards":
            return p.shards
        if c.style == "radial-weave":
            return 12
        return len(p.placements)
    except TypeError:
        return None


def validate_config(c):
    issues = []

    def bad(field, message):
        issues.append(Issue("error", "config", f"{field}: {message}"))

    def numeric(path, value, positive=True):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or (positive and value <= 0)
        ):
            bad(path, "must be finite" + (" and positive" if positive else ""))
            return False
        return True

    if type(c.schema_version) is not int or c.schema_version != 2:
        bad("schema_version", "must be 2; rewrite generation requests using schema-v2")
    if not isinstance(c.style, str) or c.style not in STYLE_PARAMETERS:
        bad("style", "use " + ", ".join(STYLE_PARAMETERS))
    elif type(c.parameters) is not STYLE_PARAMETERS[c.style]:
        bad("parameters", "must match selected style " + c.style)
    if issues:
        return ValidationReport(tuple(issues))
    for message in projection_errors(c.projection):
        issues.append(Issue("error", "config", message))
    light = c.lighting
    if type(light.enabled) is not bool:
        bad("lighting.enabled", "must be boolean")
    for name in ("strip_width_mm", "strip_thickness_mm", "led_pitch_mm", "clearance_mm",
                 "current_per_led_ma", "injection_limit_a", "wire_slack_mm", "min_throw_mm",
                 "wire_mohm_per_m", "max_voltage_drop_pct"):
        numeric("lighting." + name, getattr(light, name))
    for name, lo, hi in (("segment_leds", 1, 20), ("max_segments", 2, 64)):
        value = getattr(light, name)
        if type(value) is not int or not lo <= value <= hi:
            bad("lighting." + name, f"integer {lo}..{hi} required")
    if light.min_segment_leds is not None and (
            type(light.min_segment_leds) is not int or type(light.segment_leds) is not int
            or not 1 <= light.min_segment_leds <= light.segment_leds):
        bad("lighting.min_segment_leds", "null or integer 1..segment_leds required")
    if light.layout not in ("auto", "rails", "clamps"):
        bad("lighting.layout", "use auto, rails or clamps")
    for name, lo, hi in (("max_leds", 10, 1000), ("min_run_leds", 3, 60), ("max_run_leds", 3, 300)):
        value = getattr(light, name)
        if type(value) is not int or not lo <= value <= hi:
            bad("lighting." + name, f"integer {lo}..{hi} required")
    if type(light.min_run_leds) is type(light.max_run_leds) is int and (
            light.min_run_leds > light.max_run_leds):
        bad("lighting.min_run_leds", "must not exceed max_run_leds")
    if numeric("lighting.min_hidden_deg", light.min_hidden_deg, False) and not (
            0 <= light.min_hidden_deg <= 80):
        bad("lighting.min_hidden_deg", "0..80 degrees required")
    if light.emission not in ("auto", "backwash", "underside"):
        bad("lighting.emission", "use auto, backwash or underside")
    if type(light.voltage_v) not in (int, float) or light.voltage_v not in (5, 12, 24):
        bad("lighting.voltage_v", "select 5, 12 or 24 V to match purchased strip")
    shortest = (light.min_segment_leds if type(light.min_segment_leds) is int
                else light.segment_leds)
    if (light.enabled is True and type(shortest) is int
            and type(light.led_pitch_mm) in (int, float)
            and shortest * light.led_pitch_mm < 12):
        bad("lighting", "segment length must be at least 12 mm for two retaining ties")
    if (light.enabled is True and not issues and light.strip_width_mm > 40):
        bad("lighting.strip_width_mm", "carrier clamps support strips up to 40 mm wide")
    stock = c.material.measured_mm
    if light.enabled is True and not issues and isinstance(stock, (int, float)) and stock > 0:
        # Fail during validation, not deep inside carrier placement.
        underside_ok = stock - light.strip_thickness_mm >= LED_TIE_THICKNESS_MM + light.clearance_mm
        backwash_ok = stock >= LED_TIE_HEAD_MM[2] + light.clearance_mm
        if light.emission == "underside" and not underside_ok:
            bad("lighting.strip_thickness_mm", f"underside strips need strip thickness + "
                f"{LED_TIE_THICKNESS_MM:g} mm tie + clearance <= stock {stock:g} mm")
        if light.emission == "backwash" and not backwash_ok:
            bad("material.measured_mm", f"backwash tie heads need stock >= "
                f"{LED_TIE_HEAD_MM[2] + light.clearance_mm:g} mm between tray and host")
        if light.emission == "auto" and not (underside_ok or backwash_ok):
            bad("lighting.strip_thickness_mm", "neither backwash tie heads nor underside "
                "strip + tie fit this stock thickness")
        modules = _sculptural_modules(c)
        if (light.layout == "clamps" and modules is not None and type(light.max_segments) is int
                and light.max_segments < modules):
            bad("lighting.max_segments", f"must be >= {modules}: every sculptural module "
                "receives at least one carrier")
        per_segment = light.segment_leds * light.current_per_led_ma / 1000
        if per_segment > light.injection_limit_a:
            bad("lighting.injection_limit_a", f"one {light.segment_leds}-unit segment draws "
                f"{per_segment:g} A; raise the limit or shorten segment_leds")
    if c.units != "mm":
        bad("units", "must be mm")
    if c.style == "laminar":
        o = c.parameters
        for key, lo, hi in (("focal_count", 3, 9), ("branching", 1, 3), ("complexity", 0, 2)):
            v = getattr(o, key)
            if type(v) is not int or not lo <= v <= hi:
                bad("parameters." + key, f"integer {lo}..{hi} required")
        for key, hi in (("secondary_lobes", 1), ("channels", 3), ("segmentation", 5)):
            v = getattr(o, key)
            if v is not None and (type(v) is not int or not 0 <= v <= hi):
                bad("parameters." + key, f"null or integer 0..{hi} required")
        for key, lo, hi in (
            ("phase_deg", -180, 180),
            ("anatomy_phase_deg", -180, 180),
            ("spread", 0.85, 1.15),
            ("curvature", 0.7, 1.3),
            ("taper", 0.7, 1.3),
            ("swelling", 0.8, 1.2),
            ("angularity", 0, 0.6),
            ("asymmetry", 0, 0.2),
        ):
            v = getattr(o, key)
            if numeric("parameters." + key, v, False) and not lo <= v <= hi:
                bad("parameters." + key, f"range {lo}..{hi} required")
        if o.arrangement not in ("whorl", "bilateral"):
            bad("parameters.arrangement", "use whorl or bilateral")
        if o.symmetry not in ("rotational", "bilateral", "none"):
            bad("parameters.symmetry", "use rotational, bilateral or none")
    if c.style in FIGURE_LIMITS:
        for key, limit in FIGURE_LIMITS[c.style].items():
            value = getattr(c.parameters, key)
            if isinstance(limit, tuple) and len(limit) == 2 and type(limit[0]) is float:
                if numeric("parameters." + key, value, False) and not limit[0] <= value <= limit[1]:
                    bad("parameters." + key, f"range {limit[0]:g}..{limit[1]:g} required")
            elif type(value) is not type(limit[0]) or value not in limit:
                bad("parameters." + key, "use " + ", ".join(str(v) for v in limit))
    if c.style in PLATE_STYLES:
        for key in ("width_mm", "height_mm", "depth_mm"):
            numeric("envelope." + key, getattr(c.envelope, key))
        if issues:
            return ValidationReport(tuple(issues))
        if not (800 <= c.envelope.width_mm <= 1400 and 800 <= c.envelope.height_mm <= 1400):
            bad("envelope", "width and height require 800..1400 mm")
        if not 0.7 <= c.envelope.width_mm / c.envelope.height_mm <= 1.4:
            bad("envelope", "aspect ratio requires 0.7..1.4")
        if not 120 <= c.envelope.depth_mm <= 240:
            bad("envelope.depth_mm", "relief requires 120..240 mm")
    if (c.style in THREEFOLD_STYLES or (c.style == "laminar" and c.parameters.symmetry == "rotational")) and all(isinstance(v, (int, float)) and math.isfinite(v) for v in (c.grid.pitch_x_mm, c.grid.pitch_y_mm, c.grid.offset_mm, c.grid.origin_x_mm, c.grid.origin_y_mm)):
        if c.style == "laminar" and (c.parameters.arrangement != "whorl" or c.parameters.focal_count % 3):
            bad("parameters.symmetry", "exact C3 requires whorl and focal_count divisible by3")
        if (abs(c.grid.pitch_y_mm - c.grid.pitch_x_mm * math.sqrt(3) / 2) > 1e-8
                or abs(c.grid.offset_mm - c.grid.pitch_x_mm / 2) > 1e-8
                or abs(c.grid.origin_x_mm) > 1e-8 or abs(c.grid.origin_y_mm) > 1e-8):
            bad("grid", "exact C3 mounts require origin0 equilateral lattice: pitchY=pitchX*sqrt(3)/2, offset=pitchX/2")
    if (c.style == "laminar" and c.parameters.symmetry == "bilateral"
            and (c.parameters.arrangement != "bilateral"
                 or (type(c.parameters.focal_count) is int and c.parameters.focal_count % 2))):
        bad("parameters.symmetry", "bilateral symmetry requires bilateral arrangement and an "
            "even focal_count (4, 6 or 8)")
    if c.style == "layered-creature" and type(c.parameters.limb_count) is int and c.parameters.limb_count % 2:
        bad("parameters.limb_count", "mirrored creature requires paired limb counts2,4,6")
    if c.style in ("layered-creature", "moth") and all(isinstance(v, (int, float)) and math.isfinite(v) for v in (c.grid.origin_x_mm, c.grid.offset_mm, c.grid.pitch_x_mm)) and c.grid.pitch_x_mm > 0 and (abs(c.grid.origin_x_mm) > 1e-8 or min(abs(c.grid.offset_mm % c.grid.pitch_x_mm), abs(c.grid.offset_mm % c.grid.pitch_x_mm - c.grid.pitch_x_mm / 2)) > 1e-8):
        bad("grid", "mirrored mounts require originX0 and offset0 or pitchX/2")
    if c.style == "layered-creature":
        creature = c.parameters
        count_ranges = {
            "limb_count": (2, 6),
            "cavity_count": (3, 8),
            "ribs_per_limb": (3, 7),
            "shell_layers": (3, 6),
            "limb_layers": (3, 5),
        }
        for field, (lo, hi) in count_ranges.items():
            value = getattr(creature, field)
            if type(value) is not int or not lo <= value <= hi:
                bad("parameters." + field, f"integer {lo}..{hi} required")
        shape_ranges = {
            "scale": (0.9, 1),
            "curl": (0.8, 1.2),
            "limb_reach": (0.85, 1.05),
            "limb_width": (0.9, 1.1),
            "rib_height_mm": (45, 80),
            "asymmetry": (0, 0.15),
        }
        for field, (lo, hi) in shape_ranges.items():
            value = getattr(creature, field)
            if numeric("parameters." + field, value, False) and not lo <= value <= hi:
                bad("parameters." + field, f"range {lo}..{hi} required")
        if issues:
            return ValidationReport(tuple(issues))
        if not 0.9 <= creature.scale <= 1 or not 0.8 <= creature.curl <= 1.2:
            bad("creature", "candidate scale .9..1 and curl .8..1.2 required")
        if type(creature.hollow) is not bool:
            bad("parameters.hollow", "must be true or false")
        if creature.posture not in ("rest", "raised_crown"):
            bad("parameters.posture", "use rest or raised_crown")
        if isinstance(c.material.measured_mm, (int, float)) and isinstance(
                c.material.clearance_mm, (int, float)):
            from .geometry.creature_profiles import rib_spacing_issues
            spacing = rib_spacing_issues(creature, c.material.measured_mm,
                                         c.material.clearance_mm)
            if spacing:
                fits = [n for n in range(3, creature.ribs_per_limb)
                        if not rib_spacing_issues(replace(creature, ribs_per_limb=n),
                                                  c.material.measured_mm,
                                                  c.material.clearance_mm)]
                hint = (f"; ribs_per_limb <= {max(fits)} fits these limbs" if fits
                        else "; raise limb_reach/scale or reduce limb_count")
                bad("parameters.ribs_per_limb", spacing[0] + hint)
        required = (
            c.mounting.rear_clearance_mm
            + (18 + 2 * (creature.shell_layers - 1)) * c.material.measured_mm
            + c.mounting.hardware_outward_mm
        )
        if c.envelope.depth_mm < required:
            bad("envelope.depth_mm", f"creature requires {required:g} mm including hardware")
    if c.style == "radial-weave":
        w = c.parameters
        for key in ("radius_mm", "amplitude_mm", "opening_radius_mm", "rotation_deg"):
            numeric("parameters." + key, getattr(w, key), key != "rotation_deg")
        if issues:
            return ValidationReport(tuple(issues))
        if w.lobes != 3 or type(w.lobes) is not int:
            bad("parameters.lobes", "this candidate family requires 3 lobes / 6 crossings")
        if w.ribs_per_module != 9 or type(w.ribs_per_module) is not int:
            bad("parameters.ribs_per_module", "this candidate family requires 9 ribs per module")
        if not 50 <= w.amplitude_mm <= 80 or not 250 <= w.radius_mm <= 340:
            # Below 50 mm the two strands crowd each other's root pads off the grid.
            bad("parameters.radius_mm", "candidate range is radius 250..340, amplitude 50..80 mm")
        g = c.grid
        equilateral = (all(isinstance(v, (int, float)) and math.isfinite(v)
                           for v in (g.pitch_x_mm, g.pitch_y_mm, g.offset_mm))
                       and abs(g.pitch_y_mm - g.pitch_x_mm * math.sqrt(3) / 2) < 1e-8
                       and abs(g.offset_mm - g.pitch_x_mm / 2) < 1e-8)
        steps = w.rotation_deg / 30
        if equilateral and abs(steps - round(steps)) > 1e-9:
            near = (math.floor(steps) * 30, math.ceil(steps) * 30)
            bad("parameters.rotation_deg", "root pads and end clamps align with the triangular "
                f"grid only at 30 degree steps; use {near[0]:g} or {near[1]:g}")
        if w.opening_radius_mm > w.radius_mm - w.amplitude_mm - 52:
            bad("parameters.opening_radius_mm", "must clear manufactured inner fins and root pads")
        if (
            len(w.rib_permutation) != 9
            or any(type(index) is not int for index in w.rib_permutation)
            or sorted(w.rib_permutation) != list(range(9))
            or any(w.rib_permutation[k] != k for k in (0, 1, 7, 8))
        ):
            bad(
                "parameters.rib_permutation",
                "use integer indices; permute compatible central stations 2..6 only",
            )
    for name in ("envelope", "material", "grid", "backplate", "module", "mounting", "cutting_bed"):
        obj = getattr(c, name)
        if obj is None:
            continue
        for f in fields(obj):
            v = getattr(obj, f.name)
            path = f"{name}.{f.name}"
            if f.name in ("grade", "finish", "measurement_status"):
                continue
            if f.name == "bolt_edge_offset_mm":
                if v is None:
                    continue
                if numeric(path, v, False) and not -60 <= v <= 60:
                    bad(path, "must be within 60 mm of the piece edge; negative is inside")
                continue
            if isinstance(v, tuple):
                for i, item in enumerate(v):
                    numeric(f"{path}[{i}]", item)
            else:
                signed = f.name in (
                    "origin_x_mm",
                    "origin_y_mm",
                    "offset_mm",
                    "rotation_deg",
                    "clearance_mm",
                    "rear_clearance_mm",
                    "hardware_outward_mm",
                    "edge_margin_mm",
                    "spacing_mm",
                )
                if (
                    numeric(path, v, not signed)
                    and signed
                    and f.name not in ("origin_x_mm", "origin_y_mm", "offset_mm", "rotation_deg")
                    and v < 0
                ):
                    bad(path, "must be nonnegative")
    if issues:
        return ValidationReport(tuple(issues))
    if not isinstance(c.backplate.sides, int) or c.backplate.sides < 3:
        bad("backplate.sides", "must be an integer >= 3")
    if c.material.measurement_status not in ("assumed_unmeasured", "measured"):
        bad("material.measurement_status", "must be assumed_unmeasured or measured")
    t = c.material.measured_mm
    m = c.module
    if abs(c.material.nominal_mm - t) > 1:
        bad("material.measured_mm", "more than 1 mm from nominal; verify stock")
    g = c.grid
    if c.mounting.washer_radius_mm <= g.hole_diameter_mm / 2 + 1e-6:
        bad("mounting.washer_radius_mm", "washer needs positive bearing outside the mounting hole")
    nearest = min(
        g.pitch_x_mm,
        g.pitch_y_mm,
        math.hypot(g.pitch_y_mm, min(g.offset_mm % g.pitch_x_mm, (-g.offset_mm) % g.pitch_x_mm)),
    )
    if g.hole_diameter_mm + 2 * g.edge_margin_mm > nearest:
        bad("grid.hole_diameter_mm", "insufficient web between neighbouring hole disks")
    if g.edge_margin_mm < c.mounting.washer_radius_mm - g.hole_diameter_mm / 2:
        bad("grid.edge_margin_mm", "washer would cross backing edge")
    total = (
        c.mounting.rear_clearance_mm
        + c.material.measured_mm * 2
        + (152 if c.style == "radial-weave" else m.rib_top_mm)
        + c.mounting.hardware_outward_mm
    )
    if c.style in ("rib-study", "radial-weave") and c.envelope.depth_mm < total:
        bad("envelope.depth_mm", f"requires at least {total:g} including hardware")
    if not (0 < m.rib_bottom_mm < m.joint_datum_mm < m.spine_height_mm < m.rib_top_mm):
        bad("module.joint_datum_mm", "require bottom < datum < spine height < rib top")
    if m.spine_separation_mm < 4 * (t + c.material.clearance_mm):
        bad("module.spine_separation_mm", "insufficient paired-slot ligament")
    if (
        len(m.stations_mm) < 3
        or tuple(sorted(set(m.stations_mm))) != tuple(m.stations_mm)
        or any(x < 55 or x > m.length_mm - 15 for x in m.stations_mm)
        or any(
            b - a < t + c.material.clearance_mm + 10
            for a, b in zip(m.stations_mm, m.stations_mm[1:])
        )
    ):
        bad("module.length_mm", "stations need root/end margins, unique ascending order and webs")
    if (
        len(m.rib_widths_mm) != len(m.stations_mm)
        or min(m.rib_widths_mm, default=0) < m.spine_separation_mm + 30
    ):
        bad(
            "module.rib_widths_mm", "one compatible profile per station; preserve outside ligaments"
        )
    # M6 head and washer sit in the rear clearance; washer, nyloc nut and one visible
    # thread protrude in front (hardware.py holds the purchased dimensions).
    if not 6.2 <= g.hole_diameter_mm <= 7:
        bad("grid.hole_diameter_mm", "separated-end M6 clamps require board bores 6.2..7 mm")
    if c.mounting.rear_clearance_mm < REAR_HARDWARE_MM:
        bad("mounting.rear_clearance_mm", f"rear M6 head and washer need >= {REAR_HARDWARE_MM:g} mm "
            "between wall and board")
    if c.mounting.hardware_outward_mm < FRONT_HARDWARE_MM:
        bad("mounting.hardware_outward_mm", f"front washer, locking nut and thread need >= "
            f"{FRONT_HARDWARE_MM:g} mm")
    if c.mounting.washer_radius_mm < 9:
        bad("mounting.washer_radius_mm", "M6 end clamps bear on 18 mm OD (DIN 9021) washers; "
            "use 9..15 mm radius")
    if not 40 <= c.mounting.root_half_span_mm <= 55:
        bad("mounting.root_half_span_mm", "candidate root wings support half-span 40..55 mm")
    if c.mounting.washer_radius_mm >= 15:
        bad("mounting.washer_radius_mm", "root wing/tool corridor requires radius <15 mm")
    seen = set()
    for p in c.placements:
        try:
            safe_id(p.module_id)
        except ValueError as e:
            bad("placements.module_id", str(e))
        if p.module_id in seen:
            bad("placements.module_id", "duplicate module ID")
        seen.add(p.module_id)
        for key in ("x_mm", "y_mm", "angle_deg"):
            numeric("placements." + key, getattr(p, key), False)
        chosen = p.rib_instance_ids or p.rib_order
        if (
            len(chosen) != len(p.station_indices)
            or len(chosen) < 3
            or len(set(chosen)) != len(chosen)
            or len(set(p.station_indices)) != len(p.station_indices)
            or any(type(x) is not int or not 0 <= x < len(m.stations_mm) for x in p.station_indices)
            or (
                not p.rib_instance_ids
                and any(type(x) is not int or not 0 <= x < len(m.stations_mm) for x in p.rib_order)
            )
        ):
            bad("placements.rib_order", "need >=3 unique available ribs and stations")
        if p.spine_instance_ids and (
            len(p.spine_instance_ids) != 2 or len(set(p.spine_instance_ids)) != 2
        ):
            bad("placements.spine_instance_ids", "need two unique physical spine IDs")
        for identifier in (
            *p.spine_instance_ids,
            *p.rib_instance_ids,
            *((p.closure_instance_id,) if p.closure_instance_id is not None else ()),
        ):
            try:
                safe_id(identifier)
            except ValueError as e:
                bad("placements.instance_ids", str(e))
    if c.style == "rib-study" and not c.placements:
        bad("placements", "at least one module is required")
    return ValidationReport(tuple(issues))


def _construct(cls, values):
    if not isinstance(values, dict):
        raise ValueError(f"{cls.__name__} must be a JSON object")
    values = dict(values)
    for f in fields(cls):
        if isinstance(f.default, tuple) and f.name in values:
            values[f.name] = tuple(values[f.name])
    return cls(**values)


def _derived_recipe(recipe):
    """Omitted rib widths follow a changed station count (default profile resampled)."""
    if not isinstance(recipe, dict):
        return recipe
    recipe = dict(recipe)
    stations = recipe.get("stations_mm")
    if (isinstance(stations, (list, tuple)) and "rib_widths_mm" not in recipe
            and len(stations) != len(ModuleRecipe.rib_widths_mm) and len(stations) >= 1):
        base = ModuleRecipe.rib_widths_mm
        n = len(stations)
        recipe["rib_widths_mm"] = [
            float(round(base[0] + (max(base) - base[0]) * math.sin(math.pi * (k + 0.5) / n), 6))
            for k in range(n)]
    return recipe


def _derived_placement(placement, stations):
    """Omitted rib_order/station_indices use every recipe station in order."""
    if not isinstance(placement, dict):
        return placement
    placement = dict(placement)
    if stations != 4:
        for key in ("rib_order", "station_indices"):
            placement.setdefault(key, list(range(stations)))
    return placement


def config_from_dict(data):
    if not isinstance(data, dict):
        raise ValueError("config must be a JSON object")
    if ({"organism", "creature", "composition", "module", "placements"} & data.keys()
            or data.get("schema_version", 2) != 2):
        raise ValueError("unsupported old generation request; rewrite using schema-v2 style and "
                         "parameters (see docs/design.md). Saved inventory is not migrated.")
    unknown = set(data) - {f.name for f in fields(DesignConfig)}
    if unknown:
        raise ValueError(f"unknown config fields: {sorted(unknown)}")
    kwargs = dict(data)
    style = kwargs.get("style", "laminar")
    if not isinstance(style, str) or style not in STYLE_PARAMETERS:
        raise ValueError("unknown style; use " + ", ".join(STYLE_PARAMETERS))
    try:
        values = kwargs.get("parameters", {})
        if style == "rib-study":
            if not isinstance(values, dict):
                raise ValueError("parameters must be a JSON object")
            values = dict(values)
            if "recipe" in values:
                values["recipe"] = _construct(ModuleRecipe, _derived_recipe(values["recipe"]))
            stations = len(values["recipe"].stations_mm) if "recipe" in values else 4
            if "placements" in values:
                if not isinstance(values["placements"], (list, tuple)):
                    raise ValueError("parameters.placements must be a JSON list")
                values["placements"] = tuple(
                    _construct(ModulePlacement, _derived_placement(p, stations))
                    for p in values["placements"])
            elif stations != 4:
                values["placements"] = (_construct(ModulePlacement,
                                                   _derived_placement({}, stations)),)
        kwargs["parameters"] = _construct(STYLE_PARAMETERS[style], values)
        for key, cls in {"envelope": Envelope, "material": Material, "grid": Grid,
                         "backplate": Backplate, "mounting": Mounting,
                         "cutting_bed": CuttingBed, "lighting": Lighting,
                         "projection": Projection}.items():
            if key in kwargs and not (key == "cutting_bed" and kwargs[key] is None):
                kwargs[key] = (projection_from_dict(kwargs[key]) if cls is Projection
                               else _construct(cls, kwargs[key]))
        c = DesignConfig(**kwargs)
        report = validate_config(c)
    except (TypeError, KeyError) as e:
        raise ValueError(f"invalid {style} config: {e}") from e
    if not report.digital_valid:
        raise ValueError("; ".join(i.message for i in report.issues))
    canonical(c.to_dict())
    return c


def load_config(path: Path):
    return config_from_dict(json.loads(Path(path).read_text()))
