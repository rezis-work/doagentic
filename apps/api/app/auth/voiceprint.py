import io
import logging
import math
from dataclasses import dataclass

import av
import numpy as np

logger = logging.getLogger("do-agentic.voiceprint")

SAMPLE_RATE = 16000
N_FFT = 512
N_MELS = 24
N_MFCC = 16
VOICE_MATCH_THRESHOLD = 0.56


def voice_match_threshold_for_samples(sample_count: int) -> float:
    """
    Adaptive threshold for real human microphones & different spoken phrases:
    - 1 enrollment sample (e.g. right after voice account creation): 0.52
    - 2+ samples (multi-phrase centroid): 0.58
    Still rejects clearly different speakers while eliminating false rejections on real phones.
    """
    return 0.52 if sample_count <= 1 else 0.58


@dataclass
class VoiceprintResult:
    vector: list[float] | None
    duration_sec: float
    voiced_sec: float


def _hz_to_mel(hz: float) -> float:
    return 2595.0 * math.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: float) -> float:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _build_mel_filterbank(
    sr: int = SAMPLE_RATE,
    n_fft: int = N_FFT,
    n_mels: int = N_MELS,
    fmin: float = 80.0,
    fmax: float = 7600.0,
) -> np.ndarray:
    n_bins = n_fft // 2 + 1
    mel_min = _hz_to_mel(fmin)
    mel_max = _hz_to_mel(fmax)
    mels = np.linspace(mel_min, mel_max, n_mels + 2)
    hz = np.array([_mel_to_hz(float(m)) for m in mels])
    bins = np.floor((n_fft + 1) * hz / sr).astype(int)
    bins = np.clip(bins, 0, n_bins - 1)

    fb = np.zeros((n_mels, n_bins), dtype=np.float32)
    for m in range(1, n_mels + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center > left:
            fb[m - 1, left:center] = (np.arange(left, center) - left) / float(center - left)
        if right > center:
            fb[m - 1, center:right] = (right - np.arange(center, right)) / float(right - center)
        elif center < n_bins:
            fb[m - 1, center] = 1.0
    return fb


def _build_dct_matrix(n_mels: int = N_MELS, n_mfcc: int = N_MFCC) -> np.ndarray:
    # Type-II DCT skipping k=0 (volume) and applying sinusoidal liftering so
    # mic-distance spectral tilt (c1) doesn't dominate speaker timbre resonances.
    k = np.arange(1, n_mfcc + 1, dtype=np.float32)[:, None]
    n = np.arange(n_mels, dtype=np.float32)[None, :]
    dct = np.cos(math.pi * k * (n + 0.5) / n_mels).astype(np.float32)
    lifter = (1.0 + 11.0 * np.sin(math.pi * k / 22.0)).astype(np.float32)
    # Dampen c1 slightly (most sensitive to phone mic distance / room acoustics)
    lifter[0, 0] *= 0.45
    return dct * lifter


_MEL_FB = _build_mel_filterbank()
_DCT = _build_dct_matrix()
_HAMMING = np.hamming(400).astype(np.float32)  # 25ms @ 16kHz


def _decode_audio_to_pcm16k(audio_bytes: bytes) -> np.ndarray:
    """Decode webm/mp4/m4a/ogg/wav/mp3 bytes to mono 16kHz float32 PCM via PyAV."""
    chunks: list[np.ndarray] = []
    with av.open(io.BytesIO(audio_bytes)) as container:
        audio_streams = [s for s in container.streams if s.type == "audio"]
        if not audio_streams:
            return np.zeros(0, dtype=np.float32)
        stream = audio_streams[0]
        resampler = av.audio.resampler.AudioResampler(
            format="fltp",
            layout="mono",
            rate=SAMPLE_RATE,
        )
        for frame in container.decode(stream):
            for resampled in resampler.resample(frame):
                arr = resampled.to_ndarray()
                if arr.ndim == 2:
                    arr = arr[0]
                chunks.append(arr.astype(np.float32))
        for resampled in resampler.resample(None):
            arr = resampled.to_ndarray()
            if arr.ndim == 2:
                arr = arr[0]
            chunks.append(arr.astype(np.float32))

    if not chunks:
        return np.zeros(0, dtype=np.float32)
    pcm = np.concatenate(chunks)
    # Cap at 25 seconds for safety
    max_samples = SAMPLE_RATE * 25
    if pcm.shape[0] > max_samples:
        pcm = pcm[:max_samples]
    return pcm


def _estimate_pitch_hz(frame: np.ndarray) -> float:
    """Autocorrelation pitch estimate in 75–380 Hz speech band."""
    f = frame - float(np.mean(frame))
    energy = float(np.dot(f, f))
    if energy < 1e-6:
        return 0.0
    ac = np.correlate(f, f, mode="full")[len(f) - 1 :]
    min_lag = SAMPLE_RATE // 380  # ~42 samples
    max_lag = min(len(ac) - 1, SAMPLE_RATE // 75)  # ~213 samples
    if max_lag <= min_lag:
        return 0.0
    segment = ac[min_lag:max_lag]
    peak_idx = int(np.argmax(segment))
    if segment[peak_idx] / energy < 0.25:
        return 0.0
    lag = min_lag + peak_idx
    return float(SAMPLE_RATE) / float(lag)


def extract_voiceprint(audio_bytes: bytes) -> VoiceprintResult:
    """
    Extract a compact, L2-normalized 35-dim acoustic speaker embedding:
      - 16 mean MFCCs (vocal tract / formant signature)
      - 16 std MFCCs  (articulation / timbre variance)
      - 3 prosodic/spectral stats (normalized F0 pitch, spectral centroid, spectral rolloff)
    """
    try:
        pcm = _decode_audio_to_pcm16k(audio_bytes)
    except Exception as exc:
        logger.warning("Voiceprint decode failed: %s", exc)
        return VoiceprintResult(vector=None, duration_sec=0.0, voiced_sec=0.0)

    duration_sec = float(pcm.shape[0]) / float(SAMPLE_RATE)
    if pcm.shape[0] < int(0.35 * SAMPLE_RATE):
        return VoiceprintResult(vector=None, duration_sec=duration_sec, voiced_sec=0.0)

    # Pre-emphasis filter (boosts upper formants for speaker discrimination)
    pcm = np.append(pcm[0], pcm[1:] - 0.97 * pcm[:-1]).astype(np.float32)

    frame_len = 400  # 25ms
    hop_len = 160    # 10ms
    n_frames = 1 + (pcm.shape[0] - frame_len) // hop_len
    if n_frames < 10:
        return VoiceprintResult(vector=None, duration_sec=duration_sec, voiced_sec=0.0)

    # Strided frame matrix
    indices = np.arange(frame_len)[None, :] + np.arange(n_frames)[:, None] * hop_len
    frames = pcm[indices]

    # Simple energy VAD to drop silence frames
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-10)
    peak_rms = float(np.percentile(rms, 90))
    vad_thresh = max(0.004, peak_rms * 0.14)
    voiced_mask = rms >= vad_thresh
    voiced_frames = frames[voiced_mask]
    voiced_sec = float(voiced_frames.shape[0] * hop_len) / float(SAMPLE_RATE)

    if voiced_frames.shape[0] < 12:
        return VoiceprintResult(vector=None, duration_sec=duration_sec, voiced_sec=voiced_sec)

    windowed = voiced_frames * _HAMMING[None, :]
    spec = np.fft.rfft(windowed, n=N_FFT, axis=1)
    power = (np.abs(spec) ** 2) / float(N_FFT)

    # Mel energies -> log -> MFCCs (16 dims)
    mel_e = np.maximum(1e-10, power @ _MEL_FB.T)
    log_mel = np.log(mel_e)
    mfccs = log_mel @ _DCT.T  # (n_voiced, 16)

    # Cepstral mean/var summary
    mfcc_mean = np.mean(mfccs, axis=0)
    mfcc_std = np.std(mfccs, axis=0)

    # Spectral centroid & rolloff (normalized)
    freqs = np.linspace(0.0, SAMPLE_RATE / 2.0, N_FFT // 2 + 1, dtype=np.float32)
    mag = np.sqrt(power + 1e-10)
    mag_sum = np.sum(mag, axis=1) + 1e-10
    centroid = float(np.mean((mag @ freqs) / mag_sum)) / 4000.0
    cum = np.cumsum(power, axis=1)
    tot = cum[:, -1:] + 1e-10
    rolloff_idx = np.argmax(cum >= 0.85 * tot, axis=1)
    rolloff = float(np.mean(freqs[rolloff_idx])) / 6000.0

    # Pitch F0 across sampled voiced frames
    step = max(1, voiced_frames.shape[0] // 25)
    pitches = [_estimate_pitch_hz(voiced_frames[i]) for i in range(0, voiced_frames.shape[0], step)]
    valid_pitches = [p for p in pitches if p > 0]
    median_f0 = (float(np.median(valid_pitches)) / 250.0) if valid_pitches else 0.6

    # Combine & L2-normalize
    raw_vec = np.concatenate(
        [
            mfcc_mean,
            mfcc_std * 0.65,
            np.array([median_f0 * 3.0, centroid * 2.5, rolloff * 2.0], dtype=np.float32),
        ]
    ).astype(np.float32)
    norm = float(np.linalg.norm(raw_vec))
    if norm < 1e-8 or not math.isfinite(norm):
        return VoiceprintResult(vector=None, duration_sec=duration_sec, voiced_sec=voiced_sec)
    unit = (raw_vec / norm).tolist()
    return VoiceprintResult(
        vector=[round(float(x), 6) for x in unit],
        duration_sec=round(duration_sec, 2),
        voiced_sec=round(voiced_sec, 2),
    )


def compare_voiceprints(enrolled_samples: list[list[float]], probe: list[float]) -> float:
    """
    Compare a probe voiceprint against the user's enrolled voiceprint samples.
    Uses a blend of centroid cosine similarity + best-sample cosine similarity, mapped cleanly to [0, 1].
    """
    if not enrolled_samples or not probe:
        return 0.0
    p = np.array(probe, dtype=np.float32)
    p_norm = float(np.linalg.norm(p))
    if p_norm < 1e-8:
        return 0.0
    p = p / p_norm

    valid = [np.array(s, dtype=np.float32) for s in enrolled_samples if len(s) == len(probe)]
    if not valid:
        return 0.0

    centroid = np.mean(np.stack(valid, axis=0), axis=0)
    c_norm = float(np.linalg.norm(centroid))
    centroid_sim = float(np.dot(p, centroid / c_norm)) if c_norm > 1e-8 else 0.0

    best_sim = max(
        float(np.dot(p, v / max(1e-8, float(np.linalg.norm(v)))))
        for v in valid
    )
    blended = 0.6 * centroid_sim + 0.4 * best_sim
    return round(max(0.0, min(1.0, blended)), 4)
