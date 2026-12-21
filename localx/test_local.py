"""Run with .venv\\Scripts\\python.exe -I -B localx\\test_local.py."""
import asyncio
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parent))
import app


class Local(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory(dir=app.ROOT/'.cache')
        self.addCleanup(tmp.cleanup)
        old=app.DATA
        self.addCleanup(setattr,app,'DATA',old)
        app.DATA=Path(tmp.name)
        app.init()
        app.pending.clear()
        app.permitted.clear()
        self.c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='http://127.0.0.1:8765',
            headers={'Authorization':'Bearer '+app.TOKEN})
        self.addAsyncCleanup(self.c.aclose)

    async def test_isolation(self):
        for extra,code in [({'Authorization':'wrong'},401),({'Origin':'https://untrusted.example'},403),({'Host':'localhost'},403)]:
            self.assertEqual((await self.c.get('/api/library',headers=extra)).status_code,code)
        self.assertEqual((await self.c.get('/localx/private/assistant.db')).status_code,404)
        self.assertEqual((await self.c.post('/api/chat',json={'model':'unknown','text':'test'})).status_code,503)

    async def test_steps(self):
        for bad in ['shell','PowerShell','OpenCode --auto','https://example.org']:
            self.assertEqual((await self.c.post('/api/preview',json={'steps':[bad]})).status_code,400)
        p=(await self.c.post('/api/preview',json={'steps':['Time','Daily briefing']})).json()
        ticket={'ticket':p['ticket']}
        first=(await self.c.post('/api/confirm',json=ticket)).json()
        self.assertTrue(first['ticket'])
        self.assertEqual((await self.c.post('/api/confirm',json=ticket)).status_code,409)
        await self.c.post('/api/stop',json={})
        self.assertEqual((await self.c.post('/api/confirm',json={'ticket':first['ticket']})).status_code,409)

    async def test_application_gate(self):
        with patch.object(app.subprocess,'Popen') as launch:
            async def request():
                p=(await self.c.post('/api/preview',json={'steps':['Notepad']})).json()
                return await self.c.post('/api/confirm',json={'ticket':p['ticket'],'allow':['Notepad']})
            self.assertEqual((await request()).status_code,403)
            launch.assert_not_called()
            await self.c.post('/api/permissions',json=['Notepad'])
            self.assertEqual((await request()).status_code,200)
            self.assertEqual(launch.call_args.args[0],[str(app.SYSTEM/'notepad.exe')])
            self.assertFalse(launch.call_args.kwargs['shell'])

    async def test_memory(self):
        content='Aster project: aperture limit = 36. ' + 'z'*1600+' example-target'
        k=(await self.c.post('/api/item',json=dict(kind='document',title='lab.md',body=content))).json()['id']
        self.assertEqual(app.search('aperture')[0]['title'],'lab.md')
        self.assertGreater(app.search('example-target')[0]['offset'],0)
        self.assertEqual((await self.c.delete(f'/api/item/{k}')).status_code,200)
        self.assertEqual(app.search('aperture'),[])

    async def test_reminders(self):
        r=await self.c.post('/api/item',json={'title':'Stretch','kind':'routine','due':100})
        key=r.json()['id']
        self.assertIn('Stretch',app.perform('Daily briefing'))
        await self.c.post(f'/api/dismiss/{key}',json={})
        self.assertNotIn('Stretch',app.perform('Daily briefing'))

    async def test_daily(self):
        r=await self.c.post('/api/item',json={'title':'Daily','kind':'routine','due':100,'daily':True})
        await self.c.post(f"/api/dismiss/{r.json()['id']}",json={})
        when=app.library()['items'][0]['due']
        self.assertGreater(when,app.time.time())
        self.assertLessEqual(when,app.time.time()+90000)

    async def test_silence(self):
        self.assertEqual((await self.c.post('/api/audio',content=bytes(32000))).status_code,400)

    async def test_audio(self):
        import soundfile
        from scipy.signal import resample_poly
        for text in ['Open calculator and tell me the time.', 'வணக்கம் நண்பரே']:
            r=await self.c.post('/api/say',json={'text':text,'metallic':False})
            data,sr=soundfile.read(io.BytesIO(r.content))
            self.assertGreater(np.abs(data).max(),.01)
            if text.isascii():
                pcm=(resample_poly(data,16000,sr).clip(-1,1)*32767).astype('<i2')
                with patch.object(app.speech.voice_id,'PRINT',app.DATA/'owner.npy'):
                    result=await self.c.post('/api/audio?language=English',content=pcm.tobytes())
                    self.assertIn('calculator',result.json()['text'].lower())

    async def test_ocr(self):
        from PIL import Image, ImageDraw, ImageFont
        img=Image.new('RGB',(450,120),'white')
        ImageDraw.Draw(img).text((18,14),'LOCAL SCREEN',font=ImageFont.truetype('arial.ttf',32),fill='black')
        f=io.BytesIO();img.save(f,format='PNG')
        self.assertIn('LOCAL SCREEN',(await self.c.post('/api/ocr',content=f.getvalue())).json()['text'])

    async def test_ollama(self):
        r=await self.c.post('/api/chat',json={'text':'Reply with exactly READY','model':'qwen2.5:3b'})
        frames=[json.loads(line) for line in r.text.splitlines()]
        self.assertTrue(frames[-1].get('done'))
        self.assertTrue(''.join(i.get('token','') for i in frames).strip())


if __name__=='__main__':
    unittest.main(verbosity=2)
