"""Run the resource trials with the compiler's module root and the repository's fixtures."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TWK = ROOT / "target/twk"
NODE = ROOT / "tools/build/twk_on_node.sh"
DRIVERS = ("main", "evolution", "strict")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("driver", nargs="?", choices=DRIVERS)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        # Compiler imports resolve from src/twinkle.toml. Keep the trial out of src.
        shutil.copy(ROOT / "src/twinkle.toml", project)
        for module in ("compiler", "lib", "tests", "commands"):
            (project / module).symlink_to(ROOT / "src" / module, target_is_directory=True)
        for source in HERE.glob("*.tw"):
            shutil.copy(source, project)
        for name in (args.driver,) if args.driver else DRIVERS:
            entry = project / f"{name}.tw"
            subprocess.run([TWK, "lint", entry], cwd=ROOT, check=True)
            # The other drivers execute generated Wasm through proc.run_wasm.
            runner = TWK if name == "evolution" else NODE
            subprocess.run([runner, "run", entry], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
