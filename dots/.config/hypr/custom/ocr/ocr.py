#!/usr/bin/env python3
"""On-demand English screenshot OCR. Local models, CPU only, no persistent process."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time

# Bound native thread pools before importing NumPy/OpenCV/ONNX Runtime.
for name,value in {'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'1','NUMEXPR_NUM_THREADS':'1'}.items():os.environ[name]=value
HERE=Path(__file__).resolve().parent
DATA=Path.home()/'.local/share/rdp-screen-ocr'


def notify(title,message):
    try:subprocess.run(['notify-send','-a','Screen OCR',title,message],timeout=3,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except (OSError,subprocess.SubprocessError):pass


def engine():
    import cv2
    import onnxruntime
    from rapidocr import RapidOCR, EngineType, LangDet, LangRec, ModelType, OCRVersion
    from rapidocr.utils.download_file import DownloadFile
    cv2.setNumThreads(1)
    onnxruntime.disable_telemetry_events()
    manifest=json.loads((HERE/'models.json').read_text())
    for entry in manifest.values():
        path=DATA/'models'/entry['file']
        if not path.is_file():
            raise RuntimeError('OCR model missing or damaged. Run the documented OCR setup again.')
        with path.open('rb') as model:
            digest = hashlib.file_digest(model, 'sha256').hexdigest()
        if digest != entry['sha256']:
            raise RuntimeError('OCR model missing or damaged. Run the documented OCR setup again.')
    def offline(*args,**kwargs):raise RuntimeError('A dependency attempted a download. Re-run OCR setup; captures run offline.')
    DownloadFile.run=staticmethod(offline)
    return RapidOCR(params={
        'Global.use_cls':False,
        'Global.use_preprocess_img':False,
        'Global.use_vertical_padding':True,
        'Global.return_word_box':False,
        'Global.return_single_char_box':False,
        'Global.log_level':'critical',
        'Global.model_root_dir':str(DATA/'models'),
        'EngineConfig.onnxruntime.intra_op_num_threads':1,
        'EngineConfig.onnxruntime.inter_op_num_threads':1,
        'EngineConfig.onnxruntime.use_cuda':False,
        'EngineConfig.onnxruntime.use_dml':False,
        'EngineConfig.onnxruntime.use_cann':False,
        'EngineConfig.onnxruntime.use_coreml':False,
        'Det.engine_type':EngineType.ONNXRUNTIME,'Det.ocr_version':OCRVersion.PPOCRV5,'Det.model_type':ModelType.MOBILE,'Det.lang_type':LangDet.MULTI,
        'Det.model_path':str(DATA/'models'/manifest['detector']['file']),
        'Det.limit_type':'max','Det.limit_side_len':1600,
        'Det.mean':[0.485,0.456,0.406],'Det.std':[0.229,0.224,0.225],
        'Rec.engine_type':EngineType.ONNXRUNTIME,'Rec.ocr_version':OCRVersion.PPOCRV5,'Rec.model_type':ModelType.MOBILE,'Rec.lang_type':LangRec.EN,
        'Rec.model_path':str(DATA/'models'/manifest['recognizer']['file']),
        'Rec.rec_batch_num':1,
    })


def prepare(image, crop=None):
    import numpy as np
    import cv2

    x, y, width, height = crop or (0, 0, image.width, image.height)
    if min(x, y) < 0 or min(width, height) <= 0 or x + width > image.width or y + height > image.height:
        raise ValueError('Selected region is outside the screenshot')

    # Keep only the final BGR buffer at selection size. Each tile also stays
    # below 2**24 pixels so every float32 histogram bin is an exact count.
    bgr = np.empty((height, width, 3), dtype=np.uint8)
    counts = np.zeros(256, dtype=np.int64)
    for top in range(0, height, 128):
        bottom = min(top + 128, height)
        for left in range(0, width, 4096):
            right = min(left + 4096, width)
            tile = image.crop((x + left, y + top, x + right, y + bottom))
            rgb = np.asarray(tile if tile.mode == 'RGB' else tile.convert('RGB'))
            cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR, dst=bgr[top:bottom, left:right])
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            counts += cv2.calcHist([gray], [0], None, [256], [0, 256]).ravel().astype(np.int64)

    size = width * height
    middle = np.searchsorted(counts.cumsum(), [(size + 1)//2, size//2 + 1])
    dark = bool(middle.sum() < 180 and 0.002 < counts[161:].sum()/size < 0.45)
    if dark:
        cv2.bitwise_not(bgr, dst=bgr)
    return bgr, {'inverted_dark': dark}


def _ink_levels(gray):
    """Linear 90th and 10th percentiles for the 256 possible gray levels."""
    import cv2
    import numpy as np

    # OpenCV histogram counts are exact only through 2**24 pixels.
    if gray.size > 2**24 or gray.dtype != np.uint8:
        return np.percentile(gray, [90, 10])
    counts = cv2.calcHist([gray], [0], None, [256], [0, 256]).ravel().cumsum()
    def percentile(q):
        position = (gray.size - 1) * q
        rank = int(position)
        fraction = position - rank
        lo = int(counts.searchsorted(rank, side='right'))
        if not fraction:
            return float(lo)
        hi = int(counts.searchsorted(rank + 1, side='right'))
        # Match NumPy's interpolation from the nearer endpoint.
        if fraction < 0.5:
            return lo + (hi - lo) * fraction
        return hi - (hi - lo) * (1 - fraction)
    return percentile(0.9), percentile(0.1)


def ink_edges(array,boxes):
    """Refine box padding for layout only; recognition pixels are never thresholded."""
    import numpy as np
    import cv2
    if not boxes:return []
    edges=[]
    for box in boxes:
        x0=max(0,int(min(p[0] for p in box)));x1=min(array.shape[1],int(max(p[0] for p in box))+1)
        y0=max(0,int(min(p[1] for p in box)));y1=min(array.shape[0],int(max(p[1] for p in box))+1)
        pixels = array[y0:y1, x0:x1]
        if pixels.size:
            crop = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY)
            light, dark = _ink_levels(crop)
            threshold=light-max(20.0,(light-dark)*0.35)
            columns=np.flatnonzero(np.sum(crop<threshold,axis=0)>=max(1,crop.shape[0]*0.08))
            if len(columns):edges.append((x0+float(columns[0]),x0+float(columns[-1])+1));continue
        edges.append((float(x0),float(x1)))
    return edges


def lock_busy(path, ignore_pid=None):
    """Check whether an exclusive flock is held on path without acquiring one."""
    try:
        info = path.stat()
        target = f'{os.major(info.st_dev):02x}:{os.minor(info.st_dev):02x}:{info.st_ino}'
        ignored = None if ignore_pid is None else str(ignore_pid)
        with open('/proc/locks') as locks:
            for line in locks:
                parts = line.split()
                if (len(parts) >= 6 and parts[1] == 'FLOCK' and parts[3] == 'WRITE'
                        and parts[5] == target and parts[4] != ignored):
                    return True
    except OSError:
        return False
    return False


def acquire_preload_guard(path):
    """Acquire an exclusive nonblocking guard for speculative preloads."""
    guard = None
    try:
        guard = path.open('a')
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return guard
    except OSError:
        if guard is not None:
            guard.close()
        return None
    except BaseException:
        if guard is not None:
            guard.close()
        raise


def _skip_preload(cancel=None, ready=None, lock_path=None):
    if cancel is not None and cancel.is_set():
        return True
    return (lock_path is not None and (ready is None or not ready.is_set())
            and lock_busy(lock_path, ignore_pid=os.getpid()))


def preload(cancel=None, ready=None, lock_path=None):
    if ready is not None:
        ready.wait(0.25)
    if _skip_preload(cancel, ready, lock_path):
        return None
    return load_models(cancel, ready, lock_path)


def load_models(cancel=None, ready=None, lock_path=None):
    """Load the pinned runtime's lazy models during interactive selection."""
    if _skip_preload(cancel, ready, lock_path):
        return None
    ocr = engine()
    if _skip_preload(cancel, ready, lock_path):
        return None
    ocr._load_det_model()
    if _skip_preload(cancel, ready, lock_path):
        return None
    ocr._load_rec_model()
    return ocr


