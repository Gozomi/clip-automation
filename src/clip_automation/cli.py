"""Command-line interface for Clip Automation."""

import asyncio
from pathlib import Path

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from clip_automation.config import get_settings
from clip_automation.destinations import DestinationManager
from clip_automation.models import DestinationPlatform, SourcePlatform
from clip_automation.processing.transcription import transcribe_video
from clip_automation.scheduler.orchestrator import ClipAutomationOrchestrator
from clip_automation.sources import SourceManager
from clip_automation.storage.database import Database

app = typer.Typer(name="clip-auto", help="Clip Automation - Automated stream clip creation and posting")
console = Console()


@app.command()
def init(
    config_path: Path = typer.Option(Path("config/settings.yaml"), help="Path to config file"),
):
    """Initialize configuration and database."""
    settings = get_settings()
    db = Database(settings.storage.database_url)
    db.create_tables()
    console.print("[green]✓[/green] Database initialized")
    console.print(f"[green]✓[/green] Config loaded from {config_path}")
    console.print("\nNext steps:")
    console.print("1. Edit config/settings.yaml with your API credentials")
    console.print("2. Run 'clip-auto validate' to check credentials")
    console.print("3. Run 'clip-auto discover' to find new videos")
    console.print("4. Run 'clip-auto process' to process clips")
    console.print("5. Run 'clip-auto post' to post to platforms")


@app.command()
def validate():
    """Validate all API credentials."""
    settings = get_settings()

    async def _validate():
        # Source validation
        source_manager = SourceManager()
        console.print("\n[bold]Source Platforms:[/bold]")
        for adapter in source_manager.get_enabled_adapters():
            try:
                # Get test identifier (streamers for Twitch/Kick, channels for YouTube)
                source_config = getattr(settings.sources, adapter.platform.value)
                test_identifiers = getattr(source_config, "streamers", getattr(source_config, "channels", []))
                if not test_identifiers:
                    console.print(f"  [yellow]⚠[/yellow] {adapter.platform.value}: no streamers/channels configured")
                    continue
                test_identifier = test_identifiers[0]
                streamer = await adapter.get_streamer(test_identifier)
                status = "[green]✓[/green]" if streamer else "[red]✗[/red]"
                console.print(f"  {status} {adapter.platform.value}: {test_identifier}")
            except Exception as e:
                console.print(f"  [red]✗[/red] {adapter.platform.value}: {e}")
        await source_manager.close()

        # Destination validation
        dest_manager = DestinationManager()
        console.print("\n[bold]Destination Platforms:[/bold]")
        results = await dest_manager.validate_all()
        for platform, valid in results.items():
            status = "[green]✓[/green]" if valid else "[red]✗[/red]"
            console.print(f"  {status} {platform.value}")

    asyncio.run(_validate())


@app.command()
def discover(
    platform: SourcePlatform = typer.Option(None, help="Specific platform to discover (default: all)"),
    streamer: str = typer.Option(None, help="Specific streamer to check"),
):
    """Discover new videos from configured streamers."""
    settings = get_settings()

    async def _discover():
        source_manager = SourceManager()
        db = Database(settings.storage.database_url)

        adapters = [source_manager.get_adapter(platform)] if platform else source_manager.get_enabled_adapters()

        for adapter in adapters:
            if not adapter:
                continue

            config = getattr(settings.sources, adapter.platform.value)
            streamers = [streamer] if streamer else config.streamers

            for s in streamers:
                console.print(f"Checking {adapter.platform.value}/{s}...")
                streamer_obj = await adapter.get_streamer(s)
                if not streamer_obj:
                    console.print("  [red]Streamer not found[/red]")
                    continue

                videos = await adapter.get_recent_videos(streamer_obj, config.lookback_hours, config.min_viewers)
                console.print(f"  Found {len(videos)} new videos")

                session = db.get_session()
                for v in videos:
                    existing = db.get_source_video(session, adapter.platform, v.external_id)
                    if not existing:
                        source_video = adapter.to_source_video(v)
                        db.upsert_source_video(session, source_video)
                        console.print(f"  [green]Added:[/green] {v.title[:60]}")
                session.commit()

        await source_manager.close()
        console.print("[green]Discovery complete[/green]")

    asyncio.run(_discover())


@app.command()
def process(
    video_id: str = typer.Option(None, help="Specific video ID to process"),
    platform: SourcePlatform = typer.Option(None, help="Platform of the video"),
):
    """Process videos: detect clips and render them."""

    async def _process():
        settings = get_settings()
        db = Database(settings.storage.database_url)
        source_manager = SourceManager()

        session = db.get_session()

        if video_id and platform:
            # Process specific video
            video_model = db.get_source_video(session, platform, video_id)
            if not video_model:
                console.print(f"[red]Video not found: {platform.value}/{video_id}[/red]")
                return

            if not video_model.downloaded_path:
                console.print("[red]Video not downloaded[/red]")
                return

            # Detect clips
            console.print(f"Analyzing {video_model.title}...")
            # Would need to reconstruct SourceVideo from model
            # segments = await detect_clips(...)
            console.print("[yellow]Clip detection not fully implemented in CLI[/yellow]")
        else:
            # Process all pending
            console.print("[yellow]Batch processing not implemented in CLI yet[/yellow]")

        session.close()
        await source_manager.close()

    asyncio.run(_process())


