#!/bin/bash

set -u

usage() {
  cat <<'USAGE'
Usage:
  delegate.sh models
  delegate.sh run [--model ID] [--conversation ID] [--effort LEVEL] [--timeout 2m] \
    ([--file WORKSPACE_RELATIVE_FILE]... | --write) --prompt PROMPT

Read-only runs stage selected files. --write runs in the current workspace and cannot be combined with --file.
USAGE
}

fail() {
  printf 'delegate.sh: %s\n' "$1" >&2
  exit 2
}

find_agy() {
  if located=$(command -v agy); then
    case "$located" in
      /*) printf '%s\n' "$located" ;;
      *) printf '%s/%s\n' "$(pwd -P)" "$located" ;;
    esac
  elif [ -x "$HOME/.local/bin/agy" ]; then
    printf '%s\n' "$HOME/.local/bin/agy"
  else
    return 1
  fi
}

case "${1-}" in
  -h|--help) usage; exit 0 ;;
esac

agy_bin=$(find_agy) || {
  printf 'delegate.sh: agy is unavailable. Install the official Antigravity CLI and sign in through its interactive login flow.\n' >&2
  exit 127
}

command_mode=${1-}
if [ "$command_mode" = models ]; then
  [ "$#" -eq 1 ] || { usage >&2; exit 2; }
else
  [ "$command_mode" = run ] || { usage >&2; exit 2; }
  shift

  model=
  conversation=
  effort=
  write=false
  timeout=2m
  prompt=
  files=()
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --model|--conversation|--effort|--timeout|--file|--prompt)
        option=$1
        [ "$#" -ge 2 ] || fail "missing value for $option"
        value=$2
        shift 2
        case "$option" in
          --model) model=$value ;;
          --conversation) conversation=$value ;;
          --effort) effort=$value ;;
          --timeout) timeout=$value ;;
          --file) files+=("$value") ;;
          --prompt) prompt=$value ;;
        esac
        ;;
      --write)
        write=true
        shift
        ;;
      --)
        shift
        [ "$#" -eq 1 ] || fail 'provide exactly one prompt after --'
        prompt=$1
        shift
        break
        ;;
      -*) fail "unknown option: $1" ;;
      *) fail 'expected --prompt PROMPT or -- PROMPT' ;;
    esac
  done
  case "$prompt" in
    *[![:space:]]*) ;;
    *) fail 'prompt must be nonblank' ;;
  esac
  [ -n "$timeout" ] || fail 'timeout must be nonblank'
  if [ "$write" = true ] && [ "${#files[@]}" -gt 0 ]; then
    fail '--write cannot be combined with --file; write tasks run in the workspace'
  fi
  case "$effort" in
    ''|low|medium|high|xhigh|max) ;;
    *) fail "unsupported effort: $effort" ;;
  esac
  command -v jq >/dev/null 2>&1 || fail 'jq is required to validate Antigravity responses'
fi

caller_dir=$(pwd -P) || fail 'cannot determine physical working directory'
# Read-only runs may not read the home folder, so staged copies have to be outside it.
tmp_root=${TMPDIR:-/tmp}
case "$(cd "$tmp_root" 2>/dev/null && pwd -P)/" in
  "$(cd "$HOME" 2>/dev/null && pwd -P)"/*) tmp_root=/tmp ;;
esac
tmp_dir=$(mktemp -d "$tmp_root/agy-delegate.XXXXXX") || fail 'cannot create temporary directory'
cleanup() { rm -rf "$tmp_dir"; }
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

if [ "$command_mode" = models ]; then
  (cd "$tmp_dir" && "$agy_bin" models)
  exit $?
fi

if [ "$write" = true ]; then
  work_dir=$caller_dir
else
  work_dir="$tmp_dir/work"
  mkdir -p "$work_dir" || fail 'cannot create isolated working directory'
fi

if [ "${#files[@]}" -gt 0 ]; then
  command -v realpath >/dev/null 2>&1 || fail 'realpath is required to resolve input files'
  for relative in "${files[@]}"; do
    case "$relative" in
      ''|/*|..|../*|*/../*|*/..) fail "unsafe workspace-relative path: $relative" ;;
    esac
    source_path="${caller_dir%/}/$relative"
    [ -e "$source_path" ] || fail "input file does not exist: $relative"
    [ -f "$source_path" ] || fail "input is not a regular file: $relative"
    if ! canonical=$(realpath "$source_path" 2>/dev/null); then
      fail "cannot resolve input path: $relative"
    fi
    case "$canonical" in
      "${caller_dir%/}"/*) ;;
      *) fail "input resolves outside the physical workspace: $relative" ;;
    esac
    destination="$work_dir/$relative"
    destination_dir=${destination%/*}
    mkdir -p "$destination_dir" || fail "cannot stage input: $relative"
    cp "$canonical" "$destination" || fail "cannot stage input: $relative"
  done
fi

if [ "$write" = true ]; then
  set -- --mode auto --sandbox --output-format json "--print-timeout=$timeout" "--print=$prompt"
else
  # Plan mode alone still reads any file. Headless agy cannot ask for permission either: an open
  # request ends the turn with an empty answer, while a refusal goes back to the model.
  settings=$(jq -cn --arg home "$HOME" \
    '{permissions: {deny: ["command(*)", "read_file(\($home))"]}}') || fail 'cannot build the permission rules'
  set -- --mode plan --sandbox "--settings=$settings" --output-format json \
    "--print-timeout=$timeout" "--print=$prompt"
fi
[ -z "$model" ] || set -- "$@" "--model=$model"
[ -z "$effort" ] || set -- "$@" "--effort=$effort"
[ -z "$conversation" ] || set -- "$@" "--conversation=$conversation"

cli_stdout="$tmp_dir/.agy.stdout"
cli_stderr="$tmp_dir/.agy.stderr"
# The /model hook must not take a delegated run for the user's own chat.
(cd "$work_dir" && ORCHESTRA_TASK=1 "$agy_bin" "$@") >"$cli_stdout" 2>"$cli_stderr"
cli_status=$?

if [ "$cli_status" -ne 0 ]; then
  [ ! -s "$cli_stderr" ] || cat "$cli_stderr" >&2
  if jq -e 'type == "object" and (.error | type == "string") and (.error | length > 0)' "$cli_stdout" >/dev/null 2>&1; then
    jq -r '.error' "$cli_stdout" >&2
  fi
  exit "$cli_status"
fi

if ! jq -e -s 'length == 1 and (.[0] | type == "object" and .status == "SUCCESS" and (.response | type == "string") and (.response | test("\\S")))' "$cli_stdout" >/dev/null 2>&1; then
  [ ! -s "$cli_stderr" ] || cat "$cli_stderr" >&2
  if jq -e -s 'length == 1 and (.[0] | type == "object" and (.error | type == "string") and (.error | length > 0))' "$cli_stdout" >/dev/null 2>&1; then
    jq -r '.error' "$cli_stdout" >&2
  else
    printf 'delegate.sh: Antigravity did not return one successful JSON response. An empty answer usually means that the model asked for a permission, which headless mode cannot grant.\n' >&2
    [ ! -s "$cli_stdout" ] || cat "$cli_stdout" >&2
  fi
  exit 1
fi

cat "$cli_stdout"
