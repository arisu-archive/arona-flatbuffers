#!/bin/bash
set -euo pipefail
shopt -s nullglob

# Canonicalize any source-marked foreign FlatData enums in Excel schemas and validate the shared graph.
python3 -B ./.scripts/shared_enums.py canonicalize \
    --flatdata-dir .schema/flatdata \
    --excel-dir .schema/excel

# Compile FlatData schemas into Go and Python object APIs.
for schema in .schema/flatdata/*.fbs; do
    ./.scripts/flatc -o go -g --go-namespace flatdata --go-module-name github.com/arisu-archive/arona-flatbuffers/go "$schema"
    ./.scripts/flatc -o python --python --gen-object-api "$schema"
done

# Export a temporary flat-namespace view for Go Excel codegen while compiling Python directly from the canonical graph.
tmp_excel_schema="$(mktemp -d)"
trap 'rm -rf "$tmp_excel_schema"' EXIT
python3 -B ./.scripts/shared_enums.py export-flat-view \
    --flatdata-dir .schema/flatdata \
    --excel-dir .schema/excel \
    --output-dir "$tmp_excel_schema"

# Compile Excel schemas into Go and Python object APIs.
for schema in .schema/excel/*.fbs; do
    ./.scripts/flatc -o go -g --go-namespace excel --go-module-name github.com/arisu-archive/arona-flatbuffers/go "$tmp_excel_schema/$(basename "$schema")"
    ./.scripts/flatc -o python --python --gen-object-api "$schema"
done

# Generate Go type-alias forwarders and Python re-exports for shared FlatData enums.
python3 -B ./.scripts/shared_enums.py generate-aliases \
    --flatdata-dir .schema/flatdata \
    --excel-dir .schema/excel \
    --go-flatdata-dir go/flatdata \
    --go-excel-dir go/excel \
    --go-module-name github.com/arisu-archive/arona-flatbuffers/go \
    --python-dir python
