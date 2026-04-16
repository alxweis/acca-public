> ⚠️ **Public Showcase Only** — intentionally incomplete public version of a private project. Not meant to run as-is.

# ACCA — Automated Content Planning, Generation and Optimization

A closed-loop AI pipeline for automated planning, generation, and publishing of digital media.
The system is currently applied to Instagram content for AI-driven personas, integrating LLM orchestration, GPU-based diffusion pipelines, and production API workflows.

---

## What it does

Once an avatar is configured, the pipeline supports automated weekly execution:

1. **Plans** a week of posts (Feed / Reels / Stories) via an LLM, conditioned on the avatar's profile and last week's performance metrics.
2. **Generates** images and videos through ComfyUI workflows executed on remote GPU pods, with per-asset quality gates and automatic regeneration on failure.
3. **Publishes** via the Instagram Graph API, scheduled from a long-running service on a VPS.
4. **Feeds back** engagement data into the next planning cycle *(in progress)*.

All state — avatar profiles, plans, assets, metrics — lives in Firestore.

---

## Architecture

```
┌─────────────────────┐
│   Content Planning  │◄──────────────────────────────┐
│   LLM via           │                               │
│   OpenRouter        │                               │
└────────┬────────────┘                               │
         │ Content plan                               │ Performance data (Insights)
         ▼                                            │
┌─────────────────────┐                               │
│  Content Generation │                    ┌──────────┴──────────┐
│  ComfyUI via        │                    │   Feedback Loop     │
│  Runpod (GPU)       │                    │   via Instagram     │
└────────┬────────────┘                    │   Graph API         │
         │ Approved assets                 └──────────▲──────────┘
         ▼                                            │
┌─────────────────────┐                               │
│  Content Uploading  │───────────────────────────────┘
│  via Instagram      │  Posts go live
│  Graph API          │
└─────────────────────┘
```

Firestore acts as the system's backbone: every stage reads from and writes to it, which decouples the components and lets any step be resumed, retried, or inspected independently.

The pipeline is split across three environments by cost and workload: a Hetzner VPS for orchestration and the always-on upload service, Runpod for on-demand GPU compute, and Firestore as the shared state layer.

---

## Tech stack

| Layer | Tools |
|---|---|
| Planning | OpenRouter (LLM), structured plan validation |
| Generation | ComfyUI, SDXL / FLUX, LoRA, Florence2, UltimateSDUpscale, RIFE VFI, RealESRGAN |
| Infra | Runpod (GPU), Hetzner (VPS), Firestore, Docker |
| Publishing | Instagram Graph API |
| Language | Python 3.10+ |

---

## Status

| Component | State |
|---|---|
| Planning (LLM) | Working |
| Image generation (SDXL / FLUX) | Working |
| Video generation (diffusion + RIFE + RealESRGAN) | Working |
| Upload & scheduling (Graph API) | Working |
| Weekly cron scheduling | Working |
| Multi-avatar support | Implemented, not yet validated at scale |
| Feedback loop | In progress |
| Avatar profile / LoRA auto-generation | In progress |

Tested end-to-end on a single avatar over multiple weekly cycles.

---

## Pipeline details

### Content planning

An LLM produces a structured weekly plan covering concept, visual direction, caption, and release time for each post. Inputs are the avatar profile (theme, personality, audience, content strategy) and the previous week's metrics from the Graph API. The plan is validated for consistency before generation begins.

### Content generation

Media is generated through ComfyUI workflows dispatched to Runpod GPU pods. The pipeline is workflow-agnostic — any ComfyUI graph can be plugged in. Avatar-specific LoRA weights enforce visual consistency.

**Images** follow a multi-stage refinement loop: batch generation → automated candidate selection → upscaling → region-aware inpainting (guided by Florence2) → quality gate. Assets failing the gate are regenerated rather than patched.

**Videos** are generated via diffusion, then post-processed with per-frame upscaling (RealESRGAN), frame interpolation (RIFE VFI), and H.264 encoding at target resolution.

**Quality gates** check prompt adherence, appearance consistency against the avatar reference sheet, and platform compliance. Output is resized to the target Instagram format (1080×1350 Feed, 1080×1920 Reels/Stories).

### Publishing

Approved assets are handed to a 24/7 service on the VPS that schedules and publishes Feed posts, Reels, Carousels, and Stories via the Graph API. Quotas, rate limits, and retries are handled automatically.

Implemented as a long-running per-avatar service rather than a cron job, to allow future extension with interactive features (reply handling, DMs) without architectural changes. A daily maintenance window restarts the process to apply updates.

### Feedback loop *(in progress)*

Reach, impressions, engagement, and saves are pulled from the Graph API, stored in Firestore, and fed into the next planning cycle so the LLM can recalibrate topics and formats.

---

## Repository layout

```
.
├── run.py                  # CLI entry point
├── env.py                  # Environment config
└── src/
    ├── db/                 # Firestore abstraction
    ├── mgmt/               # Content planning (LLM)
    ├── mktg/               # Upload bot, Graph API wrapper
    ├── prod/               # Media generation (ComfyUI, Runpod)
    ├── sandbox/            # Docker-isolated avatar sessions
    └── utils/              # Shared types (Avatar, Profile, Credentials)
```

---

<details>
<summary><strong>CLI & Setup</strong></summary>

### CLI

```bash
# Pipeline
python run.py pipeline
python run.py pipeline --schedule "Sat 20:30"
python run.py pipeline --jump-to-step 2   # 1=plan, 2=generate, 3=upload

# Upload bot
python run.py bot start --avatar-id <id>
python run.py bot start --all --detached
python run.py bot list

# Org & avatar management
python run.py agency create --name "MyAgency" --domain "example.com"
python run.py avatar create --theme <theme> --avatar-role <role> --agency-id <id>

# ComfyUI workflow / model management
python run.py comfy install --workflow <name>
python run.py comfy install --model <name>
```

### Prerequisites

- Python 3.10+
- Linux VPS (Hetzner or equivalent)
- Runpod account with GPU access
- Google Firestore project
- One Instagram Business account per avatar with Graph API access

### Environment variables

```env
FIREBASE_DB_CERT_FN = ...
FIREBASE_DB_STORAGE_BUCKET = ...
CIVITAI_API_TOKEN = ...
HF_API_TOKEN = ...
ADVISOR_API_KEY = ...
ADVISOR_BASE_URL = ...
RUNPOD_API_KEY = ...
EMAIL_SERVER_IN = ...
EMAIL_SERVER_OUT = ...
EMAIL_USERNAME = ...
EMAIL_PASSWORD = ...
```

Instagram accounts, access tokens, and LoRA weights are configured manually per avatar; the rest of the avatar profile can be generated through the CLI.

</details>