"""Exercise the Windows host with synthetic input only."""
import asyncio
import io
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import numpy as np
import soundfile
import sounddevice
from scipy.signal import resample_poly
sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop import C, W, G, Host, app, wake, HERE


def sample(text):
    wav = asyncio.run(app.speech.speak(text,False))
    data, sr = soundfile.read(io.BytesIO(wav))
    return np.pad(resample_poly(data,16000,sr).astype('float32'), (6400,16000))


class Input:
    def __init__(self, **kwargs):
        self.blocks = iter(np.array_split(audio[:len(audio)//800*800],len(audio)//800))
    def __enter__(self):
        return self
    def __exit__(self,*args):
        pass
    def read(self,n):
        return next(self.blocks).reshape(-1,1),False


if __name__ == '__main__':
    audio = sample('Open Ultron.')
    assert not wake.triggered(sample('Open the window.'))
    qt = W.QApplication(['ultron-desktop-test'])
    qt.setQuitOnLastWindowClosed(False)
    qt.setWindowIcon(G.QIcon(str(HERE/'ultron.ico')))
    with tempfile.TemporaryDirectory(dir=app.ROOT/'.cache') as tmp, patch.object(sounddevice,'InputStream',Input):
        app.DATA = Path(tmp)
        app.init()
        host = Host()
        qt.aboutToQuit.connect(host.shutdown)
        passed = []
        def result(text):
            if 'How can I help?' in text and 'Ollama online' in text:
                image = host.grab().toImage()
                if len({image.pixel(x,y) for x in range(0,image.width(),15)
                        for y in range(0,image.height(),15)}) < 80:
                    return
                image.scaledToWidth(790).save(str(HERE/'test-output/desktop.png'))
                host.mic.setChecked(False)
                host.close()
                assert host.orb.isVisible() and host.cancel is None
                host.open()
                assert host.isVisible() and not host.orb.isVisible()
                passed.append(True)
                C.QTimer.singleShot(100,host.quit_desktop)
        def check():
            if host.view:
                host.view.page().toPlainText(result)
            if not passed:
                C.QTimer.singleShot(500,check)
        host.background()
        assert host.orb.isVisible() and host.orb.anim.isValid()
        C.QTimer.singleShot(500,check)
        C.QTimer.singleShot(40000,host.quit_desktop)
        qt.exec()
        assert passed,host.orb.badge.text()
        print('PASS: synthetic wake, rejection, animated widget, native dashboard, tray hide, pause, restore.')
