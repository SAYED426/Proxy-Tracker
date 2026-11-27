"""Storage layout extraction and comparison.

The upgrade that breaks production is rarely the one that changes a function
signature - it is the one that moves a storage variable, retypes it, or drops
it. Comparing the two implementations' storage layouts catches exactly that.

Getting a storage layout needs the contract's source and a compiler, so this
module materialises the verified source into a throwaway Foundry project and
asks ``forge inspect`` for the layout. Everything here is best effort: if
Foundry is missing, the source is unavailable, or the build fails, the caller
gets ``None`` and the diff simply reports that layout comparison was not
possible.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

FOUNDRY_BIN = os.path.expanduser("~/.foundry/bin")

# Well-known Solidity packages that verified sources import but do not embed.
#
# Each entry maps an *import prefix* onto the GitHub repo that provides it,
# where to clone it, and the path inside that repo the prefix maps onto.
# For example an import of
# "openzeppelin-contracts/contracts/token/ERC20/IERC20.sol" resolves to
# lib/openzeppelin-contracts/contracts/token/ERC20/IERC20.sol.
KNOWN_PACKAGES: dict[str, tuple[str, str, str, str]] = {
    "openzeppelin-contracts": (
        "OpenZeppelin/openzeppelin-contracts", "v4.9.6", "openzeppelin-contracts", "",
    ),
    "@openzeppelin": (
        "OpenZeppelin/openzeppelin-contracts", "v4.9.6", "openzeppelin-contracts", "contracts/",
    ),
    "openzeppelin-contracts-upgradeable": (
        "OpenZeppelin/openzeppelin-contracts-upgradeable",
        "v4.9.6",
        "openzeppelin-contracts-upgradeable",
        "contracts/",
    ),
    "@openzeppelin/contracts-upgradeable": (
        "OpenZeppelin/openzeppelin-contracts-upgradeable",
        "v4.9.6",
        "openzeppelin-contracts-upgradeable",
        "contracts/",
    ),
    "forge-std": (
        "foundry-rs/forge-std", "v1.9.4", "forge-std", "src/",
    ),
    "solady": (
        "Vectorized/solady", "v0.0.201", "solady", "src/",
    ),
    "@solady": (
        "Vectorized/solady", "v0.0.201", "solady", "src/",
    ),
}


def forge_available() -> bool:
    return bool(shutil.which("forge", path=FOUNDRY_BIN + ":" + os.environ.get("PATH", "")))


def _git_available() -> bool:
    return bool(shutil.which("git"))


@dataclass
class SourceBundle:
    """The verified source of a contract, as a path -> content mapping."""

    main_path: str
    files: dict[str, str] = field(default_factory=dict)
    contract_name: str | None = None
    compiler_version: str | None = None
    evm_version: str | None = None
    optimizer: bool | None = None
    optimizer_runs: int | None = None
    remappings: list[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.files


@dataclass
class StorageLayout:
    """A parsed storage layout: variable label -> slot/type."""

    address: str
    contract_name: str | None = None
    variables: dict[str, dict[str, Any]] = field(default_factory=dict)
    types: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "contract_name": self.contract_name,
            "variables": self.variables,
            "types": self.types,
        }


# --------------------------------------------------------------------------
# Canonical type resolution
# --------------------------------------------------------------------------

_AST_ID_RE = re.compile(r"(\d+)(_storage|_ptr|_dyn)")


def _strip_ast_id(label: str) -> str:
    """Remove the AST id Foundry appends to type labels.

    ``t_struct(EModeCategory)12510_storage`` becomes
    ``t_struct(EModeCategory)_storage``. Without this, two identical layouts
    compiled from identical sources look different, because the AST ids shift.
    """
    return _AST_ID_RE.sub(r"\2", label)


def canonical_type(
    label: str | None,
    types: dict[str, dict[str, Any]],
    depth: int = 0,
) -> str | None:
    """Resolve a Foundry type label into a comparable canonical form.

    Struct definitions are expanded recursively, so a change *inside* a struct
    (a reordered or retyped member) is detected rather than hidden behind an
    AST id.
    """
    if label is None:
        return None
    if depth > 12:
        return _strip_ast_id(label)

    entry = types.get(label)
    if not isinstance(entry, dict):
        return _strip_ast_id(label)

    encoding = entry.get("encoding")

    if encoding == "mapping":
        return (
            f"mapping({canonical_type(entry.get('key'), types, depth + 1)},"
            f"{canonical_type(entry.get('value'), types, depth + 1)})"
        )

    if encoding == "struct":
        members = entry.get("members") or []
        parts = [
            f"{m.get('label')}:{canonical_type(m.get('type'), types, depth + 1)}"
            for m in members
        ]
        return "struct(" + ",".join(parts) + ")"

    if encoding == "array":
        base = canonical_type(entry.get("base"), types, depth + 1)
        length = entry.get("length")
        return f"array({base},{length})"

    if encoding == "user_defined_value_type":
        underlying = canonical_type(entry.get("underlying_type"), types, depth + 1)
        return f"udvt({underlying})"

    return _strip_ast_id(label)


# --------------------------------------------------------------------------
# Source materialisation
# --------------------------------------------------------------------------

def _normalise_path(file_path: str) -> str:
    """Turn a verified-source path into a path inside ``src/``.

    Verifiers report paths like ``@aave/core-v3/contracts/protocol/pool/Pool.sol``.
    Relative imports (``../libraries/...``) are resolved by the compiler
    relative to the file, so the tree has to be preserved - only the leading
    directory noise is stripped.
    """
    path = file_path.replace("\\", "/").lstrip("/")
    marker = "/contracts/"
    if marker in path:
        path = "contracts/" + path.split(marker, 1)[1]
    elif path.startswith("contracts/"):
        pass
    else:
        path = "contracts/" + path
    return path


def build_source_bundle(payload: dict) -> SourceBundle:
    """Build a :class:`SourceBundle` from a Blockscout v2 contract payload."""
    files: dict[str, str] = {}

    main_path = payload.get("file_path") or ""
    main_source = payload.get("source_code") or ""
    if main_source:
        files[_normalise_path(main_path or "contracts/Contract.sol")] = main_source

    for extra in payload.get("additional_sources") or []:
        if not isinstance(extra, dict):
            continue
        path = extra.get("file_path")
        content = extra.get("source_code")
        if path and content:
            files[_normalise_path(path)] = content

    remappings: list[str] = []
    settings = payload.get("compiler_settings") or {}
    for remap in settings.get("remappings") or []:
        if isinstance(remap, str) and remap not in remappings:
            remappings.append(remap)
    for lib in payload.get("external_libraries") or []:
        if isinstance(lib, dict):
            name = lib.get("name")
            version = lib.get("version")
            if name and version:
                candidate = f"{name}={name}@{version}"
                if candidate not in remappings:
                    remappings.append(candidate)

    optimizer = payload.get("optimization_enabled")
    runs = payload.get("optimization_runs")

    return SourceBundle(
        main_path=_normalise_path(main_path or "contracts/Contract.sol"),
        files=files,
        contract_name=payload.get("name"),
        compiler_version=payload.get("compiler_version"),
        evm_version=payload.get("evm_version"),
        optimizer=bool(optimizer) if optimizer is not None else None,
        optimizer_runs=int(runs) if isinstance(runs, int) else None,
        remappings=remappings,
    )


def _remap_prefix(remapping: str) -> str:
    """``openzeppelin-contracts/=lib/x/`` -> ``openzeppelin-contracts``.

    Remappings may carry a context: ``:@openzeppelin/contracts/=src/`` and
    ``lib/aave-helpers/:aave-address-book/=...``. The context selects which
    imports the remapping applies to; the part that matters for matching is
    the prefix after the last colon.
    """
    prefix = remapping.split("=", 1)[0].rstrip("/")
    if ":" in prefix:
        prefix = prefix.rsplit(":", 1)[1]
    return prefix


def _rewrite_remapping_targets(remappings: list[str], root: str) -> list[str]:
    """Point remappings at the materialised source when they refer to it.

    A verifier's remapping usually looks like
    ``aave-v3-core/=lib/aave-v3-core/contracts/`` - the package is the
    contract's own repository, which we have already materialised under
    ``src/``. Remapping it to the original path would point at a directory
    that does not exist in a throwaway project, so the target is rewritten to
    the matching directory under ``src/``.
    """
    src = os.path.join(root, "src")
    rewritten: list[str] = []
    for remapping in remappings:
        prefix, _, target = remapping.partition("=")
        if not target:
            rewritten.append(remapping)
            continue

        segments = [s for s in target.strip("/").split("/") if s]
        replacement = None
        for keep in range(1, len(segments) + 1):
            candidate = os.path.join(src, *segments[-keep:])
            if os.path.isdir(candidate):
                replacement = "src/" + "/".join(segments[-keep:]) + "/"
                break

        if replacement:
            rewritten.append(f"{prefix}={replacement}")
        else:
            rewritten.append(remapping)
    return rewritten


def merge_remappings(
    verifier_remappings: list[str],
    installed: dict[str, str],
) -> list[str]:
    """Combine the verifier's remappings with the ones we installed.

    An installed package must win over the verifier's remapping: the verifier
    points at paths inside its own repository layout (``lib/aave-helpers/lib/
    openzeppelin-contracts/...``) which do not exist in a throwaway project.
    The installed remappings come first, because the compiler uses the first
    matching entry.
    """
    merged: list[str] = list(installed.values())
    for remap in verifier_remappings:
        prefix = _remap_prefix(remap)
        if prefix in installed:
            continue
        merged.append(remap)
    return merged


def materialise(bundle: SourceBundle, root: str, remappings: list[str] | None = None) -> None:
    """Write the source bundle into a Foundry project at ``root``."""
    src = os.path.join(root, "src")
    for path, content in bundle.files.items():
        full = os.path.join(src, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content)

    effective = bundle.remappings if remappings is None else remappings

    settings = [
        "[profile.default]",
        'src = "src"',
        'out = "out"',
        'libs = ["lib"]',
        "auto_detect_solc = true",
        "auto_detect_remappings = true",
    ]
    if bundle.evm_version:
        settings.append(f'evm_version = "{bundle.evm_version}"')
    if bundle.optimizer is not None:
        settings.append(f"optimizer = {str(bundle.optimizer).lower()}")
        if bundle.optimizer_runs:
            settings.append(f"optimizer_runs = {bundle.optimizer_runs}")
    if effective:
        settings.append("remappings = [")
        for remap in effective:
            settings.append(f'  "{remap}",')
        settings.append("]")

    with open(os.path.join(root, "foundry.toml"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(settings) + "\n")


# --------------------------------------------------------------------------
# Foundry invocation
# --------------------------------------------------------------------------

def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = FOUNDRY_BIN + ":" + env.get("PATH", "")
    env.setdefault("FOUNDRY_OFFLINE", "false")
    return env


async def _run(cmd: list[str], root: str, timeout: float) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=root,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_env(),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "", f"timed out after {timeout}s"
    return proc.returncode or 0, stdout.decode(errors="replace"), stderr.decode(errors="replace")


# --------------------------------------------------------------------------
# Dependency resolution
# --------------------------------------------------------------------------

_IMPORT_RE = re.compile(r"""import\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]""")
_SOLIDITY_RE = re.compile(r"\.sol\b")


def _external_imports(root: str) -> list[str]:
    """Collect the non-relative import paths used by the materialised source.

    Reading the imports out of the source is more reliable than parsing the
    compiler's error output: the compiler reports the *remapped* path, which
    no longer tells us which package is missing.
    """
    imports: list[str] = []
    src = os.path.join(root, "src")
    for dirpath, _dirnames, filenames in os.walk(src):
        for name in filenames:
            if not name.endswith(".sol"):
                continue
            path = os.path.join(dirpath, name)
            try:
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    content = fh.read()
            except OSError:
                continue
            for match in _IMPORT_RE.findall(content):
                if match.startswith((".", "/")):
                    continue
                if not _SOLIDITY_RE.search(match):
                    continue
                if match not in imports:
                    imports.append(match)
    return imports


def _package_for(import_path: str) -> str | None:
    """Map an import path onto a known import prefix."""
    if import_path.startswith("@"):
        parts = import_path.split("/")
        if len(parts) >= 2:
            scoped = f"{parts[0]}/{parts[1]}"
            if scoped in KNOWN_PACKAGES:
                return scoped
            if parts[0] in KNOWN_PACKAGES:
                return parts[0]
        return None
    head = import_path.split("/")[0]
    return head if head in KNOWN_PACKAGES else None


def _install_package(package: str, root: str) -> str | None:
    """Clone a known package into ``lib/``. Returns the remapping."""
    repo, tag, install_dir, subpath = KNOWN_PACKAGES[package]
    lib = os.path.join(root, "lib")
    os.makedirs(lib, exist_ok=True)
    target = os.path.join(lib, install_dir)

    if not os.path.isdir(target):
        if not _git_available():
            return None
        cmd = [
            "git", "clone", "--depth", "1", "--branch", tag,
            "--single-branch", "--quiet",
            f"https://github.com/{repo}.git",
            target,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        except (subprocess.TimeoutExpired, OSError) as exc:
            log.debug("git clone of %s failed: %s", package, exc)
            return None
        if proc.returncode != 0:
            log.debug("git clone of %s failed: %s", package, (proc.stderr or "")[:200])
            return None

    return f"{package}/=lib/{install_dir}/{subpath}"


def _remappings_for_imports(imports: list[str], root: str) -> dict[str, str]:
    """Work out the remappings the materialised source needs.

    Two kinds of import are handled:

    * a package the source imports but does not embed (``openzeppelin-contracts``)
      - the package is cloned into ``lib/``;
    * a package that *is* the contract's own repository (``aave-v3-core``)
      - the import is pointed at the materialised source tree.

    Returns a mapping of import prefix -> remapping.
    """
    installed: dict[str, str] = {}
    src = os.path.join(root, "src")

    for import_path in imports:
        package = _package_for(import_path)
        if package and package not in installed:
            remapping = _install_package(package, root)
            if remapping:
                installed[package] = remapping
                continue

        if package:
            continue

        # Not a known package: it may be the contract's own repository.
        prefix, _, rest = import_path.partition("/")
        if not rest:
            continue
        candidate = os.path.join(src, *rest.split("/"))
        if os.path.exists(candidate):
            remapping = f"{prefix}/=src/"
            if prefix not in installed:
                installed[prefix] = remapping

    return installed


async def fetch_storage_layout(
    payload: dict,
    address: str,
    *,
    build_timeout: float = 240.0,
    inspect_timeout: float = 60.0,
) -> StorageLayout | None:
    """Compile the verified source and read its storage layout.

    Returns ``None`` when the layout cannot be determined; the caller treats
    that as "not available" rather than "unchanged".
    """
    if not forge_available():
        return None

    bundle = build_source_bundle(payload)
    if bundle.is_empty() or not bundle.contract_name:
        return None

    root = tempfile.mkdtemp(prefix="proxy-tracker-layout-")
    try:
        materialise(bundle, root)

        # Resolve external packages the verified source imports but does not
        # embed. Doing this before the first build avoids a wasted compile.
        imports = _external_imports(root)
        installed = _remappings_for_imports(imports, root)
        verifier_remappings = _rewrite_remapping_targets(bundle.remappings, root)
        if installed or verifier_remappings != bundle.remappings:
            materialise(
                bundle, root, merge_remappings(verifier_remappings, installed)
            )

        code, stdout, stderr = await _run(
            ["forge", "build", "--root", root, "--quiet"], root, build_timeout
        )
        if code != 0:
            log.debug("forge build failed for %s: %s", address, (stderr or stdout)[-600:])
            return None

        code, stdout, stderr = await _run(
            [
                "forge", "inspect",
                bundle.contract_name,
                "storage-layout",
                "--root", root,
                "--json",
            ],
            root,
            inspect_timeout,
        )
        if code != 0:
            log.debug("forge inspect failed for %s: %s", address, (stderr or stdout)[-600:])
            return None

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            log.debug("forge inspect returned non-JSON for %s", address)
            return None

        storage = data.get("storage") or data.get("storageLayout") or {}
        variables: dict[str, dict[str, Any]] = {}
        for entry in storage:
            label = entry.get("label")
            if not label:
                continue
            variables[label] = {
                "slot": entry.get("slot"),
                "offset": entry.get("offset"),
                "type": entry.get("type"),
                "contract": entry.get("contract"),
                "astId": entry.get("astId"),
            }

        types = {
            entry.get("label"): entry
            for entry in (data.get("types") or {}).values()
            if isinstance(entry, dict) and entry.get("label")
        }

        # Store the canonical type so two layouts can be compared without the
        # AST-id noise.
        for variable in variables.values():
            variable["canonical_type"] = canonical_type(variable.get("type"), types)

        return StorageLayout(
            address=address.lower(),
            contract_name=bundle.contract_name,
            variables=variables,
            types=types,
        )
    finally:
        shutil.rmtree(root, ignore_errors=True)


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------

@dataclass
class LayoutDiff:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    moved: list[dict] = field(default_factory=list)
    retyped: list[dict] = field(default_factory=list)
    unchanged: int = 0

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.moved or self.retyped)

    @property
    def is_breaking(self) -> bool:
        """A removed, moved or retyped variable can corrupt existing storage."""
        return bool(self.removed or self.moved or self.retyped)

    def to_dict(self) -> dict:
        return {
            "added": self.added,
            "removed": self.removed,
            "moved": self.moved,
            "retyped": self.retyped,
            "unchanged": self.unchanged,
            "is_breaking": self.is_breaking,
        }


def diff_layouts(before: StorageLayout, after: StorageLayout) -> LayoutDiff:
    """Compare two storage layouts slot by slot."""
    diff = LayoutDiff()

    before_vars = before.variables
    after_vars = after.variables

    for label in sorted(set(after_vars) - set(before_vars)):
        diff.added.append(label)

    for label in sorted(set(before_vars) - set(after_vars)):
        diff.removed.append(label)

    for label in sorted(set(before_vars) & set(after_vars)):
        b = before_vars[label]
        a = after_vars[label]
        if b.get("slot") != a.get("slot") or b.get("offset") != a.get("offset"):
            diff.moved.append(
                {
                    "label": label,
                    "from_slot": b.get("slot"),
                    "to_slot": a.get("slot"),
                    "from_offset": b.get("offset"),
                    "to_offset": a.get("offset"),
                }
            )
        elif b.get("type") != a.get("type"):
            # Compare canonical types: Foundry's raw labels embed AST ids that
            # differ between compilations of identical source.
            b_canonical = b.get("canonical_type") or _strip_ast_id(str(b.get("type") or ""))
            a_canonical = a.get("canonical_type") or _strip_ast_id(str(a.get("type") or ""))
            if b_canonical != a_canonical:
                diff.retyped.append(
                    {
                        "label": label,
                        "from_type": b_canonical,
                        "to_type": a_canonical,
                    }
                )
            else:
                diff.unchanged += 1
        else:
            diff.unchanged += 1

    return diff
