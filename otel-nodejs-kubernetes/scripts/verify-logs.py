#!/usr/bin/env python3
"""Read Pino JSON lines on stdin. Print the first valid trace_id, or exit 1 if none has one."""
import json
import re
import sys

for line in sys.stdin:
    try:
        record = json.loads(line)
    except (ValueError, TypeError):
        continue
    trace_id = record.get('trace_id')
    span_id = record.get('span_id')
    if (isinstance(trace_id, str) and re.fullmatch(r'[0-9a-f]{32}', trace_id)
            and isinstance(span_id, str) and re.fullmatch(r'[0-9a-f]{16}', span_id)):
        print(trace_id)
        sys.exit(0)

print('FAIL: no Pino line with trace_id and span_id. Is instrumentation loaded before pino?',
      file=sys.stderr)
sys.exit(1)
