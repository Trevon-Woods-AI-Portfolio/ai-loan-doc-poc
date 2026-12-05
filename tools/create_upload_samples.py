"""Create current and stale synthetic upload examples. No real borrower data."""
import argparse
from datetime import datetime,timedelta,timezone
from pathlib import Path

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--all-formats',action='store_true')
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]/'samples'/'uploads';root.mkdir(parents=True,exist_ok=True)
    today=datetime.now(timezone.utc).date()
    for kind,age in [('current',2),('outdated',190)]:
        end=today-timedelta(days=age);start=end-timedelta(days=29)
        lines=['Loan-ID: DEMO-001','Document-Type: pay_stub',f'Period-Start: {start}',
               f'Period-End: {end}','Synthetic: true']
        stem='DEMO-001_'+kind+'_pay_stub'
        (root/(stem+'.txt')).write_text('\n'.join(lines)+'\n')
        if args.all_formats:
            from docx import Document
            from docx.shared import Pt
            from reportlab.pdfgen import canvas
            from reportlab.lib.pagesizes import letter
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.ttfonts import TTFont
            import reportlab
            fonts=Path(reportlab.__file__).parent/'fonts'
            pdfmetrics.registerFont(TTFont('SampleVera',str(fonts/'Vera.ttf')))
            pdfmetrics.registerFont(TTFont('SampleVeraBold',str(fonts/'VeraBd.ttf')))
            d=Document();d.styles['Normal'].font.name='Times New Roman';d.styles['Normal'].font.size=Pt(12)
            title=d.add_paragraph();run=title.add_run('Synthetic upload example');run.bold=True;run.font.size=Pt(16)
            d.add_paragraph('Classroom fixture only. No borrower or company information.')
            for line in lines:d.add_paragraph(line)
            d.add_paragraph('Use DEMO-001 in the upload form. Document checks remain pending until human review.')
            d.save(root/(stem+'.docx'))
            c=canvas.Canvas(str(root/(stem+'.pdf')),pagesize=letter)
            c.setTitle('Synthetic '+kind+' pay-stub upload example')
            c.setFont('SampleVeraBold',18);c.drawString(60,730,'Synthetic upload example')
            c.setFont('SampleVera',11);c.drawString(60,700,'Classroom fixture only. No borrower or company information.')
            t=c.beginText(60,650);t.setFont('SampleVera',12);t.setLeading(23)
            for line in lines:t.textLine(line)
            c.drawText(t);c.setFont('SampleVera',10)
            c.drawString(60,455,'Use DEMO-001. Findings require human review before they affect confirmed data.')
            c.save()
    print('Created examples in',root)

if __name__=='__main__':main()
