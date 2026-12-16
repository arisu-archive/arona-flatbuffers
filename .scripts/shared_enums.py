"""Manage shared FlatData enums referenced by MX.Data.Excel schemas and bindings."""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
import keyword
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
from typing import Dict, List, Optional, Sequence, Set, Tuple


_MARKER_PREFIX = "// arona-unflatd:"
_SOURCE_ENUM_RE = re.compile(
    r"^// arona-unflatd: source-enum ([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+)$"
)
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_NAMESPACE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")
_INCLUDE_LINE_RE = re.compile(
    r'^(?P<indent>[ \t]*)include[ \t]+"(?P<target>[^"]+)"[ \t]*;(?P<suffix>[ \t]*(?://.*)?)$'
)
_SINGLE_ENUM_RE = re.compile(
    r"^\s*namespace\s+(?P<namespace>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\s*;\s*"
    r"enum\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*(?P<type>[A-Za-z_][A-Za-z0-9_]*)\s*"
    r"\{(?P<body>[^}]*)\}\s*$",
    re.DOTALL,
)
_ENUM_MEMBER_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(-?\d+)\s*$")
_TABLE_OR_STRUCT_START_RE = re.compile(
    r"^\s*(?:table|struct)\s+[A-Za-z_][A-Za-z0-9_]*\b"
)
_FIELD_LINE_RE = re.compile(
    r"^(?P<prefix>[ \t]*[A-Za-z_][A-Za-z0-9_]*[ \t]*:[ \t]*\[?)"
    r"(?P<type>[A-Za-z_][A-Za-z0-9_.]*)"
    r"(?P<suffix>\]?(?:[ \t]*=[ \t]*[^;(]+)?(?:[ \t]*\([^)]*\))?[ \t]*;[ \t]*(?://.*)?)$"
)
_GO_CONST_BLOCK_RE = re.compile(r"(?m)^const\s*\((?P<body>.*?)\n\)", re.DOTALL)
_GO_CONST_LINE_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(-?\d+)\s*$"
)
_FBS_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_FBS_LINE_COMMENT_RE = re.compile(r"//[^\n]*")


class SharedEnumError(Exception):
    """Raised when schema inputs or generated outputs violate shared-enum contracts."""


@dataclass(frozen=True)
class EnumDef:
    namespace: str
    name: str
    underlying_type: str
    members: Tuple[Tuple[str, int], ...]


@dataclass(frozen=True)
class ParsedFile:
    path: Path
    raw: str
    source_enum: Optional[Tuple[str, str]]
    enum_def: Optional[EnumDef]


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass
        raise


def _read_fbs(path: Path) -> str:
    raw_bytes = path.read_bytes()
    if b"\x00" in raw_bytes:
        raise SharedEnumError(f"{path}: contains NUL byte")
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SharedEnumError(f"{path}: invalid UTF-8: {error}") from error


def _strip_comments(text: str) -> str:
    without_block = _FBS_BLOCK_COMMENT_RE.sub(
        lambda m: "\n" * m.group(0).count("\n"), text
    )
    return _FBS_LINE_COMMENT_RE.sub("", without_block)


def _extract_source_enum(path: Path, raw: str) -> Optional[Tuple[str, str]]:
    lines = raw.splitlines()
    source_enum: Optional[Tuple[str, str]] = None
    for index, line in enumerate(lines):
        stripped = line.lstrip()
        if not stripped.startswith(_MARKER_PREFIX):
            continue
        if index != 0:
            raise SharedEnumError(
                f"{path}: source-enum marker must appear on line 1, found on line {index + 1}"
            )
        if line != stripped:
            raise SharedEnumError(
                f"{path}: source-enum marker on line 1 must not have leading whitespace"
            )
        match = _SOURCE_ENUM_RE.match(line)
        if not match:
            raise SharedEnumError(f"{path}: malformed source-enum marker: {line!r}")
        ns, enum_name = match.group(1).rsplit(".", 1)
        source_enum = (ns, enum_name)
    return source_enum


