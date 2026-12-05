"""Poll two local demonstration feeds. CRM and document portals are not connected."""
import hashlib
import json
from pathlib import Path
from .engine import iso

def scan(workflow, root):
    counts={'crm':0,'documents':0,'errors':0}
    for source in ('crm','documents'):
        folder=Path(root)/source
        folder.mkdir(parents=True,exist_ok=True)
        for p in sorted(folder.iterdir()):
            if not p.is_file() or p.name.startswith('.'): continue
            raw=p.read_bytes() if p.stat().st_size<=250_000 else b''
            key=source+':'+hashlib.sha256(raw if raw else p.name.encode()).hexdigest()
            try:
                if not raw: raise ValueError('Empty or oversized feed item; manual review required')
                if source=='crm':
                    if p.suffix.lower()!='.json': raise ValueError('CRM feed accepts JSON events only')
                    changed=workflow.intake_event(key,json.loads(raw.decode('utf-8')))
                else:
                    if p.suffix.lower()!='.txt':
                        raise ValueError('This POC accepts UTF-8 text only; PDF, scans and other formats need manual conversion and review')
                    changed=workflow.intake_document(key,p.name,raw.decode('utf-8'))
                counts[source]+=int(changed)
            except (ValueError,UnicodeError,KeyError,TypeError) as exc:
                counts['errors']+=1
                with workflow.db() as c:
                    c.execute('INSERT OR IGNORE INTO feed_errors VALUES(?,?,?,?)',
                        (key,source,f'{p.name}: {str(exc)[:250]}',iso(workflow.clock())))
    return counts
