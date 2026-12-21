"""Offline audio and OCR. Input audio is raw signed 16-bit, 16 kHz mono."""
import asyncio
import ctypes as ct
from functools import lru_cache
import hashlib
import io
from pathlib import Path
import re
import threading
import time

import numpy as np
from fastapi import HTTPException
from ultron import voice_id, ultron_voice

HERE = Path(__file__).resolve().parent
MODELS = HERE.parent/'models'
voice_id.DIR = HERE/'private'/'voiceid'
voice_id.PRINT = voice_id.DIR/'owner.npy'
voice_id.MODEL = MODELS/'voice-id/voxceleb_resnet34_LM.onnx'
clips = []
deadline = 0
guard = threading.Lock()


@lru_cache
def check_weights(path, expected):
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest() != expected:
            raise HTTPException(503,'Local speech model integrity check failed.')


@lru_cache
def recognizer():
    from faster_whisper import WhisperModel
    directory = MODELS/'whisper-base'
    check_weights(directory/'model.bin','d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9')
    return WhisperModel(str(directory),device='cpu',compute_type='int8',cpu_threads=4,local_files_only=True)


def enrolled():
    return voice_id.PRINT.is_file()


def forget():
    with guard:
        clips.clear()
        voice_id.forget()


def expire_samples():
    with guard:
        if time.monotonic()>=deadline:
            clips.clear()


def process(raw,language,mode):
    global deadline
    if len(raw)%2 or not 10000<=len(raw)<=32*32000:
        raise HTTPException(400,'Record between 0.4 and 30 seconds.')
    data=np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768
    if np.abs(data).max()<0.006:
        raise HTTPException(400,'No speech detected. Check your microphone.')
    with guard:
        if mode=='enroll' or enrolled():
            check_weights(voice_id.MODEL,voice_id.SHA256)
        if mode=='enroll':
            if enrolled():
                raise HTTPException(409,'Remove the current voiceprint before enrolling again.')
            if voice_id._speech_seconds(data)<1.1:
                raise HTTPException(400,'Speak a complete sentence for this sample.')
            if time.monotonic()>deadline:
                clips.clear()
            deadline=time.monotonic()+90
            clips.append(data)
            expiry=threading.Timer(91,expire_samples)
            expiry.daemon=True
            expiry.start()
            n=len(clips)
            if n==3:
                try:
                    voice_id.enroll(clips)
                finally:
                    clips.clear()
            return {'samples':n}
        if enrolled():
            score=voice_id.score(data)
            if score is None or not score>=voice_id.THRESHOLD:
                raise HTTPException(403,'Voice not verified. Speak a longer phrase or use text.')
        lang={'English':'en','Tamil':'ta'}.get(language)
        segments, _=recognizer().transcribe(data,language=lang,beam_size=3,vad_filter=True,
            condition_on_previous_text=False,hotwords='Ultron')
        text=' '.join(s.text.strip() for s in segments).strip()
        if not text:
            raise HTTPException(400,'No speech detected.')
        return {'text':text}


class TamilSynth:
    """Synchronous eSpeak NG retrieval; never opens a sound device."""
    def __init__(self):
        import espeakng_loader
        self.lib=ct.CDLL(espeakng_loader.get_library_path())
        self.rate=self.lib.espeak_Initialize(2,0,espeakng_loader.get_data_path().encode(),0)
        if self.rate<=0 or self.lib.espeak_SetVoiceByName(b'ta')!=0:
            raise RuntimeError('Tamil speech engine unavailable.')
        self.chunks=[]
        callback=ct.CFUNCTYPE(ct.c_int,ct.c_void_p,ct.c_int,ct.c_void_p)
        self.receiver=callback(self.receive)
        self.lib.espeak_SetSynthCallback(self.receiver)
        self.lib.espeak_Synth.argtypes=[ct.c_char_p,ct.c_size_t,ct.c_uint,ct.c_int,ct.c_uint,
                                       ct.c_uint,ct.c_void_p,ct.c_void_p]

    def receive(self,buf,n,_):
        if buf and n>0:
            self.chunks.append(ct.string_at(buf,n*2))
        return 0

    def make(self,text):
        self.chunks.clear()
        raw=text.replace('[[','').replace(']]','').encode()
        result=self.lib.espeak_Synth(raw,len(raw)+1,0,1,0,1,None,None)
        if result or not self.chunks:
            raise HTTPException(503,'Tamil speech is unavailable.')
        return np.frombuffer(b''.join(self.chunks),dtype='<i2').astype(np.float32)/32768,self.rate


tamil_lock=threading.Lock()


@lru_cache
def tamil_engine():
    return TamilSynth()


def tamil(text):
    with tamil_lock:
        return tamil_engine().make(text)


async def speak(text,metallic):
    import soundfile
    if re.search('[\u0b80-\u0bff]',text):
        samples,rate=await asyncio.to_thread(tamil,text)
    else:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        from winrt.windows.storage.streams import DataReader
        synth=SpeechSynthesizer()
        stream=await synth.synthesize_text_to_stream_async(text)
        reader=DataReader(stream)
        raw=bytearray(await reader.load_async(stream.size))
        reader.read_bytes(raw)
        samples,rate=soundfile.read(io.BytesIO(raw),dtype='float32')
    if metallic:
        samples=await asyncio.to_thread(ultron_voice.fx,samples,rate,0.52)
    return ultron_voice.wav_bytes(samples,rate)


async def ocr(data):
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import InMemoryRandomAccessStream,DataWriter
    from winrt.windows.graphics.imaging import BitmapDecoder
    if not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data)<32 or any(
            not 1<=int.from_bytes(data[i:i+4],'big')<=2600 for i in (16,20)):
        raise HTTPException(400,'Choose a smaller screen area.')
    engine=OcrEngine.try_create_from_user_profile_languages()
    if not engine:
        raise HTTPException(503,'Install a Windows OCR language pack.')
    stream=InMemoryRandomAccessStream()
    writer=DataWriter(stream)
    writer.write_bytes(data)
    await writer.store_async()
    writer.detach_stream()
    stream.seek(0)
    decoder=await BitmapDecoder.create_async(stream)
    bitmap=await decoder.get_software_bitmap_async()
    return (await engine.recognize_async(bitmap)).text
