# dupesweep

[![CI](https://github.com/Vasilis414/dupesweep-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/Vasilis414/dupesweep-cli/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Find duplicate files and see how much space you would get back, before anything
is deleted.** Files are compared by content, not name. No dependencies, no GUI,
no upsell.

```console
$ dupesweep Downloads Pictures
3.3 MB x 3  (6.7 MB reclaimable)
  keep  Pictures/holiday.mp4
  dup   Downloads/holiday.mp4
  dup   Downloads/old/holiday (1).mp4

878.9 KB x 2  (878.9 KB reclaimable)
  keep  Pictures/cat.jpg
  dup   Downloads/cat.jpg

Scanned 6 files. 2 duplicate sets, 7.5 MB reclaimable.
Nothing was deleted. Run again with --delete to remove the "dup" files.
```

```console
$ dupesweep Downloads Pictures --delete
...
Permanently delete 3 files (7.5 MB)? [y/N] y
Deleted 3 files, freed 7.5 MB.
```

## Install

```sh
pip install git+https://github.com/Vasilis414/dupesweep-cli.git
```

[pipx](https://pipx.pypa.io/) works too:
`pipx install git+https://github.com/Vasilis414/dupesweep-cli.git`.

It is not on PyPI yet (coming). The package is `dupesweep-cli`; the command is
`dupesweep`.

## Usage

```sh
dupesweep ~/Downloads                          # report only
dupesweep photos backup --ext jpg,png,heic     # only some types
dupesweep . --min-size 10M                     # only the big wins
dupesweep projects --exclude node_modules      # skip folders or files
dupesweep music --keep shortest-path --delete  # delete, after asking
dupesweep music --move-to ~/aside              # set duplicates aside instead
dupesweep music --json > report.json           # for scripts
```

## Options

| Option | Effect |
| --- | --- |
| `--min-size SIZE` | Ignore smaller files (`500`, `100K`, `5M`, `2G`; 1K = 1024). Default 1 byte |
| `--ext LIST` | Only these extensions, comma separated, ignoring case |
| `--exclude GLOB` | Skip matching names or paths (repeatable) |
| `--hidden` | Include files and folders starting with `.` |
| `--follow-symlinks` | Follow symlinks; reporting only |
| `--keep oldest\|newest\|shortest-path` | Which copy to keep, by modification time or path (default `oldest`) |
| `--delete` | Delete the `dup` files after confirmation |
| `--move-to DIR` | Move the `dup` files into `DIR`, keeping their folder layout, after confirmation; never overwrites |
| `-y`, `--yes` | Do not ask (with `--delete` or `--move-to`) |
| `--json` | Print JSON, including SHA-256 values and errors |

Exit code is 0 on success, 1 if `--delete`/`--move-to` was declined or could
not remove or move everything, 2 for bad arguments.

## How it decides

Files are grouped by size, then by a hash of their first and last 64 KB, and only
the survivors are read in full and compared by SHA-256. Most files are never read
completely.

## Safety notes

- Read-only unless you pass `--delete` or `--move-to`, and then any answer but
  `y` or `yes` means no. Deletion is permanent: there is no trash can or undo.
  `--move-to DIR` instead mirrors each duplicate's full path under `DIR`
  (so files from different roots cannot collide), never overwrites an
  existing file there, and `DIR` must not be inside a scanned path.
- Just before deleting or moving, both the kept file and the duplicate are
  hashed again. If either changed, it is left alone.
- **Identical does not mean unneeded.** Projects and applications often need their
  own copy of a file. Read the list before saying yes.
- `.git`, `.hg`, `.svn` and macOS bundles such as `.app` and `.photoslibrary` are
  skipped during a scan, and `--delete` is refused inside them or on a filesystem root.
- Symlinks are not followed by default, and `--delete` cannot follow them.
- Hard links are one file: they are not reported as copies of each other, and a
  duplicate that has other hard links is not deleted because it would free nothing.
- Do not scan one network share through two different mount points; the same file
  can then look like two copies.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © 2027 Vasilis Papaspyrou
