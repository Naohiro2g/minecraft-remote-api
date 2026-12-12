"""Generate the CWD ``mc_constants.py`` projection and its typing stub
(wire-format-design §7.2.1, DECISIONS 2026-07-29-04).

This implements 12-python-client/mc-constants-design_ja.md's project-local
CWD generation and ``sys.path`` guarantee from a live ``catalog.get`` fetch.
The projection is intentionally not bundled: since the registry can include
mods, there is no fixed set of "all versions" to ship, so generation only
happens once a live session has a ``catalogHash`` to key it by (see
:meth:`mc_remote.minecraft.Minecraft.sync_constants`).

Only ``block``/``entity``/``particle`` come from the catalog; world
constants (``y_sea`` etc.) are a separate ``hello`` field. The caller folds
those in via ``world_info`` so the generated file still satisfies the
``from mc_constants import block, entity, particle, world_info`` shape the
guide documents.
"""
import keyword
import math
import re

_IDENTIFIER_SUB = re.compile(r"[^0-9A-Za-z_]")
DIMENSION_CONSTANT_KEYS = (
    "y_min",
    "y_max",
    "y_steve_min",
    "y_steve_max",
    "y_ground",
    "y_sea",
    "y_lava",
    "y_cloud",
)


def _to_identifier(name, seen):
    """Turn a catalog id (``"minecraft:oak_log"``, ``"modid:thing"``) or
    world constant key into a valid, collision-resistant Python identifier:
    strip any namespace prefix, upper-case, replace non-identifier characters
    with ``_``. A leading digit gets a ``_`` prefix, a Python-keyword
    collision gets a trailing ``_``, and collisions are disambiguated with a
    numeric suffix rather than silently overwritten."""
    local = name.split(":", 1)[-1]
    ident = _IDENTIFIER_SUB.sub("_", local).upper()
    if not ident or ident[0].isdigit():
        ident = f"_{ident}"
    if keyword.iskeyword(ident.lower()):
        ident = f"{ident}_"
    if ident in seen:
        seen[ident] += 1
        ident = f"{ident}_{seen[ident]}"
    else:
        seen[ident] = 0
    return ident


def _named_ids(catalog_ids):
    """Map catalog IDs to unique Python identifiers, giving ``minecraft:``
    priority over other namespaces when short names collide."""
    seen = {}
    ordered = sorted(
        catalog_ids,
        key=lambda full_id: (0 if full_id.startswith("minecraft:") else 1, full_id),
    )
    return [(_to_identifier(full_id, seen), full_id) for full_id in ordered]