def selection_request(stream):
    # The selector sends one line over a private pipe. EOF means cancellation.
    line = stream.readline(65536)
    if not line:
        return None
    request = json.loads(line)
    if (not isinstance(request, list) or len(request) != 5 or
            not isinstance(request[0], str) or not request[0] or
            any(type(value) is not int for value in request[1:])):
        raise ValueError("Invalid region selector request")
    return Path(request[0]), request[1:]


def extract(path,crop=None,prepared=None):
    from PIL import Image
    from layout import reconstruct
    started=time.perf_counter()
    with Image.open(path) as image:
        if image.width*image.height>25_000_000:raise ValueError('Screenshot exceeds the 25-megapixel safety limit. Select a smaller capture.')
        array,preprocessing=prepare(image, crop)
    del image
    ocr=prepared.result() if prepared is not None else None
    if ocr is None:
        ocr=engine()
    ready=time.perf_counter()
    result=ocr(array,use_cls=False)
    finished=time.perf_counter()
    boxes=result.boxes.tolist() if result.boxes is not None else []
    texts=list(result.txts or [])
    text=reconstruct(boxes,texts,ink_edges(array,boxes))
    return {'text':text,'boxes':boxes,'texts':texts,'scores':list(result.scores) if result.scores is not None else [],'preprocessing':preprocessing,'setup_seconds':ready-started,'inference_seconds':finished-ready,'total_seconds':time.perf_counter()-started}


