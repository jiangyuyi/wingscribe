import argparse
import logging
import os
from pathlib import Path

# Set Hugging Face Mirror before importing huggingface_hub
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

from huggingface_hub import snapshot_download

from src.recognition.model_registry import MODEL_SPECS

logging.basicConfig(level=logging.INFO)


def download_bioclip(model_key: str = "bioclip-2"):
    spec = MODEL_SPECS.get(model_key)
    if not spec:
        raise ValueError(f"Unknown model key: {model_key}. Valid: {list(MODEL_SPECS)}")
    repo_id = spec.repo_id
    save_dir = Path("data/models") / spec.local_dir_name

    print(f"--- Downloading {repo_id} snapshot from {os.environ['HF_ENDPOINT']} ---")
    print(f"Target directory: {save_dir.absolute()}")

    snapshot_download(
        repo_id=repo_id,
        local_dir=save_dir,
        local_dir_use_symlinks=False,
        resume_download=True,
    )
    print(f"--- Success! Model snapshot saved to {save_dir} ---")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pre-download BioCLIP model weights.")
    parser.add_argument("--model", default="bioclip-2", choices=list(MODEL_SPECS))
    args = parser.parse_args()
    try:
        download_bioclip(args.model)
    except Exception as exc:
        print(f"\nError downloading model: {exc}")
        print("Tip: Check network or try setting HTTP_PROXY/HTTPS_PROXY environment variables.")
        raise SystemExit(1) from exc
