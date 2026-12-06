#!/usr/bin/env python3
"""Rebuild the step-15 input using only verified public GitHub blobs and fixtures."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile

ROOT = Path(__file__).resolve().parent


def require(condition, message):
	if not condition:
		raise SystemExit(message)


def digest(data):
	return hashlib.sha256(data).hexdigest()


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument('fork', type=Path)
	parser.add_argument('output', type=Path)
	args = parser.parse_args()
	fork = args.fork.resolve(strict=True)
	manifest = json.loads((ROOT / 'capture-manifest.json').read_text())
	require(manifest['format'] == 'wd-category-lab-input-v1', 'Unexpected manifest')
	require(manifest['source_trees_identical'] and not manifest['wiki_edits_requested'], 'Unexpected evidence')
	files = manifest['wikis']['fr']['files']
	require(files == manifest['wikis']['en']['files'] and len(files) == 170, 'Unexpected file set')
	payload = {}
	for name, sha in files.items():
		path = PurePosixPath(name)
		require(not path.is_absolute() and '..' not in path.parts, 'Unsafe file name')
		file = fork / name
		require(file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(fork), 'Missing or unsafe public file: ' + name)
		data = file.read_bytes()
		require(digest(data) == sha, 'Public source differs from capture: ' + name)
		payload[manifest['wikis']['fr']['prefix'] + '/' + name] = data
	for lang in ('fr', 'en'):
		data = (ROOT / (lang + '-public-sources.jsonl')).read_bytes()
		rows = [json.loads(line) for line in data.splitlines()]
		for row in rows:
			require(row['type'] == 'public-source' and row['namespace'] in (10, 106), 'Unexpected fixture')
			if row['status'] == 'ok':
				require(digest(row['source'].encode()) == row['sha256'], 'Public fixture mismatch')
			else:
				require(lang == 'fr' and row['title'] == 'Interlangue' and row['status'] == 'missing-or-unavailable', 'Missing required fixture')
		require(sum(row['namespace'] == 106 and row['status'] == 'ok' for row in rows) == 4, 'Incomplete form set')
		payload[lang + '.jsonl'] = data
	payload['manifest.json'] = (ROOT / 'capture-manifest.json').read_bytes()
	with zipfile.ZipFile(args.output, 'x', zipfile.ZIP_DEFLATED) as archive:
		for name, data in payload.items():
			archive.writestr(name, data)
	with zipfile.ZipFile(args.output) as archive:
		require(archive.testzip() is None and len(archive.namelist()) == 173, 'Invalid archive')
	print('170/170 captured PageForms files verified against public checkout; 8 public forms verified.')


if __name__ == '__main__':
	main()