def _parse_single_enum(path: Path, raw: str) -> Optional[EnumDef]:
    stripped = _strip_comments(raw)
    match = _SINGLE_ENUM_RE.match(stripped)
    if not match:
        return None
    body = match.group("body")
    entries: List[Tuple[str, int]] = []
    seen: Set[str] = set()
    for raw_item in body.split(","):
        item = raw_item.strip()
        if not item:
            continue
        member_match = _ENUM_MEMBER_RE.match(item)
        if not member_match:
            raise SharedEnumError(f"{path}: invalid enum member entry: {item!r}")
        member_name = member_match.group(1)
        member_val = int(member_match.group(2))
        if member_name in seen:
            raise SharedEnumError(f"{path}: duplicate enum member {member_name!r}")
        seen.add(member_name)
        entries.append((member_name, member_val))
    if not entries:
        raise SharedEnumError(f"{path}: enum {match.group('name')!r} has no members")
    return EnumDef(
        namespace=match.group("namespace"),
        name=match.group("name"),
        underlying_type=match.group("type"),
        members=tuple(entries),
    )


def _parse_file(path: Path) -> ParsedFile:
    raw = _read_fbs(path)
    source_enum = _extract_source_enum(path, raw)
    enum_def = _parse_single_enum(path, raw)
    if source_enum is not None:
        if enum_def is None:
            raise SharedEnumError(
                f"{path}: source-enum marker is only valid on a single-enum file"
            )
        _, marker_name = source_enum
        if enum_def.name != marker_name or path.stem != marker_name:
            raise SharedEnumError(
                f"{path}: source-enum marker name {marker_name!r} does not match "
                f"file stem {path.stem!r} and enum {enum_def.name!r}"
            )
    return ParsedFile(path=path, raw=raw, source_enum=source_enum, enum_def=enum_def)


def _canonical_include_prefix(flatdata_dir: Path, excel_dir: Path) -> str:
    rel = PurePosixPath(
        Path(os.path.relpath(flatdata_dir.resolve(), excel_dir.resolve())).as_posix()
    )
    prefix = rel.as_posix().rstrip("/")
    if not prefix or prefix == ".":
        raise SharedEnumError(
            f"flatdata dir {flatdata_dir} and excel dir {excel_dir} must be distinct directories"
        )
    return prefix + "/"


def _classify_include(
    schema_path: Path,
    target: str,
    flatdata_dir: Path,
    excel_dir: Path,
    canonical_prefix: str,
) -> Tuple[str, str]:
    """Return ('local', stem) or ('canonical', stem), raising on invalid or escaping paths."""
    if not target.endswith(".fbs"):
        raise SharedEnumError(f"{schema_path}: include target must end with .fbs: {target!r}")
    if "\\" in target or target.startswith("/"):
        raise SharedEnumError(f"{schema_path}: invalid include path: {target!r}")

    if target.startswith(canonical_prefix):
        rest = target[len(canonical_prefix) :]
        if "/" in rest:
            raise SharedEnumError(f"{schema_path}: nested canonical include not allowed: {target!r}")
        stem = rest[:-4]
        if not _IDENT_RE.match(stem):
            raise SharedEnumError(f"{schema_path}: invalid canonical include stem: {target!r}")
        resolved = excel_dir / target
        if not _is_within(resolved, flatdata_dir):
            raise SharedEnumError(f"{schema_path}: canonical include escapes flatdata dir: {target!r}")
        return ("canonical", stem)

    if "/" in target or ".." in target:
        raise SharedEnumError(f"{schema_path}: invalid relative include path: {target!r}")
    stem = target[:-4]
    if not _IDENT_RE.match(stem):
        raise SharedEnumError(f"{schema_path}: invalid local include stem: {target!r}")
    resolved = excel_dir / target
    if not _is_within(resolved, excel_dir):
        raise SharedEnumError(f"{schema_path}: local include escapes excel dir: {target!r}")
    return ("local", stem)


