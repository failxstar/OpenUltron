"""Restore only missing speech model files on an explicitly requested rebuild."""
from pathlib import Path
import hashlib
import urllib.request
import tempfile
import shutil

ROOT = Path(__file__).resolve().parents[1] / 'models'
WHISPER = 'https://huggingface.co/Systran/faster-whisper-base/resolve/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66/'
SPEAKER = 'https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/main/'
FILES = {
    'whisper-base/model.bin':'d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9',
    'whisper-base/config.json':'56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a',
    'whisper-base/tokenizer.json':'fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab',
    'whisper-base/vocabulary.txt':'34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913',
    'voice-id/voxceleb_resnet34_LM.onnx':'7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068'
}


def verify(path, expected):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=expected:
            raise RuntimeError('Unexpected checksum: '+str(path))


if __name__=='__main__':
    for name,digest in FILES.items():
        path=ROOT/name
        if path.exists():
            verify(path,digest)
            print('Verified',name)
            continue
        path.parent.mkdir(exist_ok=True,parents=True)
        url=(WHISPER if name.startswith('whisper-base/') else SPEAKER)+path.name
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            tmp=Path(folder)/path.name
            with urllib.request.urlopen(url,timeout=120) as response,tmp.open('xb') as stream:
                shutil.copyfileobj(response,stream)
            verify(tmp,digest)
            tmp.rename(path)
            print('Installed',name)
