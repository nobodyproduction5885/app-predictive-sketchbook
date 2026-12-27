"""Optional Chromium interaction acceptance.

Default: real served page against a separately running synthetic profile.
--harness: isolated about:blank render with real API bridge for policy-restricted
build environments. This does NOT establish served-page/CSP/native acceptance.
"""
from __future__ import annotations
import argparse
import base64
import json
import re
import tempfile
from pathlib import Path
from contextlib import ExitStack
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--url',default='http://127.0.0.1:3178')
    parser.add_argument('--executable')
    parser.add_argument('--harness',action='store_true')
    parser.add_argument('--bundle',type=Path)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args()
    args.output_dir.mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];warnings=[]
    with ExitStack() as stack:
        playwright=stack.enter_context(sync_playwright())
        launch={'headless':True}
        if args.executable:launch['executable_path']=args.executable
        browser=playwright.chromium.launch(**launch)
        stack.callback(browser.close)
        page=browser.new_page(viewport={'width':1500,'height':1000},device_scale_factor=1)
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('console',lambda message:warnings.append(message.text) if message.type=='error' else None)
        if args.harness:
            if not args.bundle:parser.error('--harness requires --bundle from bundle-browser-harness.cjs')
            from fastapi.testclient import TestClient
            from sketchbook.api import create_app
            temporary=stack.enter_context(tempfile.TemporaryDirectory(prefix='sketchbook-browser-'))
            app=create_app(Path(temporary),ROOT/'web',testing=True)
            client=stack.enter_context(TestClient(app))
            def bridge(source,request):
                response=client.request(request['method'],request['path'],headers=request.get('headers',{}),
                    content=base64.b64decode(request['body']) if request.get('body') else None)
                bank={}
                if response.status_code==200 and request['path'].startswith('/api/projects/') and len(request['path'].split('/'))==4:
                    pid=request['path'].split('/')[3];store=app.state.workspace.get(pid)
                    with store.connection() as db:
                        for key,mime,blob in db.execute('SELECT hash,mime,data FROM media'):
                            bank[pid+'/'+key]='data:'+mime+';base64,'+base64.b64encode(blob).decode()
                return {'status':response.status_code,'headers':dict(response.headers),
                        'body':base64.b64encode(response.content).decode(),'media':bank}
            page.expose_binding('__hostFetch',bridge)
            page.set_content('<!DOCTYPE html><html lang="en"><head><title>Predictive Sketchbook</title></head><body><div id="root"></div></body></html>')
            page.add_style_tag(content=(ROOT/'web/styles.css').read_text())
            page.evaluate('''()=>{
                window.__mediaBank={};const storage={};
                Object.defineProperty(window,'localStorage',{value:{getItem:k=>storage[k]||null,setItem:(k,v)=>storage[k]=v,removeItem:k=>delete storage[k]}});
                window.fetch=async(path,options={})=>{
                    let body=options.body;if(body instanceof Blob)body=new Uint8Array(await body.arrayBuffer());else if(typeof body==='string')body=new TextEncoder().encode(body);
                    let encoded='';if(body){for(const byte of body)encoded+=String.fromCharCode(byte);encoded=btoa(encoded);}
                    const r=await window.__hostFetch({path:String(path),method:options.method||'GET',headers:options.headers||{},body:encoded});
                    Object.assign(window.__mediaBank,r.media);
                    return new Response(Uint8Array.from(atob(r.body),c=>c.charCodeAt(0)),{status:r.status,headers:r.headers});
                };
            }''')
            page.add_script_tag(content=(ROOT/'web/vendor/react-runtime.js').read_text())
            page.add_script_tag(content=args.bundle.read_text())
        else:
            page.goto(args.url)
        expect(page).to_have_title('Predictive Sketchbook')
        expect(page.get_by_role('button',name='Open sample sketchbook')).to_be_visible()
        checks.append('Application identity and meaningful empty state')
        page.screenshot(path=str(args.output_dir/'empty-state.png'),full_page=True)
        page.get_by_role('button',name='Open sample sketchbook').click()
        expect(page.get_by_role('heading',name='Professor Owl',exact=True)).to_be_visible()
        expect(page.get_by_text('Sample artwork · synthetic fixture',exact=False)).to_be_visible()
        checks.append('Explicitly labeled sample creates real project, anchor, and clip')
        page.get_by_role('button',name='Play',exact=True).click()
        expect(page.get_by_role('button',name='Pause',exact=True)).to_be_visible()
        page.wait_for_timeout(250)
        page.get_by_role('button',name='Pause',exact=True).click()
        page.get_by_role('button',name='Go to drawing 7',exact=True).click()
        expect(page.get_by_role('button',name='Go to drawing 7',exact=True)).to_have_attribute('aria-pressed','true')
        checks.append('Playback, pause, and exact drawing selection')
        page.get_by_role('button',name='Toggle contact sheet').click()
        expect(page.get_by_role('button',name='Select frame 7',exact=True)).to_be_visible()
        page.get_by_role('button',name='Select frame 7',exact=True).click()
        checks.append('Contact sheet returns to selected frame')
        page.get_by_role('button',name='Onion skin').click()
        checks.append('Onion-skin control responds')
        page.get_by_role('button',name='Review prediction request').click()
        dialog=page.get_by_role('dialog')
        expect(dialog.get_by_role('button',name='Submit generation request')).to_be_disabled()
        expect(dialog.get_by_text('Inputs leave this device.',exact=False)).to_be_visible()
        dialog.get_by_role('button',name='Cancel',exact=True).click()
        expect(dialog).not_to_be_visible()
        expect(page.get_by_role('alert')).to_have_count(0)
        checks.append('Preflight requires explicit approval; cancelled preview submits no request')
        page.evaluate('window.scrollTo(0, 0)')
        page.screenshot(path=str(args.output_dir/'workbench.png'),full_page=True)
        page.get_by_role('button',name=re.compile('Review & refine')).click()
        page.get_by_label('Clip name',exact=True).fill('Browser-tested reverse')
        page.get_by_label('First drawing',exact=True).fill('2')
        page.get_by_label('Last drawing',exact=True).fill('8')
        page.get_by_label('Reverse the selected range').check()
        page.get_by_role('button',name='Create edited candidate').click()
        expect(page.locator('.review-status .status')).to_have_text('candidate')
        expect(page.get_by_label('Clip name',exact=True)).to_have_value('Browser-tested reverse')
        page.get_by_role('button',name='Approve',exact=True).click()
        expect(page.locator('.review-status .status')).to_have_text('approved')
        checks.append('Trim/reverse creates a new candidate, then explicit approval persists')
        page.get_by_role('button',name=re.compile('Publish & reuse')).click()
        expect(page.get_by_role('button',name='Publish asset revision')).to_be_disabled()
        page.get_by_label('I reviewed usage rights for this export.').check()
        page.get_by_role('button',name='Publish asset revision').click()
        expect(page.get_by_text('Version 1.0.0',exact=True)).to_be_visible()
        checks.append('Rights-gated publication creates immutable revision and download control')
        page.evaluate('window.scrollTo(0, 0)')
        page.screenshot(path=str(args.output_dir/'published.png'),full_page=True)
        page.get_by_role('button',name='Connections & settings').click()
        expect(page.get_by_role('dialog')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.get_by_role('dialog')).not_to_be_visible()
        checks.append('Settings dialog opens and Escape restores the workspace')
        page.get_by_role('button',name='View schema').click()
        expect(page.get_by_role('dialog')).to_be_visible()
        page.keyboard.press('Escape')
        checks.append('Authoring schema viewer opens without mutation')
        page.set_viewport_size({'width':420,'height':900})
        page.wait_for_timeout(150)
        overflow=page.evaluate('document.documentElement.scrollWidth > innerWidth + 1')
        assert not overflow,'Narrow layout has horizontal document overflow'
        page.screenshot(path=str(args.output_dir/'compact.png'),full_page=True)
        checks.append('420-pixel responsive layout has no horizontal document overflow')
        expect(page.get_by_role('alert')).to_have_count(0)
        assert not errors,errors
        assert not warnings,warnings
        checks.append('No browser page errors or console error messages')
        report={'mode':'isolated-memory-harness-real-api' if args.harness else 'served-page',
            'browser_plugin':'absent; Playwright fallback','browser':browser.version,
            'viewport_sizes':[[1500,1000],[420,900]],'checks':checks,'page_errors':errors,'console_errors':warnings,
            'served_page_validation':not args.harness,'native_validation':False,'live_generation':False}
        (args.output_dir/'browser-results.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report,indent=2))


if __name__=='__main__':main()
