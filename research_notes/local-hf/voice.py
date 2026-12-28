# /// script
# requires-python = ">=3.12"
# dependencies = ["torch==2.9.1", "sentencepiece>=0.2", "transformers==5.12.1"]
# ///
"""Local Mongolian TTS → ASR smoke test. MMS weights are for noncommercial use."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import wave

from huggingface_hub import snapshot_download
import sentencepiece
import torch
from transformers import VitsModel, VitsTokenizer, MoonshineForConditionalGeneration


def fetch(folder):
    for name, repo, rev, files in [
        ("tts", "nugjii/mms-tts-mon-fixed", "a498163685a1791ec656509cef14778d3314c8bd",
         ["vocab.json", "tokenizer_config.json", "special_tokens_map.json"]),
        ("stt", "orgilj/moonshine-mn", "4faddc4f00965a6f2d39209e89db5394ccd3fa10",
         ["mn_bpe.model", "generation_config.json", "preprocessor_config.json"]),
    ]:
        snapshot_download(repo, revision=rev, local_dir=folder / name,
                          allow_patterns=["config.json", "model.safetensors", *files])


@torch.inference_mode()
def test(folder, output):
    torch.set_num_threads(4)
    tts = VitsModel.from_pretrained(folder / "tts", local_files_only=True).eval()
    tokenizer = VitsTokenizer.from_pretrained(folder / "tts", local_files_only=True)
    asr = MoonshineForConditionalGeneration.from_pretrained(folder / "stt", local_files_only=True).eval()
    bpe = sentencepiece.SentencePieceProcessor(model_file=str(folder / "stt/mn_bpe.model"))
    assert tts.config.sampling_rate == 16000
    torch.manual_seed(42)
    if output:
        output.mkdir(parents=True, exist_ok=True)
    for i, text in enumerate(["Сайн байна уу", "Өнөөдөр шинэ файл орууллаа", "Мэдлэгийн сангаас хариулт олдсонгүй"], 1):
        start = perf_counter()
        audio = tts(**tokenizer(text, return_tensors="pt")).waveform
        mid = perf_counter()
        # This checkpoint takes unnormalized 16 kHz mono and reserves IDs 0, 1, 2.
        ids = asr.generate(audio, attention_mask=torch.ones_like(audio, dtype=torch.long), num_beams=5, max_length=181)[0].tolist()
        decoded = bpe.decode([x - 3 for x in ids if x >= 3])
        end = perf_counter()
        print(f"{text} → {decoded} | audio={audio.numel()/16000:.2f}s TTS={mid-start:.3f}s ASR={end-mid:.3f}s")
        if output:
            pcm = (audio[0].clamp(-1, 1) * 32767).short().numpy()
            with (output / f"sample-{i}.wav").open("xb") as file, wave.open(file, "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
                wav.writeframes(pcm.tobytes())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, help="Offline directory containing tts/ and stt/")
    parser.add_argument("--output", type=Path, help="Optional directory for three WAV files")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        if not args.local:
            fetch(Path(temp))
        test(args.local or Path(temp), args.output)
