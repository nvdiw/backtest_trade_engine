"""Bounded replay memory with stable, mergeable retention priorities."""
import hashlib
import json

from optimizer_learning import _surrogate_target


SAMPLE_METHOD = 'stable_hash_50_recent_25_elite_25_v1'


def cycle_number(record):
    prefix = str(record.get('candidate_id', '')).split('-', 1)[0]
    return int(prefix[1:]) if prefix.startswith('c') and prefix[1:].isdigit() else -1


def balanced_history(history, limit):
    """Retain independent hash/recency/elite cores, then fill overlaps by hash.

    Stable hash priorities protect a uniform replay core across repeated merges;
    unlike score quantiles, its membership does not drift with each compaction.
    Older cache rows already discarded cannot be reconstructed by this function.
    """
    rows = list(history)
    limit = max(2, int(limit))
    if len(rows) <= limit:
        return rows
    def identity(row):
        return str(row.get('candidate_id') or json.dumps(row['params'], sort_keys=True, separators=(',', ':')))
    ids = [identity(row) for row in rows]
    priorities = [hashlib.sha256(value.encode()).hexdigest() for value in ids]
    hashed = sorted(range(len(rows)), key=lambda i: (priorities[i], ids[i]))
    scores = sorted(range(len(rows)), key=lambda i: (_surrogate_target(rows[i]), ids[i]))
    recent = sorted(range(len(rows)), key=lambda i: (-cycle_number(rows[i]), priorities[i]))
    uniform_count = max(1, limit // 2)
    recent_count = limit // 4
    # One low-score anchor helps retain the failure boundary.
    elite_count = max(0, limit - uniform_count - recent_count - 1)
    selected = set(hashed[:uniform_count]) | set(recent[:recent_count]) | {scores[0]}
    if elite_count:
        selected.update(scores[-elite_count:])
    for index in hashed:
        if len(selected) >= limit:
            break
        selected.add(index)
    return [rows[i] for i in scores if i in selected]