def identity(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid():raise ValueError('Capture must be a regular file owned by your user')
    return (info.st_dev,info.st_ino,info.st_mtime_ns,info.st_size)


def clean_input(path,expected):
    try:
        if expected is not None and identity(path)==expected:path.unlink()
    except (OSError,ValueError):pass


def selected_capture():
    region=subprocess.run(['slurp',*shlex.split(os.environ.get('SLURP_ARGS',''))],capture_output=True,text=True)
    if region.returncode or not region.stdout.strip():return None
    directory=tempfile.TemporaryDirectory(prefix='screen-ocr-',dir=os.environ.get('XDG_RUNTIME_DIR'))
    try:
        image=Path(directory.name)/'capture.png'
        subprocess.run(['grim','-l','0','-g',region.stdout.strip(),str(image)],check=True,capture_output=True,timeout=10)
        return directory,image
    except BaseException:
        directory.cleanup();raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--image',type=Path);source.add_argument('--select',action='store_true')
    source.add_argument('--wait-for-image', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--crop',nargs=4,type=int,metavar=('X','Y','WIDTH','HEIGHT'))
    parser.add_argument('--delete-input',action='store_true')
    output=parser.add_mutually_exclusive_group();output.add_argument('--stdout',action='store_true');output.add_argument('--json',action='store_true')
    args=parser.parse_args()
    try:
        os.nice(5)
    except OSError:
        pass  # Scheduling hints are optional.
    image=args.image;expected=None;temporary=None
    pool = prepared = cancel = ready = preload_guard = None
    try:
        lockdir=Path(os.environ.get('XDG_RUNTIME_DIR',tempfile.gettempdir()))
        lockpath=lockdir/f'rdp-screen-ocr-{os.getuid()}.lock'
        preload_lockpath=lockdir/f'rdp-screen-ocr-{os.getuid()}.preload.lock'
        def start_preload(watch_lock=False):
            nonlocal pool, prepared, cancel, ready, preload_guard
            if watch_lock:
                preload_guard = acquire_preload_guard(preload_lockpath)
                if preload_guard is None:
                    return
                if lock_busy(lockpath):
                    preload_guard.close()
                    preload_guard = None
                    return
            from concurrent.futures import ThreadPoolExecutor
            from threading import Event
            pool = ThreadPoolExecutor(max_workers=1)
            ready = Event()
            cancel = Event()
            if watch_lock:
                prepared = pool.submit(preload, cancel, ready, lockpath)
            else:
                prepared = pool.submit(preload, cancel, ready)
        if args.wait_for_image:
            if not lock_busy(lockpath):
                start_preload(watch_lock=True)
            request = selection_request(sys.stdin)
            if request is None:
                return 0
            image, args.crop = request
        if image is not None:expected=identity(image)
        with lockpath.open('a') as guard:
            try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise RuntimeError('Another OCR capture is still running. Try again in a moment.')
            if ready is not None:
                ready.set()
            if args.select:
                start_preload(watch_lock=False)
                capture=selected_capture()
                if capture is None:return 0
                temporary,image=capture
                ready.set()
            result=extract(image,args.crop,prepared)
            if args.json:print(json.dumps(result,ensure_ascii=False));return 0
            if not result['text'].strip():raise RuntimeError('No readable English text found. Clipboard was left unchanged.')
            if args.stdout:sys.stdout.write(result['text']);return 0
            subprocess.run(['wl-copy','--type','text/plain;charset=utf-8'],input=result['text'].encode('utf-8'),check=True,timeout=5)
            notify('Text copied','English text is on the clipboard.')
        return 0
    except Exception as exc:
        if args.stdout or args.json:print(str(exc),file=sys.stderr)
        else:notify('OCR failed',str(exc))
        return 1
    finally:
        if cancel is not None:
            cancel.set()
            ready.set()
        if args.delete_input and image is not None:clean_input(image,expected)
        if pool is not None:pool.shutdown(wait=True, cancel_futures=True)
        if preload_guard is not None:preload_guard.close()
        if temporary is not None:temporary.cleanup()

if __name__=='__main__':
    def interrupted(*_):raise RuntimeError('OCR was interrupted. Clipboard was left unchanged.')
    signal.signal(signal.SIGTERM,interrupted)
    raise SystemExit(main())
