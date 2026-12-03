"""Explicit setup-only downloads from OpenCV Zoo. Never reads or uploads datasets."""
import hashlib
import json
import urllib.request
from src.utils.file_manager import ROOT

MODELS = {
 'face_detection_yunet_2023mar.onnx': ('face_detection_yunet', '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4'),
 'face_recognition_sface_2021dec.onnx': ('face_recognition_sface', '0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79'),
}


def main():
    folder = ROOT / 'models'
    folder.mkdir(exist_ok=True)
    manifest = {}
    for name, (subdir, expected) in MODELS.items():
        path = folder / name
        url = f'https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/{subdir}/{name}'
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise RuntimeError(f'Existing model checksum mismatch: {name}; not overwriting')
        else:
            temporary = path.with_suffix('.download')
            try:
                print('Downloading', name, flush=True)
                with urllib.request.urlopen(url, timeout=120) as response, temporary.open('xb') as out:
                    while True:
                        block = response.read(1024 * 1024)
                        if not block:
                            break
                        out.write(block)
                if hashlib.sha256(temporary.read_bytes()).hexdigest() != expected:
                    raise RuntimeError(f'Download checksum mismatch: {name}')
                temporary.rename(path)
            finally:
                temporary.unlink(missing_ok=True)
        manifest[name] = dict(source=url, sha256=expected)
        print('Verified', name, flush=True)
    (folder / 'manifest.json').write_text(json.dumps(manifest, indent=2))

if __name__ == '__main__':
    main()
