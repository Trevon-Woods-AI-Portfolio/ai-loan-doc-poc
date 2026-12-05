"""Optional browser acceptance checks against a running synthetic server."""
import asyncio
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright

async def main():
    root=Path(__file__).resolve().parents[1];checks=[];errors=[]
    async with async_playwright() as p:
        options={'headless':True}
        if os.getenv('CHROMIUM_PATH'):options['executable_path']=os.environ['CHROMIUM_PATH']
        browser=await p.chromium.launch(**options)
        page=await browser.new_page(viewport={'width':1440,'height':1000},device_scale_factor=1)
        page.on('pageerror',lambda e:errors.append(str(e)))
        await page.goto('http://127.0.0.1:8765');await page.locator('#password').fill(os.getenv('MORTGAGE_PASSWORD','TrevonDemo!2026'))
        await page.get_by_role('button',name='Open dashboard',exact=True).click()
        await page.locator('#workspace').wait_for(state='visible')
        await page.locator('table tbody tr').first.wait_for()
        checks.append('Login and pipeline load')
        await page.screenshot(path=str(root/'assets/dashboard.png'),full_page=True)
        await page.get_by_role('button',name='Upload document',exact=True).click()
        await page.locator('#upload-loan').select_option('DEMO-001')
        await page.locator('#upload-file').set_input_files(str(root/'samples/uploads/DEMO-001_current_pay_stub.txt'))
        await page.get_by_role('button',name='Analyze document',exact=True).click()
        await page.locator('#upload-prediction').wait_for(state='visible')
        checks.append('Document upload shows programmed findings and a provisional ML score')
        await page.screenshot(path=str(root/'assets/review-queue.png'),full_page=True)
        old=page.locator('article.item').filter(has=page.get_by_role('heading',name='old-pay-stub.txt',exact=True))
        await old.get_by_role('button',name='Verify findings',exact=True).click()
        await old.wait_for(state='detached');checks.append('Human verification removes document from pending queue')
        await page.get_by_role('button',name='Prepare draft',exact=True).first.click()
        await page.get_by_role('heading',name='Review before using a response',exact=True).wait_for()
        checks.append('Evidence-based draft opens pending review')
        page.once('dialog',lambda dialog:dialog.accept('Checked confirmed sources and message wording'))
        await page.get_by_role('button',name='Approve for manual use',exact=True).first.click()
        await page.get_by_text('approved',exact=True).first.wait_for()
        checks.append('Approve for manual use records reviewer decision')
        await page.screenshot(path=str(root/'assets/approved-draft.png'),full_page=True)
        await page.get_by_role('button',name='Audit and evidence',exact=True).click()
        await page.get_by_role('heading',name='Audit trail',exact=True).wait_for()
        checks.append('Audit and evidence page loads')
        await page.set_viewport_size({'width':390,'height':844})
        await page.screenshot(path=str(root/'assets/mobile-audit.png'),full_page=True)
        width=await page.evaluate('({scroll:document.documentElement.scrollWidth,client:document.documentElement.clientWidth})')
        assert width['scroll']<=width['client']+2,width
        checks.append('390-pixel mobile page has no body overflow')
        await page.get_by_role('button',name='Sign out',exact=True).click()
        await page.locator('#login').wait_for(state='visible');checks.append('Logout returns to login screen')
        await browser.close()
    result={'checks_passed':len(checks),'checks':checks,'browser_errors':errors,'scope':'Automated acceptance checks, not Trevon user acceptance testing'}
    (root/'artifacts/ui_results.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
    if errors:raise SystemExit(1)

if __name__=='__main__':asyncio.run(main())
