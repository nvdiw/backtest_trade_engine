"""Research entry point that retries bounded empty SMART proposal batches.

On resume the public generator starts from the frozen seed and can encounter
many already-seen candidates before its random state reaches unused proposals.
An empty bounded attempt is not proof that this large frozen grid is exhausted.
Keep the same instance, seed, elites, progress, and duplicate validation. Do not
change any financial calculation, persisted candidate, grid, or search target.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from optimizer_candidates import SmartCandidateGenerator


class ContinuingSmartGenerator(SmartCandidateGenerator):
    def generate(self, count, elites=None, progress=0.0, progress_label=None):
        for attempt in range(32):
            candidates = super().generate(count, elites, progress, progress_label)
            if candidates:
                if attempt:
                    print(f"Research SMART continuation: {attempt} empty proposal batches skipped; "
                          "same seed and generator state retained", flush=True)
                return candidates
        raise RuntimeError("SMART produced no unused candidate after 32 bounded batches; "
                           "do not count this as completing the requested search budget")


def main():
    import optimize
    from tools.research import range_staged_optimize

    original = optimize.SmartCandidateGenerator
    optimize.SmartCandidateGenerator = ContinuingSmartGenerator
    try:
        return range_staged_optimize.main()
    finally:
        optimize.SmartCandidateGenerator = original


if __name__ == "__main__":
    main()