def _is_valid_world_scalar(value):
    if value is None or isinstance(value, (bool, str, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def _coerce_dimension_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    return None


def _normalize_dimension_constants(dimension_constants, *, reserved_world_names=()):
    if not dimension_constants:
        return [], []
    valid_dims = [
        dim_key
        for dim_key in dimension_constants
        if isinstance(dim_key, str) and dim_key
    ]
    named_dimensions = _named_ids(valid_dims)
    seen_world = {name: 0 for name in reserved_world_names}
    world_dimensions = []
    for _dim_ident, dim_key in named_dimensions:
        world_ident = _to_identifier(dim_key, seen_world)
        raw_entry = dimension_constants.get(dim_key)
        entry_map = raw_entry if isinstance(raw_entry, dict) else {}
        if not isinstance(raw_entry, dict) and hasattr(raw_entry, "items"):
            entry_map = dict(raw_entry.items())
        attrs = [
            (key.upper(), _coerce_dimension_number(entry_map.get(key)))
            for key in DIMENSION_CONSTANT_KEYS
        ]
        world_dimensions.append((world_ident, attrs))
    return named_dimensions, world_dimensions


def _stub_scalar_annotation(value):
    if value is None:
        return "int | None"
    if isinstance(value, (bool, int, str)):
        return f"Literal[{value!r}]"
    return "float"


def _normalize_world_info(world_info):
    if not world_info:
        return []
    seen = {}
    entries = []
    for raw_key, value in sorted(world_info.items(), key=lambda item: str(item[0])):
        if not _is_valid_world_scalar(value):
            raise ValueError(f"unsupported world_info value for {raw_key!r}: {type(value).__name__}")
        ident = _to_identifier(str(raw_key), seen)
        entries.append((ident, value))
    return entries


def _class_body(named_ids):
    lines = [f"    {ident} = {full_id!r}" for ident, full_id in named_ids]
    return "\n".join(lines) if lines else "    pass"


def _safe_parameter(name):
    return (
        name.isidentifier()
        and not keyword.iskeyword(name)
        and name != "_MCREMOTE_UNSET"
    )


def _state_builder_body(named_blocks, catalog):
    lines = []
    for ident, block_id in named_blocks:
        properties = sorted(catalog["block"][block_id]["states"])
        lines.append("    @staticmethod")
        if not properties:
            lines.extend((f"    def {ident}():", "        return {}"))
        elif all(_safe_parameter(name) for name in properties):
            params = ", ".join(f"{name}=_MCREMOTE_UNSET" for name in properties)
            lines.extend((f"    def {ident}(*, {params}):", "        state = {}"))
            for name in properties:
                lines.extend(
                    (
                        f"        if {name} is not _MCREMOTE_UNSET:",
                        f"            state[{name!r}] = {name}",
                    )
                )
            lines.append("        return state")
        else:
            # Modded catalogs can legally expose property names that are not
            # Python identifiers. Direct mapping input still supports them.
            lines.extend((f"    def {ident}(**state):", "        return dict(state)"))
        lines.append("")
    return "\n".join(lines).rstrip() if lines else "    pass"


def _literal(values):
    return "Literal[" + ", ".join(repr(value) for value in values) + "]"


def _state_type_name(ident):
    return f"_{ident}_State"


def _stub_state_declaration(ident, entry):
    type_name = _state_type_name(ident)
    states = entry["states"]
    properties = sorted(states)
    if all(_safe_parameter(name) for name in properties):
        lines = [f"class {type_name}(TypedDict, total=False):"]
        lines.extend(
            f"    {name}: {_literal(states[name])}" for name in properties
        )
        if not properties:
            lines.append("    pass")
        return "\n".join(lines)
    fields = ", ".join(
        f"{name!r}: {_literal(states[name])}" for name in properties
    )
    return f"{type_name} = TypedDict({type_name!r}, {{{fields}}}, total=False)"


def _stub_constants_class(name, named_ids, *, typed_blocks=False):
    lines = [f"class {name}:"]
    for ident, full_id in named_ids:
        annotation = (
            f"BlockId[{_state_type_name(ident)}]"
            if typed_blocks
            else f"Literal[{full_id!r}]"
        )
        lines.append(f"    {ident}: {annotation}")
    if len(lines) == 1:
        lines.append("    pass")
    return "\n".join(lines)


def _stub_state_builder(named_blocks, catalog):
    lines = ["class block_state:"]
    for ident, block_id in named_blocks:
        states = catalog["block"][block_id]["states"]
        properties = sorted(states)
        lines.append("    @staticmethod")
        if not properties:
            params = ""
        elif all(_safe_parameter(name) for name in properties):
            params = "*, " + ", ".join(
                f"{name}: {_literal(states[name])} = ..." for name in properties
            )
        else:
            params = "**state: StateScalar"
        lines.append(
            f"    def {ident}({params}) -> {_state_type_name(ident)}: ..."
        )
    if len(lines) == 1:
        lines.append("    pass")
    return "\n".join(lines)


def generate_source(
    catalog,
    mc_version,
    catalog_hash,
    world_info=None,
    dimension_constants=None,
):
    """Build the ``mc_constants.py`` source text for ``catalog`` (a
    :func:`mc_remote.catalog.validate_catalog`-checked ``catalog.get``
    result). ``world_info`` and ``dimension_constants`` fold ``hello`` world
    constants and per-dimension height constants into ``dimension`` and
    ``world_info``."""
    named_blocks = _named_ids(catalog["block"])
    named_entities = _named_ids(catalog["entity"])
    named_particles = _named_ids(catalog["particle"])

    header = (
        "# ==========================================\n"
        "# This file is auto-generated by mc_remote.Minecraft.sync_constants().\n"
        "# Do not edit -- it is regenerated whenever the connected server's\n"
        "# catalogHash changes (a different mc_version or mod registry).\n"
        f"#   mc_version   = {mc_version!r}\n"
        f"#   catalogHash  = {catalog_hash!r}\n"
        f"#   block/entity/particle counts = "
        f"{len(named_blocks)}/{len(named_entities)}/{len(named_particles)}\n"
        "# ==========================================\n\n"
    )

    world_entries = _normalize_world_info(world_info)
    named_dimensions, world_dimensions = _normalize_dimension_constants(
        dimension_constants,
        reserved_world_names=[key for key, _ in world_entries],
    )
    parts = [
        header,
        f"MC_VERSION = {mc_version!r}\n",
        f"CATALOG_HASH = {catalog_hash!r}\n\n\n",
        "_MCREMOTE_UNSET = object()\n\n\n",
        "class block:\n" + _class_body(named_blocks) + "\n\n\n",
        "class block_state:\n"
        + _state_builder_body(named_blocks, catalog)
        + "\n\n\n",
        "class entity:\n" + _class_body(named_entities) + "\n\n\n",
        "class particle:\n" + _class_body(named_particles) + "\n\n\n",
        "class dimension:\n" + _class_body(named_dimensions) + "\n\n\n",
    ]
    world_lines = [f"    {key} = {value!r}" for key, value in world_entries]
    for dim_ident, attrs in world_dimensions:
        if world_lines:
            world_lines.append("")
        world_lines.append(f"    class {dim_ident}:")
        world_lines.extend(f"        {attr} = {val!r}" for attr, val in attrs)
    body = "\n".join(world_lines)
    parts.append("class world_info:\n" + (body or "    pass") + "\n")
    return "".join(parts)


def generate_stub(catalog, world_info=None, dimension_constants=None):
    """Build ``mc_constants.pyi`` with catalog-specific state completion."""
    named_blocks = _named_ids(catalog["block"])
    named_entities = _named_ids(catalog["entity"])
    named_particles = _named_ids(catalog["particle"])
    world_entries = _normalize_world_info(world_info)
    named_dimensions, world_dimensions = _normalize_dimension_constants(
        dimension_constants,
        reserved_world_names=[key for key, _ in world_entries],
    )
    parts = [
        "# Auto-generated by mc_remote.Minecraft.sync_constants().\n",
        "# Do not edit.\n",
        "from typing import Literal, TypedDict\n",
        "from mc_remote.block_value import BlockId, StateScalar\n\n",
        "MC_VERSION: str | None\n",
        "CATALOG_HASH: str | None\n\n",
    ]
    for ident, block_id in named_blocks:
        declaration = _stub_state_declaration(ident, catalog["block"][block_id])
        parts.append(declaration + "\n\n")
    parts.extend(
        (
            _stub_constants_class("block", named_blocks, typed_blocks=True) + "\n\n",
            _stub_state_builder(named_blocks, catalog) + "\n\n",
            _stub_constants_class("entity", named_entities) + "\n\n",
            _stub_constants_class("particle", named_particles) + "\n\n",
            _stub_constants_class("dimension", named_dimensions) + "\n\n",
        )
    )
    parts.append("class world_info:\n")
    if world_entries or world_dimensions:
        for key, value in world_entries:
            parts.append(f"    {key}: {_stub_scalar_annotation(value)}\n")
        for idx, (dim_ident, attrs) in enumerate(world_dimensions):
            if world_entries or idx > 0:
                parts.append("\n")
            parts.append(f"    class {dim_ident}:\n")
            for attr, val in attrs:
                parts.append(f"        {attr}: {_stub_scalar_annotation(val)}\n")
    else:
        parts.append("    pass\n")
    return "".join(parts)


def generate_projection(
    catalog,
    mc_version,
    catalog_hash,
    world_info=None,
    dimension_constants=None,
):
    """Return the runtime module and matching catalog-specific typing stub."""
    source = generate_source(
        catalog,
        mc_version,
        catalog_hash,
        world_info=world_info,
        dimension_constants=dimension_constants,
    )
    stub = generate_stub(
        catalog,
        world_info=world_info,
        dimension_constants=dimension_constants,
    )
    compile(source, "<mc_constants.py>", "exec")
    compile(stub, "<mc_constants.pyi>", "exec")
    return source, stub
