#!/usr/bin/env bash
# Prepare one BugsInPy project for harness.py: BugsInPy (pinned), the project's repository, and a Python 3.11
# environment with Verdict (this checkout), the test tools and the project's own dependencies.
set -euo pipefail
P="$1"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
ROOT="${REALBUGS_ROOT:-$HERE}"
PY="${REALBUGS_PYTHON:-python3.11}"
cd "$ROOT"
if [ ! -d BugsInPy ]; then
  git clone -q https://github.com/soarsmu/BugsInPy.git
  git -C BugsInPy checkout -q 11c5f1eea954a42132cfd06bf257766a7963e0fd
fi
url="$(grep github_url "BugsInPy/projects/$P/project.info" | cut -d'"' -f2)"
[ -d "src_$P" ] || git clone -q "$url" "src_$P"
[ -d "venv_$P" ] || "$PY" -m venv "venv_$P"
"venv_$P/bin/pip" install -q --upgrade pip
"venv_$P/bin/pip" install -q -e "$REPO" pytest pytest-mock mock
case "$P" in
  thefuck)      deps="psutil colorama six decorator pyte pexpect pytest-benchmark" ;;
  PySnooper)    deps="python-toolbox future decorator" ;;
  cookiecutter) deps="binaryornot Jinja2<3.0.0 click>=7.0 poyo jinja2-time python-slugify requests MarkupSafe<2.0.0 freezegun pytest-cov future" ;;
  tqdm)         deps="nose numpy pandas" ;;
  *)            deps="" ;;
esac
[ -z "$deps" ] || "venv_$P/bin/pip" install -q $deps
echo "ready: $P"