def _iter_table_field_lines(raw: str) -> List[Tuple[int, Optional[re.Match]]]:
    """Return (line_index, field_match_or_None) for each line, matching only inside table/struct blocks."""
    lines = raw.splitlines(keepends=True)
    result: List[Tuple[int, Optional[re.Match]]] = []
    in_block_comment = False
    brace_depth = 0
    in_table_or_struct = False
    waiting_for_open_brace = False

    for index, line in enumerate(lines):
        # Compute comment-stripped portion for structural tracking.
        clean_chars: List[str] = []
        i = 0
        n = len(line)
        while i < n:
            if in_block_comment:
                end = line.find("*/", i)
                if end == -1:
                    i = n
                else:
                    in_block_comment = False
                    i = end + 2
            elif line.startswith("/*", i):
                in_block_comment = True
                i += 2
            elif line.startswith("//", i):
                break
            else:
                clean_chars.append(line[i])
                i += 1
        clean = "".join(clean_chars)

        match: Optional[re.Match] = None
        if in_table_or_struct and brace_depth == 1:
            if "{" not in clean and "}" not in clean:
                match = _FIELD_LINE_RE.match(line.rstrip("\r\n"))

        result.append((index, match))

        if brace_depth == 0:
            if _TABLE_OR_STRUCT_START_RE.match(clean):
                waiting_for_open_brace = True

        for ch in clean:
            if ch == "{":
                brace_depth += 1
                if waiting_for_open_brace and brace_depth == 1:
                    in_table_or_struct = True
                    waiting_for_open_brace = False
            elif ch == "}":
                brace_depth -= 1
                if brace_depth < 0:
                    raise SharedEnumError(f"unbalanced closing brace at line {index + 1}")
                if brace_depth == 0:
                    in_table_or_struct = False
                    waiting_for_open_brace = False

    if brace_depth != 0:
        raise SharedEnumError("unbalanced opening brace in schema")
    return result


def _load_canonical_enum(
    flatdata_dir: Path, enum_name: str, canonical_ns: str
) -> EnumDef:
    canonical_path = flatdata_dir / f"{enum_name}.fbs"
    if not canonical_path.is_file():
        raise SharedEnumError(
            f"missing canonical {canonical_ns} enum schema: {canonical_path}"
        )
    parsed = _parse_file(canonical_path)
    if parsed.source_enum is not None:
        raise SharedEnumError(
            f"{canonical_path}: canonical enum must not itself carry a source-enum marker"
        )
    if parsed.enum_def is None:
        raise SharedEnumError(
            f"{canonical_path}: canonical target is not a single-enum schema"
        )
    if parsed.enum_def.namespace != canonical_ns:
        raise SharedEnumError(
            f"{canonical_path}: expected namespace {canonical_ns!r}, got {parsed.enum_def.namespace!r}"
        )
    if parsed.enum_def.name != enum_name:
        raise SharedEnumError(
            f"{canonical_path}: expected enum {enum_name!r}, got {parsed.enum_def.name!r}"
        )
    return parsed.enum_def


def _validate_dirs(flatdata_dir: Path, excel_dir: Path) -> None:
    if not flatdata_dir.is_dir():
        raise SharedEnumError(f"flatdata directory does not exist: {flatdata_dir}")
    if not excel_dir.is_dir():
        raise SharedEnumError(f"excel directory does not exist: {excel_dir}")


