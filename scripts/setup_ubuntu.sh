#!/usr/bin/env bash
# Installs everything lean-tax used on a fresh Ubuntu 24.04 machine. Only the Lean toolchain is needed to check the
# proofs; the solvers and oracles are for rerunning the search and the oracle comparison (docs/REPRODUCING.md).
# Pinned: Lean v4.36.0, SoPlex 8.0.2 (exact rational mode), HiGHS (highspy 1.16.1), SCIP (pyscipopt 6.3.0),
# Tax-Calculator 6.9.1, PolicyEngine-US 2.235.1, Owl @3220bc1 (each oracle in its own venv).
set -euxo pipefail
REQ=$(cd "$(dirname "$0")/.." && pwd)/py/requirements.txt
export DEBIAN_FRONTEND=noninteractive
exec > >(tee -a ~/lean-tax-setup.log) 2>&1

sudo apt-get update -y
sudo apt-get install -y libgmp-dev libmpfr-dev libboost-dev libboost-program-options-dev \
  libboost-serialization-dev zlib1g-dev build-essential jq time cmake git curl bc

# Lean toolchain
if ! command -v elan >/dev/null && [ ! -x ~/.elan/bin/elan ]; then
  curl -sSfL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | sh -s -- -y --default-toolchain leanprover/lean4:v4.36.0
fi
# shellcheck disable=SC1090,SC1091
source ~/.elan/env
elan toolchain install leanprover/lean4:v4.36.0
lean --version

# SoPlex (exact rational LP) from source
mkdir -p ~/opt/src && cd ~/opt/src
if [ ! -x ~/opt/soplex/bin/soplex ]; then
  [ -d soplex-src ] || git clone --depth 1 --branch v8.0.2 https://github.com/scipopt/soplex.git soplex-src
  cmake -S soplex-src -B soplex-build -DCMAKE_BUILD_TYPE=Release -DGMP=on -DMPFR=on -DBOOST=on \
    -DCMAKE_INSTALL_PREFIX=$HOME/opt/soplex
  cmake --build soplex-build -j"$(nproc)"
  cmake --install soplex-build
fi
~/opt/soplex/bin/soplex --version || true

# Python venvs (Python 3.13 via uv)
export PATH=$HOME/.local/bin:$PATH
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.13
mk() { [ -d ~/venvs/$1 ] || uv venv --python 3.13 ~/venvs/$1; }
mk search;  uv pip install --python ~/venvs/search/bin/python -r "$REQ"
mk taxcalc; uv pip install --python ~/venvs/taxcalc/bin/python taxcalc==6.9.1
mk pe;      uv pip install --python ~/venvs/pe/bin/python policyengine-us==2.235.1
mk owl;     uv pip install --python ~/venvs/owl/bin/python "owlplanner @ git+https://github.com/mdlacasse/Owl@3220bc1587c6bbb38e29f2e5f3710326230debaf"

for v in search taxcalc pe owl; do ~/venvs/$v/bin/python -c "import sys; print('$v', sys.version)"; done
~/venvs/search/bin/python -c "import highspy, scipy, pyscipopt; print('scip', pyscipopt.Model().version())"
~/venvs/taxcalc/bin/python -c "import taxcalc; print('taxcalc', taxcalc.__version__)"
~/venvs/pe/bin/python -c "import policyengine_us; print('pe ok')"
~/venvs/owl/bin/python -c "import owlplanner; print('owl ok')"
echo SETUP_DONE
