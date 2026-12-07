import os
import glob

os.environ.setdefault(
    "HF_HOME", os.path.join(os.path.dirname(os.path.abspath(__file__)), "hf_models")
)

import whisperx
from whisperx.utils import get_writer

# =====================================================================
# CONFIGURATION
# =====================================================================
os.environ["OMP_NUM_THREADS"] = "4"
os.environ["PYTHONWARNINGS"] = "ignore"

HF_TOKEN = os.environ.get("HF_TOKEN")
if not HF_TOKEN:
    raise RuntimeError("Set the HF_TOKEN environment variable before running.")
LANGUAGE = "en"
COMPUTE_TYPE = "float32"

INPUT_DIR = os.environ.get("INPUT_DIR", "input_clips")
OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "output_transcripts")

MIN_SPEAKERS = None
MAX_SPEAKERS = None

device="cuda"

def run_batch():
    audio_files = glob.glob(os.path.join(INPUT_DIR, "*.wav")) + \
                  glob.glob(os.path.join(INPUT_DIR, "*.mp3")) + \
                  glob.glob(os.path.join(INPUT_DIR, "*.m4a"))

    if not audio_files:
        print(f"No audio files found in '{INPUT_DIR}'.")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print(f"Found {len(audio_files)} audio files inside '{INPUT_DIR}' to process.")

    print("Loading WhisperX transcription models...")
    model = whisperx.load_model("large-v3", device=device, compute_type=COMPUTE_TYPE,
task="transcribe", vad_method="pyannote", vad_options={"vad_onset": 0.25, "vad_offset": 0.15, "chunk_size": 30,}, asr_options={"beam_size": 10, "patience": 2.0,},)
    model_a, metadata = whisperx.load_align_model(language_code=LANGUAGE, device=device)

    print("Loading PyAnnote diarization pipeline...")
    diarize_model = whisperx.diarize.DiarizationPipeline(
        model_name="pyannote/speaker-diarization-community-1",
        token=HF_TOKEN,
        device=device
    )


    writer = get_writer("all", OUTPUT_DIR)

    for idx, file_path in enumerate(sorted(audio_files), 1):
        file_name = os.path.basename(file_path)
        print(f"\n{'='*60}")
        print(f"Processing [{idx}/{len(audio_files)}]: {file_name}")
        print(f"{'='*60}")

        try:
            print("Transcribing...")
            audio = whisperx.load_audio(file_path)
            result = model.transcribe(audio, batch_size=4, language=LANGUAGE, print_progress=True)

            print("Aligning timestamps...")
            result = whisperx.align(result["segments"], model_a, metadata, audio, device=device, return_char_alignments=False)

            print("Diarizing...")
            diarize_segments = diarize_model(audio, min_speakers=MIN_SPEAKERS, max_speakers=MAX_SPEAKERS)

            print("Mapping speaker segments...")
            final_result = whisperx.assign_word_speakers(diarize_segments, result)

            print(f"Saving output files to '{OUTPUT_DIR}'...")
            final_result["language"] = LANGUAGE
            writer(final_result, file_path, {"max_line_width": None, "max_line_count": None, "highlight_words": False})
            print(f"Finished processing: {file_name}")

        except Exception as e:
            print(f"Error processing {file_name}: {e}")
            continue

    print(f"\nSuccess! Check your '{OUTPUT_DIR}' folder.")

if __name__ == "__main__":
    run_batch()
