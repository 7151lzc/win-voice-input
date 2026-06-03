"""Speech recognition module using Vosk API with Chinese language support."""

import json
import os
import queue
import sys
import threading
import time
import urllib.request
import zipfile
import io
from pathlib import Path

import sounddevice as sd
import soundfile as sf

try:
    import vosk
except ImportError:
    vosk = None

# Vosk Chinese model URL (small model, ~42MB)
VOSK_CN_MODEL_URL = (
    "https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip"
)
VOSK_CN_MODEL_DIR = "vosk-model-small-cn-0.22"

# Audio parameters
SAMPLE_RATE = 16000
CHANNELS = 1
BLOCK_SIZE = 8000  # samples per block
DTYPE = 'int16'

# Sentinel value to signal recording thread to exit
_SENTINEL = object()


class SpeechRecognizer:
    """Speech recognition using Vosk offline engine."""

    def __init__(self, model_dir=None):
        self._model_dir = model_dir
        self._model = None
        self._recognizer = None
        self._audio_queue = queue.Queue()
        self._stream = None
        self._is_recording = False
        self._is_paused = False
        self._thread = None
        self._thread_done = threading.Event()  # signals thread has fully exited

        # Generation counter — prevents stale threads from corrupting state
        self._recording_gen = 0

        # Callbacks
        self.on_partial_result = None   # callback(partial_text)
        self.on_final_result = None     # callback(final_text)
        self.on_error = None            # callback(error_msg)
        self.on_recording_state = None  # callback(is_recording)

        self._recognition_timeout = 2.0  # seconds of silence before finalizing
        self._last_audio_time = 0

        self._model_loaded = False
        self._model_path = None

    # ── Model Management ────────────────────────────────────────────

    def get_default_model_dir(self):
        """Get default model directory (works for script and PyInstaller exe)."""
        base_dirs = []
        if getattr(sys, 'frozen', False):
            base_dirs.append(os.path.dirname(sys.executable))
            base_dirs.append(os.path.dirname(os.path.dirname(sys.executable)))
        else:
            base_dirs.append(os.path.dirname(os.path.abspath(__file__)))
        # Also check current working directory
        base_dirs.append(os.getcwd())

        candidates = []
        seen = set()
        for bd in base_dirs:
            c = os.path.join(bd, 'models', VOSK_CN_MODEL_DIR)
            c = os.path.normpath(c)
            if c not in seen:
                seen.add(c)
                candidates.append(c)

        for candidate in candidates:
            if os.path.isdir(candidate) and os.listdir(candidate):
                return candidate
        return candidates[0]

    def ensure_model(self, model_path=None, progress_callback=None):
        """Ensure Vosk model is downloaded and available.

        Returns (success: bool, message: str).
        """
        if vosk is None:
            return False, "Vosk library not installed. Run: pip install vosk"

        target_dir = model_path or self.get_default_model_dir()

        # Check if model already exists
        if os.path.exists(target_dir):
            required_files = ['am', 'conf', 'feat', 'ivector', 'mfcc', 'plda',
                              'rescore', 'rnnlm', 'spkvec', 'graph']
            # Just check if the directory has content
            if os.path.isdir(target_dir) and os.listdir(target_dir):
                self._model_path = target_dir
                self._model_loaded = True
                return True, "Model already downloaded"

        # Check for zip file
        zip_path = target_dir + '.zip'
        if os.path.exists(zip_path):
            try:
                self._extract_model(zip_path, target_dir)
                self._model_path = target_dir
                self._model_loaded = True
                return True, "Model extracted from zip"
            except Exception as e:
                return False, f"Failed to extract model: {e}"

        # Need to download
        os.makedirs(os.path.dirname(target_dir), exist_ok=True)

        try:
            if progress_callback:
                progress_callback(0, "准备下载语音模型...")

            def report(block_num, block_size, total_size):
                if progress_callback and total_size > 0:
                    pct = int(block_num * block_size * 100 / total_size)
                    pct = min(pct, 100)
                    progress_callback(pct, f"下载中 {pct}%")

            print(f"Downloading Vosk Chinese model from {VOSK_CN_MODEL_URL}...")
            print("This may take a few minutes depending on your internet speed.")

            urllib.request.urlretrieve(
                VOSK_CN_MODEL_URL, zip_path, reporthook=report
            )

            if progress_callback:
                progress_callback(95, "解压模型中...")

            self._extract_model(zip_path, target_dir)

            if progress_callback:
                progress_callback(100, "完成！")

            self._model_path = target_dir
            self._model_loaded = True
            return True, "Model downloaded and extracted"

        except Exception as e:
            return False, f"Failed to download model: {e}"

    def _extract_model(self, zip_path, target_dir):
        """Extract zip file to target directory."""
        # Check what's inside the zip
        with zipfile.ZipFile(zip_path, 'r') as zf:
            # Get the top-level directory name
            names = zf.namelist()
            top_dir = names[0].split('/')[0] if '/' in names[0] else names[0]

            # Check if we need to remove existing directory
            extract_dir = os.path.dirname(target_dir)
            temp_extract = os.path.join(extract_dir, top_dir)

            if os.path.exists(temp_extract):
                import shutil
                shutil.rmtree(temp_extract)

            print(f"Extracting to {extract_dir}...")
            zf.extractall(extract_dir)

            # If top_dir != target_dir name, rename
            if os.path.basename(temp_extract) != os.path.basename(target_dir):
                if os.path.exists(target_dir):
                    import shutil
                    shutil.rmtree(target_dir)
                os.rename(temp_extract, target_dir)

        # Cleanup zip
        try:
            os.remove(zip_path)
        except Exception:
            pass

    # ── Recognition Control ─────────────────────────────────────────

    def load_model(self, model_path=None):
        """Load Vosk model into memory."""
        if vosk is None:
            if self.on_error:
                self.on_error("Vosk library not installed")
            return False

        path = model_path or self._model_path or self.get_default_model_dir()

        try:
            vosk.SetLogLevel(-1)  # Suppress Vosk logging
            self._model = vosk.Model(path)
            self._model_path = path
            self._model_loaded = True
            return True
        except Exception as e:
            if self.on_error:
                self.on_error(f"Failed to load model: {e}")
            return False

    def start_recording(self, device=None):
        """Start recording from microphone.  Non-blocking — never waits on locks."""
        if not self._model_loaded and not self.load_model():
            return False

        if self._is_recording:
            return True

        # Signal any previous thread to exit (non-blocking)
        if self._thread and self._thread.is_alive():
            self._is_recording = False
            try:
                self._audio_queue.put(_SENTINEL)
            except Exception:
                pass
            # Do NOT join/wait here — would block main thread.
            # Generation counter isolates old thread from new state.
            self._thread_done.wait(timeout=0.1)

        self._thread = None
        self._stream = None
        self._thread_done.clear()
        self._audio_queue = queue.Queue()
        self._is_recording = True
        self._is_paused = False
        self._last_audio_time = time.time()

        # Bump generation so stale threads can't corrupt state
        self._recording_gen += 1
        gen = self._recording_gen

        # Create Vosk recognizer (fresh instance each recording)
        try:
            self._recognizer = vosk.KaldiRecognizer(self._model, SAMPLE_RATE)
            self._recognizer.SetWords(False)
        except Exception:
            self._is_recording = False
            self._thread_done.set()
            return False

        # Start audio stream in a separate thread
        self._thread = threading.Thread(
            target=self._recording_thread,
            args=(device, gen),
            daemon=True
        )
        self._thread.start()

        if self.on_recording_state:
            self.on_recording_state(True)

        return True

    def stop_recording(self):
        """Stop recording — signals thread to finalize and exit.

        IMPORTANT: Does NOT call Vosk FinalResult() directly from the
        calling thread.  Vosk's C internals are not safe for concurrent
        access from AcceptWaveform (recording thread) + FinalResult
        (this thread).  We just send sentinel + set flag; the
        recording thread does the finalization itself before exiting.

        Sentinel is put FIRST to avoid a race where the recording
        thread sees _is_recording=False and exits the while loop
        without ever processing the sentinel (and its _force_finalize).
        """
        if not self._is_recording:
            return

        # Put sentinel BEFORE clearing _is_recording.
        # This ensures the recording thread always processes the
        # sentinel and calls _force_finalize() before checking
        # _is_recording for loop exit.
        try:
            self._audio_queue.put(_SENTINEL)
        except Exception:
            pass

        self._is_recording = False

        if self.on_recording_state:
            self.on_recording_state(False)

    def pause_recording(self):
        """Pause recognition (keep mic open but don't process)."""
        self._is_paused = True

    def resume_recording(self):
        """Resume recognition."""
        self._is_paused = False
        self._last_audio_time = time.time()

    @property
    def is_recording(self):
        return self._is_recording

    # ── Audio Processing Thread ─────────────────────────────────────

    def _recording_thread(self, device=None, gen=0):
        """Main recording loop - captures audio and feeds to Vosk.

        Args:
            device: Audio input device index.
            gen: Recording generation — thread exits if this doesn't match
                 the current generation (prevents stale threads from
                 corrupting state).
        """
        try:
            with sd.RawInputStream(
                samplerate=SAMPLE_RATE,
                blocksize=BLOCK_SIZE,
                device=device,
                channels=CHANNELS,
                dtype=DTYPE,
                callback=self._audio_callback
            ) as stream:
                self._stream = stream

                while self._is_recording and self._recording_gen == gen:
                    try:
                        data = self._audio_queue.get(timeout=0.1)
                    except queue.Empty:
                        # Check for silence timeout
                        if self._recognizer and self._is_recording:
                            now = time.time()
                            if (now - self._last_audio_time >
                                    self._recognition_timeout):
                                self._force_finalize()
                        continue

                    if data is _SENTINEL:
                        # Sentinel received — exit loop.
                        # _force_finalize() will be called below.
                        break
                    if data is None:
                        break

                    if self._is_paused:
                        continue

                    # Feed audio to Vosk — only process while still recording.
                    # This check also prevents processing stale frames after
                    # stop_recording() has set _is_recording=False (sentinel
                    # is already in the queue and will be picked up next).
                    if self._recognizer and self._is_recording:
                        try:
                            if self._recognizer.AcceptWaveform(data):
                                result = json.loads(
                                    self._recognizer.Result()
                                )
                                text = result.get('text', '').strip()
                                if text and self.on_final_result:
                                    self.on_final_result(text)
                            else:
                                partial = json.loads(
                                    self._recognizer.PartialResult()
                                )
                                partial_text = partial.get(
                                    'partial', ''
                                ).strip()
                                if partial_text and self.on_partial_result:
                                    self.on_partial_result(partial_text)
                        except Exception:
                            # Vosk internal error on a single frame —
                            # don't kill the whole recording
                            pass

                # Always finalize any pending recognition before exit,
                # regardless of whether we exited via sentinel, flag
                # change, or stream error.  Safe to call multiple times
                # — second FinalResult() just returns empty text.
                self._force_finalize()

        except Exception as e:
            if self.on_error and self._is_recording:
                self.on_error(f"Recording error: {e}")

        finally:
            # Only update state if this is still the current generation
            if self._recording_gen == gen:
                self._is_recording = False
                if self.on_recording_state:
                    self.on_recording_state(False)
            self._stream = None
            self._thread_done.set()  # signal that thread has fully exited

    def _audio_callback(self, indata, frames, time_info, status):
        """Sounddevice callback - receives audio data."""
        if status:
            if self.on_error:
                self.on_error(f"Audio status: {status}")
        try:
            self._audio_queue.put(bytes(indata))
        except Exception:
            pass
        self._last_audio_time = time.time()

    def _force_finalize(self):
        """Force finalize current recognition result."""
        if not self._recognizer:
            return

        try:
            result = json.loads(self._recognizer.FinalResult())
            text = result.get('text', '').strip()
            if text and self.on_final_result:
                self.on_final_result(text)
        except Exception:
            pass

    # ── Audio Playback ──────────────────────────────────────────────

    def get_input_devices(self):
        """List available audio input devices."""
        devices = sd.query_devices()
        inputs = []
        for i, dev in enumerate(devices):
            if dev['max_input_channels'] > 0:
                inputs.append({
                    'index': i,
                    'name': dev['name'],
                    'channels': dev['max_input_channels'],
                    'default_samplerate': dev['default_samplerate']
                })
        return inputs

    def get_default_input_device(self):
        """Get default input device index."""
        default = sd.query_devices(kind='input')
        if default:
            return default['index']
        return 0

    def cleanup(self):
        """Release resources."""
        self.stop_recording()
        # Wait briefly for thread to finish
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._model = None
        self._recognizer = None


class DummyRecognizer:
    """Fallback recognizer when Vosk is not available.

    Uses sounddevice recording but no actual recognition.
    """

    def __init__(self, *args, **kwargs):
        self._is_recording = False
        self.on_partial_result = None
        self.on_final_result = None
        self.on_error = None
        self.on_recording_state = None
        self._model_loaded = False
        print(
            "WARNING: Vosk not installed. Install with: pip install vosk"
        )

    def ensure_model(self, *args, **kwargs):
        return False, "Vosk not installed"

    def load_model(self, *args, **kwargs):
        return False

    def start_recording(self, *args, **kwargs):
        if self.on_error:
            self.on_error(
                "语音识别引擎未安装。请运行: pip install vosk"
            )
        return False

    def stop_recording(self):
        pass

    @property
    def is_recording(self):
        return False

    def cleanup(self):
        pass


def create_recognizer():
    """Factory function - returns real or dummy recognizer."""
    if vosk is not None:
        return SpeechRecognizer()
    return DummyRecognizer()
