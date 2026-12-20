"""Privacy gate. Report counts only, never offending personal values."""
from pathlib import Path
from collections import Counter
from xml.etree import ElementTree
import os
import zipfile

def privacy_problems(folder):
    findings = Counter()
    user = os.environ.get('USERNAME') or os.environ.get('USER', '')
    # A user name alone is often a common word ("user", "test"), so it is only searched as a profile path.
    names = [f'users{sep}{user}' for sep in ('\\', '/')] if len(user) >= 4 else []
    names.extend(v.strip() for v in os.environ.get('RELEASE_PRIVATE_TERMS', '').split(';') if v.strip())
    needles = {v.encode(enc).lower() for name in names for v in (name, name.lower())
               for enc in ('utf-8', 'utf-16-le', 'utf-16-be')}
    def inspect(data):
        b = data.lower()
        if any(token in b for token in needles):
            findings['private term'] += 1
        if b'\\onedrive\\' in b or b'/onedrive/' in b or 'onedrive\\'.encode('utf-16-le') in b:
            findings['OneDrive path'] += 1
    def io_error(_):
        findings['read error'] += 1
    for base, dirs, files in os.walk(folder, onerror=io_error):
        for name in dirs + files:
            p = Path(base) / name
            inspect(name.encode('utf-8', 'surrogatepass'))
            if p.is_symlink() or (hasattr(p, 'is_junction') and p.is_junction()):
                findings['link'] += 1
                continue
            if name.lower() == '__pycache__' or p.suffix.lower() in ('.pyc', '.pyo'):
                findings['loose Python cache'] += 1
            if name in dirs:
                continue
            try:
                inspect(p.read_bytes())
                if p.suffix.lower() in ('.pptx', '.docx', '.xlsx', '.pptm', '.xlsm', '.docm'):
                    with zipfile.ZipFile(p) as z:
                        for item in z.infolist():
                            if item.is_dir():
                                continue
                            body = z.read(item)
                            inspect(body)
                            if item.filename.lower() == 'docprops/core.xml':
                                for e in ElementTree.fromstring(body):
                                    if e.tag.split('}')[-1] in ('creator','lastModifiedBy') and (e.text or '').strip():
                                        findings['Office author'] += 1
                            if item.filename.lower().endswith('.rels') and b'file:///' in body.lower():
                                findings['Office local link'] += 1
            except (OSError, ValueError, RuntimeError, NotImplementedError, EOFError, zipfile.BadZipFile,
                    ElementTree.ParseError):
                findings['unreadable file'] += 1
    return ['Privacy check: %s (%d)' % (k, v) for k,v in sorted(findings.items())]

