#!/bin/bash
set -euo pipefail

tmp_excel_schema="$(mktemp -d)"
trap 'rm -rf "$tmp_excel_schema"' EXIT
python3 -B ./.scripts/shared_enums.py export-flat-view \
    --flatdata-dir ./.schema/flatdata \
    --excel-dir ./.schema/excel \
    --output-dir "$tmp_excel_schema"

# Process the flatbuffers files
go run github.com/arisu-archive/bluearchive-fbs-generator@latest -i ./.schema/flatdata -o ./go/flatdata -p flatdata
go run github.com/arisu-archive/bluearchive-fbs-generator@latest -i "$tmp_excel_schema" -o ./go/excel -p excel -without-decryption

# Run fbsprocessor from its own directory to use its go.mod
(cd cmd/tools/fbsprocessor && go run . -dir ../../../go/flatdata -lang go -p flatdata)
(cd cmd/tools/fbsprocessor && go run . -dir ../../../go/excel -lang go -p excel)

# Install conversion behavior for FlatData object APIs and generate lazy model registries.
python3 -B ./.scripts/process_python_object_api.py --directory ./python/FlatData --package FlatData
python3 -B ./.scripts/process_python_object_api.py --directory ./python/MX/Data/Excel --package MX.Data.Excel --without-decryption

go mod tidy