def discover_and_validate_shared_enums(
    flatdata_dir: Path,
    excel_dir: Path,
    canonical_ns: str = "FlatData",
    consumer_ns: str = "MX.Data.Excel",
) -> Dict[str, EnumDef]:
    """Validate a canonicalized schema tree and return all shared canonical enums."""
    _validate_dirs(flatdata_dir, excel_dir)
    canonical_prefix = _canonical_include_prefix(flatdata_dir, excel_dir)

    excel_files = sorted(excel_dir.glob("*.fbs"))
    excel_stems = {p.stem for p in excel_files}
    shared_enums: Dict[str, EnumDef] = {}

    for path in excel_files:
        parsed = _parse_file(path)
        if parsed.source_enum is not None:
            src_ns, src_name = parsed.source_enum
            if src_ns == canonical_ns:
                raise SharedEnumError(
                    f"{path}: uncanonicalized {canonical_ns} enum {src_name!r} still exists in {excel_dir}"
                )
            # Non-canonical foreign enum remains local.
            if parsed.enum_def is None or parsed.enum_def.namespace != consumer_ns:
                raise SharedEnumError(
                    f"{path}: expected namespace {consumer_ns!r} on local enum"
                )
            continue

        file_shared_includes: Set[str] = set()
        for line in parsed.raw.splitlines():
            inc_match = _INCLUDE_LINE_RE.match(line)
            if not inc_match:
                continue
            kind, stem = _classify_include(
                path, inc_match.group("target"), flatdata_dir, excel_dir, canonical_prefix
            )
            if kind == "canonical":
                if stem in excel_stems:
                    raise SharedEnumError(
                        f"{path}: conflicting local schema {excel_dir / (stem + '.fbs')} exists "
                        f"alongside canonical include {inc_match.group('target')!r}"
                    )
                if stem not in shared_enums:
                    shared_enums[stem] = _load_canonical_enum(
                        flatdata_dir, stem, canonical_ns
                    )
                file_shared_includes.add(stem)
            else:
                if not (excel_dir / f"{stem}.fbs").is_file():
                    raise SharedEnumError(
                        f"{path}: missing local included schema {excel_dir / (stem + '.fbs')}"
                    )

        for _, field_match in _iter_table_field_lines(parsed.raw):
            if field_match is None:
                continue
            field_type = field_match.group("type")
            if "." in field_type:
                ns_part, type_name = field_type.rsplit(".", 1)
                if ns_part != canonical_ns:
                    raise SharedEnumError(
                        f"{path}: unsupported qualified field type {field_type!r}"
                    )
                if type_name not in file_shared_includes:
                    raise SharedEnumError(
                        f"{path}: field type {field_type!r} is missing canonical include "
                        f'"{canonical_prefix}{type_name}.fbs"'
                    )
            else:
                if field_type in file_shared_includes:
                    raise SharedEnumError(
                        f"{path}: field type {field_type!r} must be qualified as "
                        f"{canonical_ns}.{field_type}"
                    )

    return dict(sorted(shared_enums.items()))


