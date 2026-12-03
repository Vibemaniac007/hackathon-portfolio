"""Discover cameras or run a finite no-save hardware smoke test."""
import argparse
import logging
import time
import cv2
from src.camera.camera_manager import CameraManager, device_names


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--list', action='store_true')
    p.add_argument('--camera-index', type=int)
    p.add_argument('--max-index', type=int, default=10)
    p.add_argument('--backend', choices=['auto', 'avfoundation', 'default'], default='auto')
    p.add_argument('--width', type=int, default=1280)
    p.add_argument('--height', type=int, default=720)
    p.add_argument('--frames', type=int, default=0, help='Stop after N frames; 0 runs until Q')
    p.add_argument('--no-preview', action='store_true', help='Requires --frames > 0')
    a = p.parse_args()
    if min(a.width, a.height, a.max_index) <= 0 or a.frames < 0 or (a.no_preview and not a.frames):
        p.error('Dimensions/max-index must be positive; no-preview requires positive frames')
    logging.basicConfig(level=logging.INFO)
    if a.list or a.camera_index is None:
        names = device_names()
        if names:
            print('macOS cameras (names only; order may differ from OpenCV indexes):')
            for name in names:
                print(f'  - {name}')
        devices = CameraManager.discover(a.max_index, a.backend, a.width, a.height)
        for d in devices:
            print(f'index={d.index} backend={d.backend} actual={d.width}x{d.height}')
        if not devices:
            logging.error('No camera returned a frame. Check USB and macOS Camera permissions.')
            return 1
        if a.camera_index is None:
            # Never auto-pick: index 0 is often the built-in or iPhone Continuity Camera.
            print('No camera opened. Identify the SVPRO (e.g. unplug/replug and re-list, '
                  'or preview each index), then pass --camera-index N.')
            return 0 if a.list else 2
        if a.list:
            return 0
    logging.info('Using camera index %d', a.camera_index)
    cam = CameraManager(a.camera_index, a.backend)
    count = 0
    start = time.perf_counter()
    try:
        if not cam.open(a.width, a.height):
            return 1
        while True:
            frame = cam.read()
            if frame is None:
                logging.error('Camera disconnected or returned no frame')
                return 1
            count += 1
            h, w = frame.shape[:2]
            fps = count / max(time.perf_counter() - start, .001)
            if count == 1:
                print(f'Requested {a.width}x{a.height}; actual {w}x{h}')
            if not a.no_preview:
                from src.camera.preview import show
                key = show(frame, f'{w}x{h} {fps:.1f} FPS | Q quit', 'Camera smoke test')
                if key in (ord('q'), ord('Q')):
                    break
            if a.frames and count >= a.frames:
                break
        print(f'Read {count} frames successfully ({fps:.1f} FPS). No images saved.')
        return 0
    except (cv2.error, OSError) as exc:
        logging.error('Camera test failed: %s', exc)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        cam.release()
        if not a.no_preview:
            cv2.destroyAllWindows()

if __name__ == '__main__':
    raise SystemExit(main())
