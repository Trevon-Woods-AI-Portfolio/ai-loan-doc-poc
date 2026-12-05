"""Bounded local upload extraction. No OCR, cloud service or automatic verification."""
import base64
import binascii
import hashlib
import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

MAX_UPLOAD_BYTES = 2_000_000
MAX_TEXT_CHARS = 200_000
MAX_PDF_PAGES = 20


def extract_upload(filename, raw):
    """Return source text plus its actual extraction method, with bounded inputs."""
    if not isinstance(filename, str) or not filename or len(filename) > 200:
        raise ValueError('Choose a file with a filename of at most 200 characters')
    name = re.split(r'[\\/]', filename)[-1]
    if not name or any(ord(c) < 32 for c in name):
        raise ValueError('Invalid filename')
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError('Choose a nonempty document no larger than 2 MB')
    suffix = Path(name).suffix.lower()
    if suffix == '.txt':
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeError as exc:
            raise ValueError('TXT documents must use UTF-8 text') from exc
        method = 'UTF-8 text'
    elif suffix == '.pdf':
        from pypdf import PdfReader
        if not raw.startswith(b'%PDF-'):
            raise ValueError('This file is not a readable PDF')
        try:
            reader = PdfReader(io.BytesIO(raw))
            if reader.is_encrypted:
                raise ValueError('Encrypted PDFs need manual review; upload an unencrypted synthetic copy')
            if len(reader.pages) > MAX_PDF_PAGES:
                raise ValueError('PDF uploads are limited to 20 pages')
            parts = []
            for page in reader.pages:
                parts.append(page.extract_text() or '')
                if sum(map(len, parts)) > MAX_TEXT_CHARS:
                    raise ValueError('Extracted text exceeds 200,000 characters')
            text = '\n'.join(parts)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError('The PDF could not be read; use a text-based synthetic PDF or TXT') from exc
        method = 'local PDF text extraction (no OCR)'
    elif suffix == '.docx':
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                members = archive.infolist()
                if len(members) > 1000 or sum(m.file_size for m in members) > 8_000_000:
                    raise ValueError('DOCX expands beyond the allowed document size')
                xml = archive.read('word/document.xml')
                if len(xml) > 2_000_000 or b'<!DOCTYPE' in xml.upper() or b'<!ENTITY' in xml.upper():
                    raise ValueError('Unsupported DOCX structure')
                tree = ElementTree.fromstring(xml)
                ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
                text = '\n'.join(''.join(n.text or '' for n in p.iter(ns + 't'))
                                 for p in tree.iter(ns + 'p'))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError('The DOCX could not be read; use a standard synthetic DOCX or TXT') from exc
        method = 'local DOCX text extraction'
    else:
        raise ValueError('Supported uploads are TXT, text-based PDF and DOCX')
    if not text.strip():
        raise ValueError('No readable text found. Scanned/image-only documents need OCR, which is not enabled.')
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError('Extracted text exceeds 200,000 characters')
    return name, text, {'filename': name, 'format': suffix[1:], 'extractor': method,
                        'sha256': hashlib.sha256(raw).hexdigest()}


def upload_document(workflow, data):
    """Bind to an explicitly selected demo loan; return a conditional ML preview."""
    loan_id = data.get('loan_id')
    if not isinstance(loan_id, str) or not re.fullmatch(r'DEMO-\d{3}', loan_id):
        raise ValueError('Select an existing synthetic DEMO loan first')
    content = data.get('content_base64')
    if not isinstance(content, str) or len(content) > 2_666_672:
        raise ValueError('Invalid or oversized upload content')
    with workflow.db() as c:
        loan = workflow.get_loan(c, loan_id)
        if loan['status'] != 'open':
            raise ValueError('Upload documents to an open demonstration loan')
    try:
        raw = base64.b64decode(content, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('Invalid upload encoding') from exc
    name, text, metadata = extract_upload(data.get('filename'), raw)
    metadata['loan_association'] = 'Loan explicitly selected by Trevon; not inferred by AI'
    key = f"upload:{loan_id}:{metadata['sha256']}"
    added = workflow.intake_document(key, name, text, selected_loan_id=loan_id,
                                    upload_metadata=metadata)
    with workflow.db() as c:
        doc_id = c.execute('SELECT id FROM documents WHERE source_key=?', (key,)).fetchone()[0]
    result = workflow.document_prediction(doc_id)
    result['duplicate'] = not added
    return result
