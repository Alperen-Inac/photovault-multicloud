"""Cross-platform packaging script for the AWS Lambda photo processor.

Builds lambda/deployment.zip containing handler.py and Linux x86_64 wheels (Pillow)
compatible with AWS Lambda Python 3.12 runtime, even when executed on Windows or macOS.
"""

from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


def main() -> None:
    lambda_dir = Path(__file__).resolve().parent
    build_dir = lambda_dir / "build"
    zip_path = lambda_dir / "deployment.zip"

    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)

    if zip_path.exists():
        zip_path.unlink()

    print("Installing AWS Lambda dependencies for manylinux2014_x86_64 (Python 3.12)...")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--requirement",
            str(lambda_dir / "requirements.txt"),
            "--target",
            str(build_dir),
            "--platform",
            "manylinux2014_x86_64",
            "--implementation",
            "cp",
            "--python-version",
            "3.12",
            "--only-binary=:all:",
            "--upgrade",
            "--quiet",
        ],
        check=True,
    )

    shutil.copy2(lambda_dir / "handler.py", build_dir / "handler.py")

    print(f"Creating {zip_path}...")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(build_dir.rglob("*")):
            if file_path.is_file() and "__pycache__" not in file_path.parts:
                arcname = file_path.relative_to(build_dir)
                zf.write(file_path, arcname)

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Built {zip_path.name} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
