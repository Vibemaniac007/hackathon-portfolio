"""Shared CLI options and local capture loop."""
import logging
import time
import cv2
from src.camera.camera_manager import CameraManager
from src.camera.preview import show


def camera_options(parser):
    parser.add_argument('--camera-index', type=int, required=True,
                        help='SVPRO index from `python -m src.camera.camera_test --list`')
    parser.add_argument('--backend', choices=['auto', 'avfoundation', 'default'], default='auto')
    parser.add_argument('--width', type=int, default=1920)
    parser.add_argument('--height', type=int, default=1200)


def capture_loop(args, process):
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
    logging.info('Using camera index %d; confirm the preview shows the SVPRO before saving', args.camera_index)
    cam = CameraManager(args.camera_index, args.backend)
    try:
        if not cam.open(args.width, args.height):
            return 1
        start, count, status = time.perf_counter(), 0, 'SPACE capture | Q quit'
        while True:
            frame = cam.read()
            if frame is None:
                logging.error('Camera disconnected; collection stopped')
                return 1
            count += 1
            h, w = frame.shape[:2]
            if count == 1:
                logging.info('Requested %sx%s; actual %sx%s', args.width, args.height, w, h)
            display, description, save = process(frame)
            fps = count / max(time.perf_counter() - start, .001)
            key = show(display, f'{w}x{h} | {fps:.1f} FPS\n{description}\n{status}')
            if key in (ord('q'), ord('Q')):
                return 0
            if key == 32:
                status = save()
                logging.info(status)
    except (OSError, ValueError, RuntimeError, cv2.error) as exc:
        logging.error('Collection stopped: %s', exc)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        cam.release()
        cv2.destroyAllWindows()