def canonicalize(
    flatdata_dir: Path,
    excel_dir: Path,
    canonical_ns: str = "FlatData",
    consumer_ns: str = "MX.Data.Excel",
) -> Dict[str, EnumDef]:
    """Rewrite freshly emitted foreign FlatData enums in excel_dir into canonical includes."""
    _validate_dirs(flatdata_dir, excel_dir)
    if not _NAMESPACE_RE.match(canonical_ns):
        raise SharedEnumError(f"invalid canonical namespace: {canonical_ns!r}")
    if not _NAMESPACE_RE.match(consumer_ns):
        raise SharedEnumError(f"invalid consumer namespace: {consumer_ns!r}")

    canonical_prefix = _canonical_include_prefix(flatdata_dir, excel_dir)

    # Validate any stray markers in flatdata_dir first.
    for path in sorted(flatdata_dir.glob("*.fbs")):
        _parse_file(path)

    excel_files = sorted(excel_dir.glob("*.fbs"))
    parsed_excel: Dict[Path, ParsedFile] = {}
    pending_shared: Dict[str, Tuple[Path, EnumDef]] = {}
    already_canonical_refs: Set[str] = set()

    for path in excel_files:
        parsed = _parse_file(path)
        parsed_excel[path] = parsed
        if parsed.source_enum is not None:
            src_ns, src_name = parsed.source_enum
            assert parsed.enum_def is not None
            if parsed.enum_def.namespace != consumer_ns:
                raise SharedEnumError(
                    f"{path}: expected consumer namespace {consumer_ns!r}, "
                    f"got {parsed.enum_def.namespace!r}"
                )
            if src_ns == canonical_ns:
                canonical_def = _load_canonical_enum(flatdata_dir, src_name, canonical_ns)
                if canonical_def.underlying_type != parsed.enum_def.underlying_type:
                    raise SharedEnumError(
                        f"{path}: underlying type {parsed.enum_def.underlying_type!r} does not "
                        f"match canonical {canonical_ns}.{src_name} ({canonical_def.underlying_type!r})"
                    )
                if canonical_def.members != parsed.enum_def.members:
                    raise SharedEnumError(
                        f"{path}: enum values do not match canonical {canonical_ns}.{src_name}"
                    )
                pending_shared[src_name] = (path, canonical_def)
            continue

        for line in parsed.raw.splitlines():
            inc_match = _INCLUDE_LINE_RE.match(line)
            if not inc_match:
                continue
            kind, stem = _classify_include(
                path, inc_match.group("target"), flatdata_dir, excel_dir, canonical_prefix
            )
            if kind == "canonical":
                already_canonical_refs.add(stem)

    if pending_shared:
        overlap = sorted(set(pending_shared) & already_canonical_refs)
        if overlap:
            raise SharedEnumError(
                f"inconsistent mixed state: canonical includes already exist alongside marked duplicates: {overlap[:5]}"
            )

        pending_paths = {p for p, _ in pending_shared.values()}
        rewrites: Dict[Path, bytes] = {}

        for path, parsed in parsed_excel.items():
            if path in pending_paths:
                continue

            lines = parsed.raw.splitlines(keepends=True)
            file_shared: Set[str] = set()
            new_lines = list(lines)

            for idx, line in enumerate(lines):
                eol = ""
                if line.endswith("\r\n"):
                    body, eol = line[:-2], "\r\n"
                elif line.endswith("\n"):
                    body, eol = line[:-1], "\n"
                else:
                    body = line
                inc_match = _INCLUDE_LINE_RE.match(body)
                if not inc_match:
                    continue
                kind, stem = _classify_include(
                    path, inc_match.group("target"), flatdata_dir, excel_dir, canonical_prefix
                )
                if kind == "local" and stem in pending_shared:
                    file_shared.add(stem)
                    new_lines[idx] = (
                        f'{inc_match.group("indent")}include "{canonical_prefix}{stem}.fbs";'
                        f'{inc_match.group("suffix")}{eol}'
                    )

            for idx, field_match in _iter_table_field_lines(parsed.raw):
                if field_match is None:
                    continue
                field_type = field_match.group("type")
                if field_type in pending_shared:
                    if field_type not in file_shared:
                        raise SharedEnumError(
                            f"{path}: references shared enum {field_type!r} without include"
                        )
                    line = new_lines[idx]
                    eol = ""
                    if line.endswith("\r\n"):
                        eol = "\r\n"
                    elif line.endswith("\n"):
                        eol = "\n"
                    new_lines[idx] = (
                        f"{field_match.group('prefix')}{canonical_ns}.{field_type}"
                        f"{field_match.group('suffix')}{eol}"
                    )

            rewritten = "".join(new_lines)
            if rewritten != parsed.raw:
                rewrites[path] = rewritten.encode("utf-8")

        # All validations passed; apply writes first, then remove duplicate marked enum files.
        for path, content in rewrites.items():
            _atomic_write(path, content)
        for duplicate_path, _ in pending_shared.values():
            duplicate_path.unlink()

    return discover_and_validate_shared_enums(
        flatdata_dir, excel_dir, canonical_ns=canonical_ns, consumer_ns=consumer_ns
    )


