"""Run OGGI as a module or from its exact path in an agent subprocess."""
if not __package__:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oggi.cli import main

if __name__ == "__main__":
    main()
