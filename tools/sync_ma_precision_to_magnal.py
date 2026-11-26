"""Prepare or apply a hash-guarded MA SDK copy repair, with repository-local backups."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / 'outputs/audits/ma_precision_20261112/magnal_compatibility'
TARGET = ROOT.parent / 'magnal'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--audit-dir', type=Path, default=AUDIT)
    args = parser.parse_args()
    audit = args.audit_dir.resolve()
    if not audit.is_relative_to((ROOT / 'outputs').resolve()):
        raise ValueError('Audit evidence must remain under this repository outputs directory')
    audit.mkdir(parents=True, exist_ok=True)
    plan_file = audit / 'plan.json'
    if not args.apply:
        # Magnal owns its descriptor (including legacy/live routing and UI
        # metadata). Only strategy source and search-profile copies are vendored.
        paths = [p for p in (ROOT/'strategies/ma').rglob('*') if p.is_file() and
                 (p.suffix == '.py' or p.suffix == '.json' and p.parent.name == 'profiles')]
        pairs = [(p, p.relative_to(ROOT)) for p in paths]
        pairs.append((ROOT/'indicators.py',Path('trading/strategy_sdk/indicators.py')))
        changes=[]
        for source,relative in pairs:
            destination=(TARGET/relative).resolve()
            if not destination.is_relative_to(TARGET.resolve()):
                raise ValueError('Target is outside the named Magnal compatibility package')
            if digest(source)==digest(destination):
                continue
            changes.append(dict(source=str(source),target=str(destination),relative=relative.as_posix(),
                                before_sha256=digest(destination),after_sha256=digest(source)))
        plan=dict(target=str(TARGET.resolve()),changes=changes)
        plan_file.write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(plan,indent=2))
        return
    plan=json.loads(plan_file.read_text(encoding='utf-8'))
    if Path(plan['target']).resolve()!=TARGET.resolve():
        raise ValueError('Plan target changed')
    for item in plan['changes']:
        target=Path(item['target']);source=Path(item['source'])
        if not target.resolve().is_relative_to(TARGET.resolve()):
            raise ValueError('Target escaped the named Magnal compatibility package')
        if digest(target)!=item['before_sha256'] or digest(source)!=item['after_sha256']:
            raise ValueError(f'Concurrent file change: {target}; rebuild and review the plan')
    # All concurrent-change checks complete before writing any destination.
    for item in plan['changes']:
        target=Path(item['target'])
        if target.is_file():
            backup=audit/'before'/item['relative']
            backup.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(target,backup)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(item['source'],target)
        if digest(target)!=item['after_sha256']:
            raise ValueError(f'Copy verification failed: {target}')
    (audit/'applied.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8')
    print(f'Updated {len(plan["changes"])} compatibility source files; backups: {audit / "before"}')


if __name__=='__main__':main()