def export_flat_view(
    flatdata_dir: Path,
    excel_dir: Path,
    output_dir: Path,
    canonical_ns: str = "FlatData",
    consumer_ns: str = "MX.Data.Excel",
) -> Dict[str, EnumDef]:
    """Materialize a temporary flat-namespace view of excel_dir for tools requiring flat namespaces."""
    shared_enums = discover_and_validate_shared_enums(
        flatdata_dir, excel_dir, canonical_ns=canonical_ns, consumer_ns=consumer_ns
    )
    if output_dir.resolve() in {flatdata_dir.resolve(), excel_dir.resolve()}:
        raise SharedEnumError(
            f"output directory {output_dir} must be separate from source schema directories"
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    canonical_prefix = _canonical_include_prefix(flatdata_dir, excel_dir)

    # Materialize shared enums in the temporary consumer namespace.
    ns_decl_re = re.compile(rf"(?m)^namespace\s+{re.escape(canonical_ns)}\s*;")
    for enum_name in shared_enums:
        src_text = _read_fbs(flatdata_dir / f"{enum_name}.fbs")
        replaced, count = ns_decl_re.subn(f"namespace {consumer_ns};", src_text, count=1)
        if count != 1:
            raise SharedEnumError(
                f"{flatdata_dir / (enum_name + '.fbs')}: failed to rewrite namespace to {consumer_ns}"
            )
        _atomic_write(output_dir / f"{enum_name}.fbs", replaced.encode("utf-8"))

    # Copy Excel schemas, flattening only validated canonical enum includes and field types.
    for path in sorted(excel_dir.glob("*.fbs")):
        raw = _read_fbs(path)
        lines = raw.splitlines(keepends=True)
        file_shared: Set[str] = set()
        new_lines = list(lines)

        for idx, line in enumerate(lines):
            eol = ""
            if line.endswith("\r\n"):
                body, eol = line[:-2], "\r\n"
            elif line.endswith("\n"):
                body, eol = line[:-1], "\n"
            else:
                body = line
            inc_match = _INCLUDE_LINE_RE.match(body)
            if not inc_match:
                continue
            kind, stem = _classify_include(
                path, inc_match.group("target"), flatdata_dir, excel_dir, canonical_prefix
            )
            if kind == "canonical":
                file_shared.add(stem)
                new_lines[idx] = (
                    f'{inc_match.group("indent")}include "{stem}.fbs";'
                    f'{inc_match.group("suffix")}{eol}'
                )

        for idx, field_match in _iter_table_field_lines(raw):
            if field_match is None:
                continue
            field_type = field_match.group("type")
            if "." in field_type:
                ns_part, type_name = field_type.rsplit(".", 1)
                if ns_part == canonical_ns and type_name in file_shared:
                    line = new_lines[idx]
                    eol = ""
                    if line.endswith("\r\n"):
                        eol = "\r\n"
                    elif line.endswith("\n"):
                        eol = "\n"
                    new_lines[idx] = (
                        f"{field_match.group('prefix')}{type_name}"
                        f"{field_match.group('suffix')}{eol}"
                    )

        _atomic_write(output_dir / path.name, "".join(new_lines).encode("utf-8"))

    return shared_enums


def _extract_canonical_go_consts(
    go_file: Path, enum_def: EnumDef
) -> List[str]:
    if not go_file.is_file():
        raise SharedEnumError(f"missing canonical Go enum binding: {go_file}")
    text = go_file.read_text(encoding="utf-8")
    if f"type {enum_def.name} " not in text:
        raise SharedEnumError(f"{go_file}: missing type declaration for {enum_def.name}")
    if f"var EnumNames{enum_def.name} =" not in text:
        raise SharedEnumError(f"{go_file}: missing EnumNames{enum_def.name}")
    if f"var EnumValues{enum_def.name} =" not in text:
        raise SharedEnumError(f"{go_file}: missing EnumValues{enum_def.name}")

    block_match = _GO_CONST_BLOCK_RE.search(text)
    if not block_match:
        raise SharedEnumError(f"{go_file}: missing const block for {enum_def.name}")

    parsed: List[Tuple[str, int]] = []
    for line in block_match.group("body").splitlines():
        if not line.strip():
            continue
        m = _GO_CONST_LINE_RE.match(line)
        if not m or m.group(2) != enum_def.name:
            raise SharedEnumError(f"{go_file}: unexpected const line: {line!r}")
        parsed.append((m.group(1), int(m.group(3))))

    if len(parsed) != len(enum_def.members):
        raise SharedEnumError(
            f"{go_file}: Go const count {len(parsed)} != schema member count {len(enum_def.members)}"
        )

    const_names: List[str] = []
    for (go_name, go_val), (fbs_name, fbs_val) in zip(parsed, enum_def.members):
        if go_val != fbs_val:
            raise SharedEnumError(
                f"{go_file}: Go const {go_name} value {go_val} != schema value {fbs_val}"
            )
        expected_base = f"{enum_def.name}{fbs_name}"
        if go_name not in (expected_base, expected_base + "_"):
            raise SharedEnumError(
                f"{go_file}: unexpected Go const identifier {go_name!r} for member {fbs_name!r}"
            )
        const_names.append(go_name)
    return const_names


def _verify_canonical_python_enum(py_file: Path, enum_def: EnumDef) -> None:
    if not py_file.is_file():
        raise SharedEnumError(f"missing canonical Python enum binding: {py_file}")
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    cls_node = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == enum_def.name),
        None,
    )
    if cls_node is None:
        raise SharedEnumError(f"{py_file}: missing class {enum_def.name}")

    actual: Dict[str, int] = {}
    for stmt in cls_node.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            actual[stmt.targets[0].id] = ast.literal_eval(stmt.value)

    expected = {
        (f"{name}_" if keyword.iskeyword(name) else name): value
        for name, value in enum_def.members
    }
    if actual != expected:
        raise SharedEnumError(
            f"{py_file}: Python enum members do not match canonical schema {enum_def.name}"
        )


