"""Upload boundary and conditional prediction tests, including real HTTP requests."""
import base64
import http.cookiejar
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
from pypdf import PdfWriter
from app.engine import Workflow
from app.demo import seed
from app.server import make_server
from app.uploads import extract_upload,upload_document,MAX_UPLOAD_BYTES

def docx_bytes(lines):
    from xml.sax.saxutils import escape
    stream=io.BytesIO()
    xml='<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
    xml+=''.join('<w:p><w:r><w:t>'+escape(line)+'</w:t></w:r></w:p>' for line in lines)
    xml+='</w:body></w:document>'
    with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as archive:archive.writestr('word/document.xml',xml)
    return stream.getvalue()

def pdf_bytes(lines):
    # Minimal valid PDF text content, independent of the upload extractor.
    from pypdf.generic import DecodedStreamObject,DictionaryObject,NameObject
    w=PdfWriter();p=w.add_blank_page(width=612,height=792)
    font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
    p[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):w._add_object(font)})})
    cmds=['BT /F1 12 Tf 50 740 Td 16 TL']
    for line in lines:
        line=line.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')
        cmds.append('('+line+') Tj T*')
    cmds.append('ET');content=DecodedStreamObject();content.set_data('\n'.join(cmds).encode())
    p[NameObject('/Contents')]=w._add_object(content)
    stream=io.BytesIO();w.write(stream);return stream.getvalue()

class UploadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.model import PriorityModel
        cls.model=PriorityModel()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);self.feeds=root/'feeds'
        self.now=datetime(2026,12,5,18,tzinfo=timezone.utc)
        self.w=Workflow(root/'test.sqlite3',lambda:self.now);self.w._model=self.model;seed(self.w,self.feeds)
    def text(self,age=2,loan='DEMO-001',include_id=True):
        end=self.now.date()-timedelta(days=age);start=end-timedelta(days=29)
        return ('Loan-ID: '+loan+'\n' if include_id else '')+f'Document-Type: pay_stub\nPeriod-Start: {start}\nPeriod-End: {end}\nSynthetic: true\n'
    def upload(self,text=None,loan='DEMO-001',filename='upload.txt',raw=None):
        return upload_document(self.w,{'loan_id':loan,'filename':filename,
            'content_base64':base64.b64encode(raw if raw is not None else (text or self.text()).encode()).decode()})
    def test_valid_upload_returns_conditional_score_without_changing_confirmed_data(self):
        r=self.upload()
        self.assertEqual(r['document']['state'],'pending')
        self.assertEqual(r['confirmed_features']['missing_doc_count'],2)
        self.assertEqual(r['provisional_features']['missing_doc_count'],1)
        self.assertLess(r['provisional_score'],r['confirmed_score'])
        self.assertEqual(next(l for l in self.w.snapshot()['loans'] if l['id']=='DEMO-001')['features']['missing_doc_count'],2)
    def test_verification_updates_the_real_pipeline_score(self):
        r=self.upload();self.w.review_document(r['document']['id'],'verified')
        new=self.w.document_prediction(r['document']['id'])
        self.assertEqual(new['confirmed_score'],r['provisional_score'])
        self.assertEqual(new['confirmed_features']['missing_doc_count'],1)
    def test_old_document_does_not_reduce_priority(self):
        r=self.upload(self.text(age=190))
        self.assertTrue(r['document']['result']['findings'])
        self.assertEqual(r['confirmed_score'],r['provisional_score'])
    def test_upload_cannot_replace_existing_document_evidence(self):
        first=self.upload();self.w.review_document(first['document']['id'],'verified')
        r=self.upload(self.text(age=3))
        self.assertEqual(r['confirmed_features']['missing_doc_count'],1)
        self.assertEqual(r['confirmed_score'],r['provisional_score'])
    def test_rejected_finding_has_no_conditional_effect(self):
        r=self.upload();self.w.review_document(r['document']['id'],'rejected')
        new=self.w.document_prediction(r['document']['id'])
        self.assertEqual(new['confirmed_score'],new['provisional_score'])
    def test_duplicate_upload_has_no_second_document_or_audit_entry(self):
        a=self.upload();before=len(self.w.snapshot()['audit']);b=self.upload()
        self.assertTrue(b['duplicate']);self.assertEqual(a['document']['id'],b['document']['id'])
        self.assertEqual(len(self.w.snapshot()['audit']),before)
    def test_selected_loan_can_bind_a_document_without_an_embedded_id(self):
        r=self.upload(self.text(include_id=False))
        self.assertEqual(r['loan_id'],'DEMO-001')
        self.assertNotIn('Loan-ID:',r['document']['content'])
        self.assertIn('selected',r['document']['result']['upload']['loan_association'])
    def test_mismatched_loan_id_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'conflicts'):self.upload(self.text(loan='DEMO-002'))
    def test_multiple_or_invalid_embedded_ids_are_rejected(self):
        for text in (self.text()+'Loan-ID: DEMO-001\n',self.text().replace('DEMO-001','REAL-123')):
            with self.assertRaises(ValueError):self.upload(text)
    def test_closed_loan_cannot_receive_upload(self):
        with self.assertRaisesRegex(ValueError,'open demonstration'):self.upload(self.text(loan='DEMO-101'),loan='DEMO-101')
    def test_unknown_selected_loan_rejected(self):
        with self.assertRaisesRegex(ValueError,'Unknown'):self.upload(loan='DEMO-999')
    def test_pdf_text_extraction_and_prediction(self):
        raw=pdf_bytes(self.text().splitlines());r=self.upload(filename='pay.pdf',raw=raw)
        self.assertEqual(r['document']['result']['document_type'],'pay_stub')
        self.assertEqual(r['document']['result']['findings'],[])
        self.assertIn('PDF',r['document']['result']['upload']['extractor'])
    def test_docx_text_extraction_and_prediction(self):
        r=self.upload(filename='pay.docx',raw=docx_bytes(self.text().splitlines()))
        self.assertEqual(r['document']['result']['findings'],[])
        self.assertLess(r['provisional_score'],r['confirmed_score'])
    def test_image_only_pdf_does_not_claim_analysis(self):
        w=PdfWriter();w.add_blank_page(width=612,height=792);f=io.BytesIO();w.write(f)
        with self.assertRaisesRegex(ValueError,'OCR'):self.upload(filename='scan.pdf',raw=f.getvalue())
    def test_encrypted_and_long_pdfs_rejected(self):
        w=PdfWriter();w.add_blank_page(width=612,height=792);w.encrypt('secret');f=io.BytesIO();w.write(f)
        with self.assertRaisesRegex(ValueError,'Encrypted'):self.upload(filename='secret.pdf',raw=f.getvalue())
        w=PdfWriter()
        for _ in range(21):w.add_blank_page(width=612,height=792)
        f=io.BytesIO();w.write(f)
        with self.assertRaisesRegex(ValueError,'20 pages'):self.upload(filename='long.pdf',raw=f.getvalue())
    def test_size_encoding_and_extension_limits(self):
        with self.assertRaises(ValueError):extract_upload('big.txt',b'x'*(MAX_UPLOAD_BYTES+1))
        with self.assertRaises(ValueError):self.upload(filename='pay.exe')
        with self.assertRaisesRegex(ValueError,'encoding'):upload_document(self.w,{'loan_id':'DEMO-001','filename':'pay.txt','content_base64':'not base64!'})
    def test_unsupported_structure_stays_manual(self):
        r=self.upload('This is an unlabeled synthetic pay-stub example.\n')
        self.assertEqual(r['document']['result']['document_type'],'unknown')
        self.assertEqual(r['confirmed_score'],r['provisional_score'])
    def test_filename_is_metadata_never_a_filesystem_destination(self):
        r=self.upload(filename='../../example.txt')
        self.assertEqual(r['document']['filename'],'example.txt')
    def test_upload_route_and_prediction_route_require_session_and_csrf(self):
        server=make_server(self.w,self.feeds,0,'UploadPassword!')
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base=f'http://127.0.0.1:{server.server_port}'
        client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),urllib.request.ProxyHandler({}))
        body={'loan_id':'DEMO-001','filename':'from-browser.txt','content_base64':base64.b64encode(self.text().encode()).decode()}
        def post(path,body,csrf=None):
            headers={'Content-Type':'application/json'}
            if csrf:headers['X-CSRF-Token']=csrf
            return client.open(urllib.request.Request(base+path,data=json.dumps(body).encode(),headers=headers))
        with self.assertRaises(urllib.error.HTTPError) as e:post('/api/document/upload',body)
        self.assertEqual(e.exception.code,401)
        with post('/api/login',{'password':'UploadPassword!'}) as response:token=json.load(response)['csrf']
        with self.assertRaises(urllib.error.HTTPError) as e:post('/api/document/upload',body)
        self.assertEqual(e.exception.code,403)
        with post('/api/document/upload',body,token) as response:r=json.load(response)['result']
        with client.open(base+'/api/document/prediction?id='+str(r['document']['id'])) as response:self.assertEqual(json.load(response)['provisional_score'],r['provisional_score'])
        with client.open(base+'/static/uploads.js') as response:self.assertEqual(response.status,200)

if __name__=='__main__':unittest.main(verbosity=2)
