#!/usr/bin/env bash
set -euo pipefail

usage="usage: scripts/equivalence.sh <base-ref> [<head-ref>]"
if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    printf '%s\n' "$usage" >&2
    exit 2
fi

repo="$(git rev-parse --show-toplevel)"
python="$repo/.venv/bin/python"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
base_ref="$1"
head_ref="${2:-HEAD}"

(cd "$repo" && uv sync --locked --quiet)
python_home="$("$python" -c 'import sys; print(sys.base_prefix)')"
stub="$work/openai_stub.py"
git -C "$repo" show "$head_ref:scripts/openai_stub.py" > "$stub"

no_key_cases=(
    "main.py data/documents.json"
    "main.py data/missing.json"
    "main.py data/broken.json"
    "main.py"
    "main.py --help"
    "main.py data/documents.json bogus"
    "main.py data/documents.json search --user per.vall"
    "main.py data/documents.json search --user per.vall --query budget"
    "main.py data/documents.json search --user per.vall --query NV-19"
    "main.py data/documents.json search --user ny.anstalld --query budget"
    "main.py data/documents.json search --user ny.anstalld --query nv-"
    "main.py data/documents.json search --user nobody --query x"
    "main.py data/documents.json embed"
    "main.py data/documents.json semantic --user per.vall --query budget"
    "main.py data/documents.json semantic --user nobody --query budget"
    "main.py data/documents.json semantic --user per.vall --query budget --top-k 0"
    "check_leaks.py"
)
key_cases=(
    "calls main.py data/documents.json embed"
    "cached main.py data/documents.json embed"
    "calls main.py data/documents.json semantic --user per.vall --query budget"
    "calls main.py data/documents.json semantic --user per.vall --query budget --top-k 3"
    "calls check_leaks.py"
)

record() {
    local out="$1" app="$2" cwd="$3"
    shift 3
    mkdir -p "$out"
    printf '%s\n' "$*" > "$out/argv"
    local code=0
    (cd "$cwd" && "$@") > "$out/stdout" 2> "$out/stderr" || code=$?
    printf '%s\n' "$code" > "$out/exit"
    sed -i.bak "s|$app|<APP>|g; s|$work/$side|<SIDE>|g; s|$work/out/$side|<OUT>|g; s|$work|<WORK>|g; s|$python_home|<PYTHON>|g; s|$repo|<REPO>|g; s|, line [0-9]*,|, line N,|g" "$out/argv" "$out/stdout" "$out/stderr"
    rm "$out/argv.bak" "$out/stdout.bak" "$out/stderr.bak"
}

manifest() {
    (cd "$1" && find . -type f -print0 | sort -z | xargs -0 sha256sum)
}

for side in base head; do
    ref="$base_ref"
    if [ "$side" = head ]; then
        ref="$head_ref"
    fi
    app="$work/$side/app"
    elsewhere="$work/$side/elsewhere"
    out="$work/out/$side"
    mkdir -p "$app" "$elsewhere" "$out"
    git -C "$repo" archive "$ref" | tar -xf - -C "$app"
    git -C "$repo" rev-parse "$ref" > "$work/$side.sha"
    printf '{' > "$app/data/broken.json"
    manifest "$work/$side" > "$work/$side.before"
    n=0
    for case in "${no_key_cases[@]}"; do
        n=$((n + 1))
        read -r -a argv <<< "$case"
        record "$out/$(printf 'nokey-%02d' "$n")" "$app" "$app" \
            env -u OPENAI_API_KEY PYTHONPATH="$app/src" PYTHONDONTWRITEBYTECODE=1 "$python" "${argv[@]}"
    done
    record "$out/nokey-empty-path" "$app" "$app" \
        env -u OPENAI_API_KEY PYTHONPATH="$app/src" PYTHONDONTWRITEBYTECODE=1 "$python" main.py ""
    n=0
    for case in "${key_cases[@]}"; do
        n=$((n + 1))
        read -r -a argv <<< "$case"
        expect="${argv[0]}"
        argv=("${argv[@]:1}")
        call="$out/$(printf 'key-%02d' "$n")"
        mkdir -p "$call"
        for i in "${!argv[@]}"; do
            case "${argv[$i]}" in
                *.py | data/*) argv[i]="$app/${argv[$i]}" ;;
            esac
        done
        record "$call" "$app" "$elsewhere" \
            env OPENAI_API_KEY=sk-equivalence-check REQUESTS_FILE="$call/requests" \
            PYTHONPATH="$app/src" PYTHONDONTWRITEBYTECODE=1 "$python" "$stub" "${argv[@]}"
        if [ "$expect" = calls ] && [ ! -s "$call/requests" ]; then
            printf 'NO REQUESTS %s at %s: the stub took no call, so the comparison proves nothing\n' "${call##*/}" "$ref" >&2
            tail -n 3 "$call/stderr" >&2
            exit 1
        fi
    done
    cp "$app/reports/report.md" "$out/report.md"
    manifest "$work/$side" > "$work/$side.after"
    diff "$work/$side.before" "$work/$side.after" | grep '^[<>]' > "$out/writes" || true
done

calls="$(find "$work/out/base" -name exit | wc -l | tr -d ' ')"
if diff -r "$work/out/base" "$work/out/head"; then
    printf 'IDENTICAL base=%s head=%s calls=%s\n' "$(cat "$work/base.sha")" "$(cat "$work/head.sha")" "$calls"
else
    printf 'DIFFERENT base=%s head=%s\n' "$(cat "$work/base.sha")" "$(cat "$work/head.sha")"
    exit 1
fi