def _render_go_alias(
    enum_name: str,
    const_names: Sequence[str],
    go_import_path: str,
    go_canonical_pkg: str,
    go_consumer_pkg: str,
) -> str:
    max_len = max(len(name) for name in const_names)
    const_lines = [
        f"\t{name.ljust(max_len)} {enum_name} = {go_canonical_pkg}.{name}"
        for name in const_names
    ]
    return "\n".join(
        [
            "// Code generated by shared_enums.py. DO NOT EDIT.",
            "",
            f"package {go_consumer_pkg}",
            "",
            f'import "{go_import_path}"',
            "",
            f"type {enum_name} = {go_canonical_pkg}.{enum_name}",
            "",
            "const (",
            *const_lines,
            ")",
            "",
            f"var EnumNames{enum_name} = {go_canonical_pkg}.EnumNames{enum_name}",
            "",
            f"var EnumValues{enum_name} = {go_canonical_pkg}.EnumValues{enum_name}",
            "",
        ]
    )


def _render_python_alias(canonical_ns: str, enum_name: str) -> str:
    return "\n".join(
        [
            "# automatically generated by shared_enums.py, do not modify",
            "",
            f"from {canonical_ns}.{enum_name} import {enum_name}",
            "",
            f'__all__ = ["{enum_name}"]',
            "",
        ]
    )


def _ensure_python_package_inits(python_dir: Path, namespace: str) -> Path:
    current = python_dir
    for part in namespace.split("."):
        current = current / part
        current.mkdir(parents=True, exist_ok=True)
        init_file = current / "__init__.py"
        if not init_file.exists():
            _atomic_write(init_file, b"")
    return current


