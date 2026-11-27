# Mirror Models – Upload Instructions

## Why a Mirror?

Hugging Face is the primary source for Pata Bolo's STT/TTS models.
The mirror exists as a fallback in case HF is slow or rate-limited during the Docker build.

## Which models can be mirrored?

| Model family | Licence | Can mirror? |
|---|---|---|
| IndicConformer (AI4Bharat) | MIT | ✅ Yes |
| Meta MMS VITS | CC-BY-NC-4.0 | ✅ Yes (non-commercial use only) |
| Piper English (rhasspy) | MIT | ✅ Yes |

## Upload steps

```bash
# Install GitHub CLI
brew install gh

# Create a release with model files as assets (each < 2 GB)
gh release create models-v1 \
  /path/to/hi/model.int8.onnx \
  /path/to/hi/tokens.txt \
  /path/to/hi-tts.itpack \
  /path/to/mr/model.int8.onnx \
  /path/to/mr/tokens.txt \
  /path/to/mr-tts.itpack \
  /path/to/ta/model.int8.onnx \
  /path/to/ta/tokens.txt \
  /path/to/ta-tts.itpack \
  /path/to/en/model.int8.onnx \
  /path/to/en/tokens.txt \
  /path/to/en-tts.onnx \
  --repo YOUR_ORG/YOUR_REPO \
  --title "Model Mirror v1" \
  --notes "Pata Bolo model mirror for Docker build fallback"
```

## Configuration

Set in `backend/models.json` under `sources[1]`:

```json
{
  "type": "github_release",
  "url": "https://github.com/YOUR_ORG/YOUR_REPO/releases/download/models-v1/{filename}"
}
```

Or set the `MODEL_MIRROR_URL` environment variable:

```
MODEL_MIRROR_URL=https://github.com/YOUR_ORG/YOUR_REPO/releases/download/models-v1
```

## Notes

- Each release asset must be **under 2 GB** (GitHub release file limit).
- Never commit model files to the git repository itself.
- The CC-BY-NC licence on MMS Indic voices prohibits commercial use; see `THIRD_PARTY.md`.