@app.command()
def post(
    platform: DestinationPlatform = typer.Option(None, help="Platform to post to (default: all)"),
    limit: int = typer.Option(10, help="Max clips to post"),
):
    """Post processed clips to destination platforms."""
    settings = get_settings()
    db = Database(settings.storage.database_url)
    dest_manager = DestinationManager()

    async def _post():
        platforms = [platform] if platform else list(DestinationPlatform)

        for p in platforms:
            poster = dest_manager.get_poster(p)
            if not poster:
                continue

            session = db.get_session()
            clips = db.get_clips_for_posting(session, p)

            for clip_model in clips[:limit]:
                console.print(f"Posting {clip_model.id[:8]} to {p.value}...")
                # Would need to reconstruct ProcessedClip and post
                console.print("[yellow]Posting not fully implemented in CLI[/yellow]")

            session.close()

    asyncio.run(_post())


@app.command()
def run(
    daemon: bool = typer.Option(False, help="Run as daemon (continuous)"),
):
    """Run the full automation pipeline."""
    orchestrator = ClipAutomationOrchestrator()

    if daemon:
        console.print("[bold]Starting Clip Automation daemon...[/bold]")
        console.print("Press Ctrl+C to stop")

        async def _run():
            try:
                await orchestrator.start()
            except KeyboardInterrupt:
                console.print("\n[yellow]Shutting down...[/yellow]")
                await orchestrator.stop()

        asyncio.run(_run())
    else:
        console.print("[yellow]Single-run mode not implemented yet. Use --daemon for continuous.[/yellow]")


@app.command()
def status():
    """Show system status and statistics."""
    settings = get_settings()
    db = Database(settings.storage.database_url)

    session = db.get_session()
    try:
        from sqlalchemy import func

        from clip_automation.storage.database import (
            ClipCandidateModel,
            PostResultModel,
            ProcessedClipModel,
            SourceVideoModel,
        )

        # Count videos
        video_count = session.query(func.count(SourceVideoModel.id)).scalar()
        clip_count = session.query(func.count(ClipCandidateModel.id)).scalar()
        processed_count = session.query(func.count(ProcessedClipModel.id)).scalar()
        posted_count = session.query(func.count(PostResultModel.id)).filter(PostResultModel.success == True).scalar()

        table = Table(title="Clip Automation Status")
        table.add_column("Metric", style="cyan")
        table.add_column("Count", style="green")

        table.add_row("Source Videos", str(video_count))
        table.add_row("Clip Candidates", str(clip_count))
        table.add_row("Processed Clips", str(processed_count))
        table.add_row("Successfully Posted", str(posted_count))

        console.print(table)

        # Platform breakdown
        platform_table = Table(title="Posts by Platform")
        platform_table.add_column("Platform", style="cyan")
        platform_table.add_column("Successful", style="green")
        platform_table.add_column("Failed", style="red")

        for platform in DestinationPlatform:
            success = session.query(func.count(PostResultModel.id)).filter(
                PostResultModel.platform == platform,
                PostResultModel.success == True
            ).scalar()
            failed = session.query(func.count(PostResultModel.id)).filter(
                PostResultModel.platform == platform,
                PostResultModel.success == False
            ).scalar()
            platform_table.add_row(platform.value, str(success), str(failed))

        console.print(platform_table)

    finally:
        session.close()


@app.command()
def test_download(
    platform: SourcePlatform = typer.Argument(..., help="Platform (twitch, youtube, kick)"),
    video_id: str = typer.Argument(..., help="Video ID to download"),
    output: Path = typer.Option(Path("./test_download.mp4"), help="Output path"),
):
    """Test downloading a single video."""
    settings = get_settings()
    source_manager = SourceManager()

    async def _download():
        adapter = source_manager.get_adapter(platform)
        if not adapter:
            console.print(f"[red]Platform {platform} not enabled[/red]")
            return

        video_meta = await adapter.get_video_metadata(video_id)
        if not video_meta:
            console.print("[red]Video not found[/red]")
            return

        console.print(f"Downloading: {video_meta.title}")
        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}")) as progress:
            task = progress.add_task("Downloading...", total=None)
            path = await adapter.download_video(video_meta, output)
            progress.update(task, completed=True)

        console.print(f"[green]Downloaded to {path}[/green]")
        await source_manager.close()

    asyncio.run(_download())


@app.command()
def test_transcribe(
    video_path: Path = typer.Argument(..., help="Path to video file"),
    model: str = typer.Option("base", help="Whisper model (tiny, base, small, medium, large)"),
):
    """Test transcription on a video file."""

    async def _transcribe():
        console.print(f"Transcribing {video_path} with {model} model...")
        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}")) as progress:
            task = progress.add_task("Transcribing...", total=None)
            transcript = await transcribe_video(video_path, model=model)
            progress.update(task, completed=True)

        console.print(f"Language: {transcript.language}")
        console.print(f"Duration: {transcript.duration:.1f}s")
        console.print(f"Segments: {len(transcript.segments)}")
        console.print("\nFirst 5 segments:")
        for seg in transcript.segments[:5]:
            console.print(f"  [{seg.start:.1f}-{seg.end:.1f}] {seg.text}")

    asyncio.run(_transcribe())


if __name__ == "__main__":
    app()
