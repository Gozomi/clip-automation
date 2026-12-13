# Clip Automation

Automated pipeline for creating short-form clips (TikTok/Reels/Shorts) from popular streamers and posting them to social media.

## Features

- **Multi-platform source support**: Twitch, YouTube, Kick
- **Multi-platform posting**: TikTok, Instagram Reels, YouTube Shorts
- **Smart clip detection**: Engagement-based (chat peaks, viewer spikes, keywords, audio energy)
- **Vertical video processing**: Auto-crop to 9:16, add watermarks, captions, streamer branding
- **Transcription**: Whisper/faster-whisper for captions and keyword detection
- **Scheduling**: Cron-like posting schedules per platform
- **Database tracking**: SQLite/PostgreSQL for job tracking, deduplication, analytics

## Architecture

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Sources   │────▶│  Selection  │────▶│ Processing  │────▶│Destinations │
│ (Twitch,    │     │  (Engagement│     │ (ffmpeg:    │     │ (TikTok,    │
│  YouTube,   │     │   Detection)│     │  crop,      │     │  Instagram, │
│  Kick)      │     │             │     │  captions,  │     │  YouTube)   │
└─────────────┘     └─────────────┘     │  watermark) │     └─────────────┘
                                        └─────────────┘
```

## Quick Start

### 1. Install Dependencies

```bash
# System dependencies (Ubuntu/Debian)
sudo apt update && sudo apt install ffmpeg python3.11-venv

# Or macOS
brew install ffmpeg python@3.11

# Python dependencies
cd clip-automation
python3.11 -m venv venv
source venv/bin/activate
pip install -e ".[dev]"
```

### 2. Configure Credentials

```bash
cp .env.example .env
# Edit .env with your API credentials
```

**Required APIs:**

| Platform | Purpose | Setup |
|----------|---------|-------|
| Twitch | Source VODs/clips | [Dev Console](https://dev.twitch.tv/console/apps) |
| YouTube | Source videos + Shorts posting | [Cloud Console](https://console.cloud.google.com/apis/credentials) |
| TikTok | Posting | [TikTok Developers](https://developers.tiktok.com/) |
| Instagram | Reels posting | [Meta for Developers](https://developers.facebook.com/) |

### 3. Initialize Database

```bash
clip-auto init
```

### 4. Validate Setup

```bash
clip-auto validate
```

### 5. Discover Content

```bash
clip-auto discover
```

### 6. Run Automation

```bash
# Continuous daemon mode
clip-auto run --daemon

# Or run individual steps
clip-auto discover
clip-auto process
clip-auto post
```

## Configuration

Edit `config/settings.yaml` to customize:

- **Streamers to monitor** (per platform)
- **Clip detection sensitivity** (keywords, thresholds)
- **Video output format** (resolution, quality, branding)
- **Posting schedules** (cron expressions per platform)
- **Hashtags and caption templates**

## Clip Detection Methods

1. **Chat Peaks** (Twitch): Detects message rate spikes in chat replay
2. **Viewer Spikes**: Concurrent viewer count anomalies
3. **Keywords**: Trigger words in transcript/chat ("insane", "clip it", "wtf")
4. **Audio Energy**: Loudness/excitement detection via ffmpeg
5. **Sentiment Shifts**: Emotional transitions (requires transcript)

## Video Processing Pipeline

1. **Download** source video (yt-dlp, best quality)
2. **Analyze** for engagement segments
3. **Crop** to 9:16 vertical (smart center crop)
4. **Scale** to 1080x1920 (Shorts/Reels/TikTok standard)
5. **Overlay**: Watermark, streamer name, platform logo
6. **Captions**: Burned-in subtitles from Whisper transcription
7. **Encode**: H.264, CRF 22, fast preset, AAC audio

## Deployment

### Docker

```dockerfile
FROM python:3.11-slim
RUN apt-get update && apt-get install -y ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml .
RUN pip install -e .
COPY . .
CMD ["clip-auto", "run", "--daemon"]
```

### Systemd Service

```ini
# /etc/systemd/system/clip-automation.service
[Unit]
Description=Clip Automation
After=network.target

[Service]
Type=simple
User=youruser
WorkingDirectory=/home/youruser/clip-automation
Environment=PATH=/home/youruser/clip-automation/venv/bin
ExecStart=/home/youruser/clip-automation/venv/bin/clip-auto run --daemon
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

## Legal & Ethics

⚠️ **Important**: This tool automates content creation from **other creators' streams**. You **must**:

1. **Obtain permission** from streamers before clipping their content
2. **Follow platform ToS** (Twitch, YouTube, TikTok, Instagram all have clip policies)
3. **Respect DMCA** - don't clip copyrighted music, movies, etc.
4. **Add value** - transformative content (commentary, editing, curation) is safer than raw reuploads
5. **Credit creators** - always include streamer name and link to original

Many streamers allow clipping with attribution. Some have official clip programs. Check each creator's policy.

## Project Structure

```
clip-automation/
├── config/
│   └── settings.yaml          # Main configuration
├── src/clip_automation/
│   ├── cli.py                 # CLI entry point
│   ├── config.py              # Settings management
│   ├── models.py              # Data models
│   ├── sources/               # Source platform adapters
│   │   ├── base.py
│   │   ├── twitch.py
│   │   ├── youtube.py
│   │   └── kick.py
│   ├── selection/
│   │   └── engine.py          # Clip detection logic
│   ├── processing/
│   │   ├── video.py           # ffmpeg video processing
│   │   └── transcription.py   # Whisper transcription
│   ├── destinations/          # Posting adapters
│   │   ├── base.py
│   │   ├── tiktok.py
│   │   ├── instagram.py
│   │   └── youtube.py
│   ├── scheduler/
│   │   └── orchestrator.py    # Main pipeline coordinator
│   └── storage/
│       └── database.py        # SQLAlchemy models/operations
├── tests/
├── pyproject.toml
├── .env.example
└── README.md
```

## Extending

### Add New Source Platform

1. Create `src/clip_automation/sources/newplatform.py` extending `SourceAdapter`
2. Register in `sources/__init__.py`
3. Add config section in `settings.yaml`

### Add New Destination

1. Create `src/clip_automation/destinations/newplatform.py` extending `DestinationPoster`
2. Register in `destinations/__init__.py`
3. Add config section in `settings.yaml`

### Custom Clip Detection

Extend `BaseAnalyzer` in `selection/engine.py` and add to `CompositeAnalyzer`.

## Troubleshooting

**ffmpeg not found**: Install ffmpeg (`apt install ffmpeg` / `brew install ffmpeg`)

**yt-dlp errors**: Update yt-dlp (`pip install -U yt-dlp`)

**Twitch API 401**: Check client ID/secret, token may be expired

**TikTok upload fails**: Video must be < 10min, < 2GB, 9:16 aspect ratio

**Instagram API errors**: Need Instagram Business account, not personal

**Whisper slow**: Use `faster-whisper` (default) with GPU for speed

## License

MIT License - See LICENSE file for details.

## Disclaimer

This software is for educational and authorized use only. Users are responsible for complying with all platform Terms of Service, copyright laws, and creator permissions. The authors are not liable for any misuse.