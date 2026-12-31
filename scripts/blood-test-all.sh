#!/usr/bin/env bash
# Run Blood tests from the repo root and from each package, then Python unit tests.
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if ! command -v blood >/dev/null 2>&1; then
  export PATH="${HOME}/.blood/bin:${PATH}"
fi

pass_runs=0
fail_runs=0

report() {
  local status="$1"
  local dir="$2"
  local passed="$3"
  local failed="$4"
  echo "${status} ${dir}: passed=${passed} failed=${failed}"
  if [ "${status}" = "PASS" ]; then
    pass_runs=$((pass_runs + 1))
  else
    fail_runs=$((fail_runs + 1))
  fi
}

parse_blood_counts() {
  local log="$1"
  local line
  line="$(grep -E 'passed=[0-9]+' "${log}" | tail -n 1 || true)"
  if [ -z "${line}" ]; then
    return 1
  fi
  PARSED_PASSED="$(printf '%s\n' "${line}" | sed -n 's/.*passed=\([0-9][0-9]*\).*/\1/p')"
  PARSED_FAILED="$(printf '%s\n' "${line}" | sed -n 's/.*failed=\([0-9][0-9]*\).*/\1/p')"
  if [ -z "${PARSED_PASSED}" ] || [ -z "${PARSED_FAILED}" ]; then
    return 1
  fi
  return 0
}

run_blood() {
  local dir="$1"
  local label="$2"
  local log
  local code=0
  log="$(mktemp)"
  if ! command -v blood >/dev/null 2>&1; then
    report FAIL "${label}" 0 1
    rm -f "${log}"
    return
  fi
  (cd "${dir}" && blood test --no-color) >"${log}" 2>&1 || code=$?
  if parse_blood_counts "${log}"; then
    if [ "${code}" -eq 0 ] && [ "${PARSED_FAILED}" -eq 0 ]; then
      report PASS "${label}" "${PARSED_PASSED}" "${PARSED_FAILED}"
    else
      report FAIL "${label}" "${PARSED_PASSED}" "${PARSED_FAILED}"
      tail -n 40 "${log}" >&2
    fi
  else
    report FAIL "${label}" 0 1
    tail -n 40 "${log}" >&2
  fi
  rm -f "${log}"
}

run_pyunit() {
  local log
  local code=0
  local ran=""
  local failures=0
  local errors=0
  local skipped=0
  local summary=""
  local failed
  local passed
  log="$(mktemp)"
  (cd "${ROOT}" && python3 -m unittest discover -s tests/unit) >"${log}" 2>&1 || code=$?
  ran="$(grep -E '^Ran [0-9]+ test' "${log}" | tail -n 1 | sed -n 's/^Ran \([0-9][0-9]*\) test.*/\1/p' || true)"
  summary="$(grep -E '^(OK|FAILED)' "${log}" | tail -n 1 || true)"
  if printf '%s\n' "${summary}" | grep -q 'failures='; then
    failures="$(printf '%s\n' "${summary}" | sed -n 's/.*failures=\([0-9][0-9]*\).*/\1/p')"
  fi
  if printf '%s\n' "${summary}" | grep -q 'errors='; then
    errors="$(printf '%s\n' "${summary}" | sed -n 's/.*errors=\([0-9][0-9]*\).*/\1/p')"
  fi
  if printf '%s\n' "${summary}" | grep -q 'skipped='; then
    skipped="$(printf '%s\n' "${summary}" | sed -n 's/.*skipped=\([0-9][0-9]*\).*/\1/p')"
  fi
  if [ -z "${ran}" ]; then
    report FAIL "tests/unit" 0 1
    tail -n 40 "${log}" >&2
    rm -f "${log}"
    return
  fi
  failed=$((failures + errors))
  passed=$((ran - failed - skipped))
  if [ "${passed}" -lt 0 ]; then
    passed=0
  fi
  if [ "${code}" -eq 0 ] && [ "${failed}" -eq 0 ]; then
    report PASS "tests/unit" "${passed}" "${failed}"
  else
    report FAIL "tests/unit" "${passed}" "${failed}"
    tail -n 40 "${log}" >&2
  fi
  rm -f "${log}"
}

run_blood "${ROOT}" "."
run_blood "${ROOT}/blood-corec" "blood-corec"
run_blood "${ROOT}/blood-ebml2" "blood-ebml2"
run_blood "${ROOT}/blood-matroska2" "blood-matroska2"
run_blood "${ROOT}/blood-mkclean" "blood-mkclean"
run_blood "${ROOT}/blood" "blood"
run_pyunit

echo "SUMMARY: passed_runs=${pass_runs} failed_runs=${fail_runs}"
if [ "${fail_runs}" -eq 0 ]; then
  exit 0
fi
exit 1
