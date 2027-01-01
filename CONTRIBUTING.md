# Contributing to dupesweep

Bug reports, questions, documentation fixes and code are all welcome.

New here? Start with an issue labelled
[good first issue](https://github.com/Vasilis414/dupesweep-cli/labels/good%20first%20issue).

## Reporting a problem

Open an [issue](https://github.com/Vasilis414/dupesweep-cli/issues) with the command
you ran, what you expected, what happened, and your operating system, filesystem and
Python version. Remove private file names before pasting output.

## Development setup

```sh
git clone https://github.com/Vasilis414/dupesweep-cli.git
cd dupesweep-cli
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
python -m pip install -e ".[test]"
python -m pytest
```

Tests create their own files in temporary directories.

## Pull requests

- One topic per pull request, with a test for changed behaviour.
- Standard library only.
- Only `delete_duplicates` may remove files, and only after `--delete`. A change
  that could delete more than before needs a test showing what is still protected.
- Stay compatible with Python 3.10 and Linux, macOS and Windows.
