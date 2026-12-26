#!/usr/bin/env python3
"""Compare private native preflights, without PHP, SQL, locks or mutation.

This is historical evidence, not current reader readiness or authorization.
The report intentionally contains no paths, hashes or configuration values.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

LANGUAGES = ('fr', 'en')
SCHEMA_TABLES = ('wk_argument_graph_change', 'wk_argument_graph_edge', 'wk_argument_graph_page')
PARTS = ('settings_sha256', 'components_sha256', 'hook_descriptions_sha256',
         'wikidebates_source_sha256', 'versions_sha256', 'native_config_sha256')
DIGEST = re.compile(r'[0-9a-f]{64}\Z')
STAMP = re.compile(r'[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}\Z')
MAX_REPORTS = 4096
MAX_ENTRIES = 20000


def require(ok):
    if not ok:
        raise ValueError('invalid private evidence')


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                           ensure_ascii=True).encode('ascii')).hexdigest()


def private_directory(path):
    st = path.lstat()
    require(path.is_absolute() and path.resolve(strict=True) == path and
            stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and
            stat.S_IMODE(st.st_mode) == 0o700)


def read_private(path, limit=65536):
    private_directory(path.parent)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid() and
                before.st_nlink == 1 and stat.S_IMODE(before.st_mode) == 0o600 and
                0 < before.st_size <= limit)
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    live = path.lstat()
    def identity(st):
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns,
                st.st_mode, st.st_uid, st.st_nlink)
    require(len(raw) == before.st_size and identity(before) == identity(after) == identity(live))
    return raw


def preflight(path):
    rows = [parse(line) for line in read_private(path, 4 * 1024 * 1024).splitlines()]
    rows = [row for row in rows if isinstance(row, dict) and row.get('event') == 'preflight']
    require(len(rows) == 1)
    row = rows[0]
    require(row.get('coverage_certified') is False and row.get('readers_enabled') is False)
    return row


def digest_ok(value):
    return isinstance(value, str) and DIGEST.fullmatch(value) is not None


def schema_ok(value):
    return (isinstance(value, dict) and set(value) == set(SCHEMA_TABLES) and
            all(digest_ok(v) for v in value.values()))


def classify(review, review_path, row):
    installed = row.get('reviewed_installation')
    install_matches = (isinstance(installed, dict) and
                       installed.get('schema_sha256') == review['schema_sha256'] and
                       installed.get('capture_sha256') == review['capture_sha256'] and
                       installed.get('checkpoint_state') in ('unsealed', 'published'))
    shared = (row.get('configured_review_descriptor_sha256') == fingerprint(review) and
              row.get('configured_review_source_sha256') == hashlib.sha256(os.fsencode(str(review_path))).hexdigest())
    version = 2 if 'maintenance_compatibility_sha256' in review else 1
    field = 'maintenance_compatibility_sha256' if version == 2 else 'runtime_sha256'
    expected = review['maintenance_compatibility_sha256' if version == 2 else 'maintenance_runtime_sha256']
    require(digest_ok(expected))
    parts = row.get('runtime_parts')
    complete = (digest_ok(row.get('runtime_sha256')) and digest_ok(row.get(field)) and
                isinstance(parts, dict) and set(parts) == set(PARTS) and
                all(digest_ok(parts[k]) for k in PARTS))
    flags = {'ready': row.get('ready') is True, 'database': row.get('database_sha256') == review['database_sha256'],
             'installation': install_matches, 'shared_review': shared}
    bound = all(flags.values())
    status = ('unbound' if not bound else 'incomplete' if not complete else
              'matches' if row[field] == expected else 'runtime_mismatch')
    return status, flags, version, parts if complete else None


def report(runs, review_dir, now, max_reports=MAX_REPORTS):
    private_directory(runs)
    private_directory(review_dir)
    require(type(max_reports) is int and 1 <= max_reports <= MAX_REPORTS)
    paths = {lang: review_dir / (lang + '-review.json') for lang in LANGUAGES}
    raw_reviews = {lang: read_private(paths[lang], 16384) for lang in LANGUAGES}
    reviews = {lang: parse(raw_reviews[lang]) for lang in LANGUAGES}
    require(all(review.get('language') == lang and schema_ok(review.get('schema_sha256')) and
                all(digest_ok(review.get(k)) for k in
                ('database_sha256', 'capture_sha256', 'maintenance_runtime_sha256'))
                for lang, review in reviews.items()))
    names = []
    with os.scandir(runs) as entries:
        for count, entry in enumerate(entries, 1):
            require(count <= MAX_ENTRIES)
            if STAMP.fullmatch(entry.name):
                names.append(entry.name)
    names.sort(reverse=True)
    latest, reference = {}, {}
    examined = 0
    for name in names[:max_reports]:
        examined += 1
        try:
            stamp = dt.datetime.strptime(name[:16], '%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc).timestamp()
            if stamp > now:
                continue
            folder = runs / name
            summary = parse(read_private(folder / 'summary.json'))
            if summary.get('mode') != 'maintain-reviewed' or any(k.startswith('handoff') for k in summary):
                continue
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        for lang in LANGUAGES:
            if lang in reference:
                continue
            try:
                row = preflight(folder / (lang + '-preflight.jsonl'))
                status, flags, version, parts = classify(reviews[lang], paths[lang], row)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                # Record missing/invalid evidence in the latest ordinary attempt;
                # never silently present an older valid report as the latest.
                if lang not in latest:
                    latest[lang] = (stamp, 'unavailable', None, None, None)
                continue
            if lang not in latest:
                latest[lang] = (stamp, status, flags, version, parts)
            if status == 'matches':
                reference[lang] = (stamp, parts)
        if set(reference) == set(LANGUAGES):
            break
    require(all(read_private(paths[lang], 16384) == raw_reviews[lang] for lang in LANGUAGES))
    result = {'historical_only': True, 'reports_examined': examined,
              'search_truncated': examined == max_reports and len(names) > examined, 'wikis': {}}
    for lang in LANGUAGES:
        stamp, status, flags, version, parts = latest.get(lang, (None, 'unavailable', None, None, None))
        baseline_stamp, baseline = reference.get(lang, (None, None))
        changed = ([key.removesuffix('_sha256') for key in PARTS if parts[key] != baseline[key]]
                   if parts is not None and baseline is not None and status in ('matches', 'runtime_mismatch') else None)
        result['wikis'][lang] = {'status': status, 'review_version': version, 'binding': flags,
            'latest_age_seconds': int(now - stamp) if stamp is not None else None,
            'reference_age_seconds': int(now - baseline_stamp) if baseline_stamp is not None else None,
            'changed_exact_runtime_parts': changed}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs', type=Path, required=True)
    parser.add_argument('--reviews', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = report(args.runs, args.reviews, time.time())
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        print(json.dumps({'historical_only': True, 'status': 'unavailable'}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0 if all(row['status'] != 'unavailable' for row in result['wikis'].values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
