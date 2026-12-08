#!/usr/bin/env bash
# Fast checks that need no cluster: syntax, YAML parsing, unit tests,
# and that collector/config.yaml matches the ConfigMap in k8s/collector.yaml.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
node --check "$ROOT/app/server.js"
node --check "$ROOT/app/tracing.js"
node --check "$ROOT/app/test.js"
for s in "$ROOT"/scripts/*.sh; do bash -n "$s"; done
python3 - "$ROOT" <<'PYCODE'
from pathlib import Path
import sys, yaml
root = Path(sys.argv[1])
for p in sorted(list((root/'k8s').glob('*.yaml')) + list((root/'collector').glob('*.yaml'))):
    docs = [d for d in yaml.safe_load_all(p.read_text()) if d is not None]
    assert docs and all(isinstance(d, dict) for d in docs), p
    print(f'YAML OK: {p.relative_to(root)} ({len(docs)} document(s))')
configured = yaml.safe_load((root/'collector/config.yaml').read_text())
embedded = yaml.safe_load(list(yaml.safe_load_all((root/'k8s/collector.yaml').read_text()))[0]['data']['config.yaml'])
assert configured == embedded, 'collector/config.yaml differs from the ConfigMap in k8s/collector.yaml'
print('Collector ConfigMap matches collector/config.yaml')
PYCODE
(cd "$ROOT/app" && npm ci --no-audit --no-fund >/dev/null && npm test)
echo 'Local checks passed.'