def generate_aliases(
    flatdata_dir: Path,
    excel_dir: Path,
    go_flatdata_dir: Path,
    go_excel_dir: Path,
    go_module_name: str,
    python_dir: Path,
    canonical_ns: str = "FlatData",
    consumer_ns: str = "MX.Data.Excel",
    go_canonical_pkg: str = "flatdata",
    go_consumer_pkg: str = "excel",
) -> Dict[str, EnumDef]:
    """Emit Go type-alias forwarders and Python re-export modules for all shared enums."""
    shared_enums = discover_and_validate_shared_enums(
        flatdata_dir, excel_dir, canonical_ns=canonical_ns, consumer_ns=consumer_ns
    )
    if not _IDENT_RE.match(go_canonical_pkg) or not _IDENT_RE.match(go_consumer_pkg):
        raise SharedEnumError("invalid Go package name")

    go_import_path = f"{go_module_name.rstrip('/')}/{go_canonical_pkg}"
    py_canonical_dir = python_dir.joinpath(*canonical_ns.split("."))

    go_outputs: Dict[Path, bytes] = {}
    py_outputs: Dict[Path, bytes] = {}

    for enum_name, enum_def in shared_enums.items():
        const_names = _extract_canonical_go_consts(
            go_flatdata_dir / f"{enum_name}.go", enum_def
        )
        _verify_canonical_python_enum(py_canonical_dir / f"{enum_name}.py", enum_def)

        go_source = _render_go_alias(
            enum_name=enum_name,
            const_names=const_names,
            go_import_path=go_import_path,
            go_canonical_pkg=go_canonical_pkg,
            go_consumer_pkg=go_consumer_pkg,
        )
        go_outputs[go_excel_dir / f"{enum_name}.go"] = go_source.encode("utf-8")

        py_source = _render_python_alias(canonical_ns, enum_name)
        compile(py_source, f"{enum_name}.py", "exec")
        py_outputs[
            python_dir.joinpath(*consumer_ns.split(".")) / f"{enum_name}.py"
        ] = py_source.encode("utf-8")

    if shared_enums:
        go_excel_dir.mkdir(parents=True, exist_ok=True)
        _ensure_python_package_inits(python_dir, consumer_ns)
        for path, content in go_outputs.items():
            _atomic_write(path, content)
        for path, content in py_outputs.items():
            _atomic_write(path, content)

    return shared_enums


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--flatdata-dir", type=Path, required=True)
        sub.add_argument("--excel-dir", type=Path, required=True)
        sub.add_argument("--canonical-namespace", default="FlatData")
        sub.add_argument("--consumer-namespace", default="MX.Data.Excel")

    sub_canon = subparsers.add_parser("canonicalize")
    add_common(sub_canon)

    sub_view = subparsers.add_parser("export-flat-view")
    add_common(sub_view)
    sub_view.add_argument("--output-dir", type=Path, required=True)

    sub_alias = subparsers.add_parser("generate-aliases")
    add_common(sub_alias)
    sub_alias.add_argument("--go-flatdata-dir", type=Path, required=True)
    sub_alias.add_argument("--go-excel-dir", type=Path, required=True)
    sub_alias.add_argument("--go-module-name", required=True)
    sub_alias.add_argument("--python-dir", type=Path, required=True)
    sub_alias.add_argument("--go-canonical-package", default="flatdata")
    sub_alias.add_argument("--go-consumer-package", default="excel")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "canonicalize":
            canonicalize(
                flatdata_dir=args.flatdata_dir,
                excel_dir=args.excel_dir,
                canonical_ns=args.canonical_namespace,
                consumer_ns=args.consumer_namespace,
            )
        elif args.command == "export-flat-view":
            export_flat_view(
                flatdata_dir=args.flatdata_dir,
                excel_dir=args.excel_dir,
                output_dir=args.output_dir,
                canonical_ns=args.canonical_namespace,
                consumer_ns=args.consumer_namespace,
            )
        elif args.command == "generate-aliases":
            generate_aliases(
                flatdata_dir=args.flatdata_dir,
                excel_dir=args.excel_dir,
                go_flatdata_dir=args.go_flatdata_dir,
                go_excel_dir=args.go_excel_dir,
                go_module_name=args.go_module_name,
                python_dir=args.python_dir,
                canonical_ns=args.canonical_namespace,
                consumer_ns=args.consumer_namespace,
                go_canonical_pkg=args.go_canonical_package,
                go_consumer_pkg=args.go_consumer_package,
            )
    except (OSError, SharedEnumError, SyntaxError) as error:
        print(f"shared_enums error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
