"""Lightweight saved Word page metadata."""
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET

def saved_word_pages(source, archive=None):
    if Path(source).suffix.lower() != '.docx':
        return None
    try:
        if archive is None:
            with zipfile.ZipFile(source) as doc:
                return saved_word_pages(source, archive=doc)
        properties = ET.fromstring(archive.read('docProps/app.xml'))
        pages = int(properties.findtext('{*}Pages', '0'))
        return pages if pages > 0 else None
    except (OSError, ValueError, KeyError, ET.ParseError, zipfile.BadZipFile, RuntimeError):
        return None
