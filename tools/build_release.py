"""Build a reproducible source-based Workbench release ZIP."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent.parent
SUFFIXES = {'.py', '.html', '.css', '.js', '.txt', '.md'}


def build(destination):
    files = [ROOT / 'Start-Workbench.bat', ROOT / 'README.md']
    files.extend(path for folder in ('app', 'tools')
                 for path in (ROOT / folder).rglob('*')
                 if path.is_file() and path.suffix.lower() in SUFFIXES)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, 'w') as archive:
        for path in sorted(files):
            entry = ZipInfo(path.relative_to(ROOT).as_posix())
            content = path.read_bytes().replace(b'\r\n', b'\n')
            if path.suffix.lower() == '.bat':
                content = content.replace(b'\n', b'\r\n')
            archive.writestr(entry, content, compress_type=ZIP_DEFLATED)
    with ZipFile(destination) as archive:
        if archive.testzip() is not None:
            raise OSError(f'ZIP failed verification: {destination}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    build(parser.parse_args().output)
