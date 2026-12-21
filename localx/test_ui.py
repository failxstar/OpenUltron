"""Real Chromium smoke test, isolated from the user's data and browser profile."""
import asyncio
import contextlib
import io
from pathlib import Path
import socket
import sys
import tempfile
import threading
from playwright.sync_api import sync_playwright, expect
import uvicorn

sys.path.insert(0,str(Path(__file__).resolve().parent))
import app


@contextlib.contextmanager
def isolated():
    with tempfile.TemporaryDirectory(dir=app.ROOT/'.cache') as tmp, socket.socket() as sock:
        app.DATA=Path(tmp)
        app.speech.voice_id.DIR=app.DATA/'voiceid'
        app.speech.voice_id.PRINT=app.speech.voice_id.DIR/'owner.npy'
        import numpy as np
        import soundfile
        from scipy.signal import resample_poly
        wave,sr=soundfile.read(io.BytesIO(asyncio.run(app.speech.speak('What time is it?',False))))
        soundfile.write(app.DATA/'synthetic.wav',np.pad(resample_poly(wave,48000,sr),(48000,90000)),48000,subtype='PCM_16')
        app.init()
        sock.bind((app.HOST,0))
        app.PORT=sock.getsockname()[1]
        sock.listen(16)
        config=uvicorn.Config(app.app,access_log=False,log_level='error',proxy_headers=False)
        server=uvicorn.Server(config)
        thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{app.PORT}'
        finally:
            server.should_exit=True
            thread.join(timeout=6)


def check():
    output=app.ROOT/'localx/test-output'
    output.mkdir(exist_ok=True)
    with isolated() as base,sync_playwright() as pw:
        fixture=app.DATA/'synthetic.wav'
        browser=pw.chromium.launch(channel='chrome',headless=True,args=['--disable-background-networking',
            '--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream',
            f'--use-file-for-fake-audio-capture={fixture}'])
        ctx=browser.new_context(viewport={'width':1366,'height':830},reduced_motion='reduce')
        ctx.route('**/*',lambda r:r.continue_() if r.request.url.startswith(base+'/') else r.abort())
        page=ctx.new_page()
        errors=[]
        page.on('pageerror',lambda error:errors.append(str(error).splitlines()[0][:180]))
        page.on('response',lambda r:errors.append((r.status,r.url.split('#')[0])) if r.status>=400 else None)
        page.set_default_timeout(15000)
        def button(name):
            return page.get_by_role('button',name=name,exact=True)
        def nav(name):
            page.locator('nav').get_by_text(name,exact=True).click()
        def ask(text):
            page.get_by_label('Message',exact=True).fill(text)
            button('Send').click()
        try:
            page.goto(base+'/#'+app.TOKEN)
            expect(page.locator('.connection')).to_have_text('Ollama online',timeout=30000)
            for width,height in [(1366,830),(768,1024),(360,740)]:
                page.set_viewport_size({'width':width,'height':height})
                expect(page.locator('canvas')).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.screenshot(path=output/f'home-{width}.png')
            button('Menu').click();nav('Memory')
            page.get_by_placeholder('Note title').fill('Launch day')
            page.get_by_placeholder('Write a note…').fill('The pavilion opens on Tuesday.')
            button('Save note').click()
            page.get_by_placeholder('Search notes and files').fill('pavilion')
            button('Read').click()
            expect(page.locator('dialog')).to_contain_text('Tuesday')
            page.keyboard.press('Escape')
            page.set_viewport_size({'width':1366,'height':830})
            nav('Assistant');button('Daily briefing').click()
            expect(page.locator('article.assistant').last).to_contain_text('GB free')
            ask('Open Calculator')
            expect(button('Manage access')).to_be_visible()
            button('Cancel').click()
            nav('Routines');page.get_by_placeholder('Routine or reminder name').fill('My morning')
            button('Time').click();button('System report').click();button('Save routine').click()
            button('Review').click();button('Approve Time').click();button('Approve System report').click()
            expect(page.locator('article.assistant').last).to_contain_text('CPU')
            button('New chat').click()
            button('Memory off').click()
            ask('When does the pavilion open? Answer in one sentence.')
            expect(page.locator('article.assistant')).to_contain_text('Launch day',timeout=90000)
            expect(page.locator('.greeting h1')).to_have_text('Ready',timeout=90000)
            page.screenshot(path=output/'chat.png')
            nav('Studio')
            expect(page.locator('.editor')).to_contain_text('143')
            expect(page.locator('.model canvas')).to_be_visible()
            page.locator('.model').scroll_into_view_if_needed()
            page.screenshot(path=output/'studio.png')
            with page.expect_download() as download:
                button('Export GLB').click()
            assert download.value.path().read_bytes()[:4]==b'glTF'
            nav('Privacy')
            expect(page.get_by_text('Voice filter',exact=True)).to_be_visible()
            page.get_by_label('Sentinel avatar').check()
            nav('Assistant')
            button('New chat').click()
            page.wait_for_function("document.querySelector('.avatar canvas')?.width===560",timeout=30000)
            page.screenshot(path=output/'sentinel.png')
            nav('Privacy');page.get_by_label('Sentinel avatar').uncheck();nav('Assistant')
            with page.expect_response('**/api/audio*',timeout=45000) as captured:
                button('Microphone').click()
            response=captured.value
            if not response.ok:
                raise AssertionError((response.status,response.text(),response.request.headers.get('content-length')))
            expect(page.locator('article.user')).to_contain_text('time',timeout=10000)
            expect(page.locator('article.assistant')).to_be_visible(timeout=45000)
            assert not errors,errors
            print('PASS: 3 viewports, memory, streaming, approval/cancel, routines, privacy, GLB, Sentinel, synthetic microphone.')
        except Exception:
            print('Browser errors:',errors)
            page.screenshot(path=output/'failure.png')
            raise
        finally:
            browser.close()


if __name__=='__main__':
    check()
