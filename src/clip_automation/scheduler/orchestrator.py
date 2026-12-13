"""Main orchestrator - coordinates the entire clip automation pipeline."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import croniter

from clip_automation.config import get_settings
from clip_automation.destinations import DestinationManager
from clip_automation.models import (
    ClipCandidate,
    DestinationPlatform,
    JobStatus,
    ProcessingJob,
    SourcePlatform,
    VideoQuality,
)
from clip_automation.processing.transcription import transcribe_video, TranscriptSegment
from clip_automation.processing.video import process_clip_candidate
from clip_automation.selection.engine import detect_clips
from clip_automation.sources import SourceManager
from clip_automation.storage.database import Database


class ClipAutomationOrchestrator:
    """Main orchestrator for the clip automation pipeline."""

    def __init__(self):
        self.settings = get_settings()
        self.db = Database(self.settings.storage.database_url)
        self.db.create_tables()
        self.source_manager = SourceManager()
        self.destination_manager = DestinationManager()
        self._running = False
        self._tasks: list[asyncio.Task] = []

    async def start(self):
        """Start the automation scheduler."""
        self._running = True
        print("[Orchestrator] Starting all loops...")
        self._tasks = [
            asyncio.create_task(self._discovery_loop()),
            asyncio.create_task(self._processing_loop()),
            asyncio.create_task(self._posting_loop()),
            asyncio.create_task(self._cleanup_loop()),
        ]
        print(f"[Orchestrator] Created {len(self._tasks)} tasks")
        results = await asyncio.gather(*self._tasks, return_exceptions=True)
        print(f"[Orchestrator] Gather completed with results: {results}")

    async def stop(self):
        """Stop the automation scheduler."""
        self._running = False
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.source_manager.close()

    async def _discovery_loop(self):
        """Periodically discover new videos from source platforms."""
        interval = self.settings.scheduler.check_interval_minutes * 60
        print(f"[Discovery] Starting loop (interval: {interval}s)")
        while self._running:
            try:
                print("[Discovery] Running discovery...")
                await self._discover_new_videos()
                print("[Discovery] Discovery complete")
            except Exception as e:
                print(f"[Discovery] Error: {e}")
            await asyncio.sleep(interval)

    async def _discover_new_videos(self):
        """Discover and queue new videos from all enabled sources."""
        import random

        async def _run_with_retry():
            max_retries = 3
            for attempt in range(max_retries):
                session = self.db.get_session()
                try:
                    for adapter in self.source_manager.get_enabled_adapters():
                        config = getattr(self.settings.sources, adapter.platform.value)
                        for streamer_identifier in config.streamers:
                            # Get or create streamer
                            streamer = await adapter.get_streamer(streamer_identifier)
                            if not streamer:
                                print(f"Streamer not found: {streamer_identifier} on {adapter.platform}")
                                continue

                            # Get recent videos
                            videos = await adapter.get_recent_videos(
                                streamer,
                                config.lookback_hours,
                                config.min_viewers if hasattr(config, 'min_viewers') else 0
                            )

                            for video_meta in videos:
                                # Check if video exists in DB
                                existing = self.db.get_source_video(session, adapter.platform, video_meta.external_id)

                                if existing:
                                    # Video exists - check if it has a processing job
                                    from clip_automation.storage.database import ProcessingJobModel
                                    from clip_automation.models import JobStatus
                                    existing_job = session.query(ProcessingJobModel).filter(
                                        ProcessingJobModel.source_video_id == existing.id
                                    ).first()

                                    if not existing_job:
                                        # No job exists - create one for processing
                                        from clip_automation.models import ProcessingJob
                                        source_video = adapter.to_source_video(video_meta)
                                        source_video.id = existing.id  # Keep existing ID
                                        job = ProcessingJob(
                                            source_video=source_video,
                                            status=JobStatus.PENDING,
                                            current_stage="discovered",
                                        )
                                        self.db.create_job(session, job)
                                        print(f"Created job for existing video: {video_meta.title[:50]}")
                                    continue

                                # Create source video record
                                source_video = adapter.to_source_video(video_meta)
                                self.db.upsert_source_video(session, source_video)

                                # Create processing job
                                job = ProcessingJob(
                                    source_video=source_video,
                                    status=JobStatus.PENDING,
                                    current_stage="discovered",
                                )
                                self.db.create_job(session, job)
                                print(f"Discovered new video: {video_meta.title[:50]}")

                    session.commit()
                    return  # Success
                except Exception as e:
                    session.rollback()
                    if "database is locked" in str(e) and attempt < max_retries - 1:
                        wait_time = (2 ** attempt) + random.uniform(0, 1)
                        print(f"[Discovery] Database locked, retrying in {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})")
                        await asyncio.sleep(wait_time)
                    else:
                        raise
                finally:
                    session.close()

        await _run_with_retry()

    async def _processing_loop(self):
        """Process pending jobs: download, detect clips, process."""
        max_concurrent = self.settings.scheduler.max_concurrent_jobs
        semaphore = asyncio.Semaphore(max_concurrent)
        print(f"[Processing] Starting loop (max_concurrent: {max_concurrent})")

        async def _check_and_schedule():
            import random
            max_retries = 3
            for attempt in range(max_retries):
                session = self.db.get_session()
                try:
                    # 1. Process pending clips (already detected, need video processing)
                    pending_clips = self.db.get_pending_clips(session, limit=max_concurrent * 2)
                    if pending_clips:
                        print(f"[Processing] Found {len(pending_clips)} pending clips to process")
                    for clip_model in pending_clips:
                        asyncio.create_task(self._process_clip_with_semaphore(semaphore, clip_model.id))

                    # 2. Handle videos that need download + clip detection
                    # Get jobs that are in "discovered" stage (need download + detection)
                    from clip_automation.storage.database import ProcessingJobModel
                    from clip_automation.models import JobStatus

                    discovery_jobs = session.query(ProcessingJobModel).filter(
                        ProcessingJobModel.status == JobStatus.PENDING,
                        ProcessingJobModel.current_stage == "discovered"
                    ).limit(max_concurrent).all()

                    if discovery_jobs:
                        print(f"[Processing] Found {len(discovery_jobs)} jobs for download/detection")
                    for job_model in discovery_jobs:
                        asyncio.create_task(self._download_and_detect_clips(semaphore, job_model.id))

                    return  # Success
                except Exception as e:
                    session.rollback()
                    if "database is locked" in str(e) and attempt < max_retries - 1:
                        wait_time = (2 ** attempt) + random.uniform(0, 1)
                        print(f"[Processing] Database locked, retrying in {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})")
                        await asyncio.sleep(wait_time)
                    else:
                        raise
                finally:
                    session.close()

        while self._running:
            try:
                await _check_and_schedule()
            except Exception as e:
                print(f"[Processing] Error: {e}")
            await asyncio.sleep(30)  # Check every 30 seconds

    async def _process_clip_with_semaphore(self, semaphore: asyncio.Semaphore, clip_id: str):
        """Process a single clip with concurrency control."""
        async with semaphore:
            await self._process_clip(clip_id)

    async def _process_clip(self, clip_id: str):
        """Full processing pipeline for a clip candidate."""
        session = self.db.get_session()
        try:
            # Get clip candidate
            stmt = session.query(ClipCandidateModel).filter(ClipCandidateModel.id == clip_id)
            clip_model = session.execute(stmt).scalar_one_or_none()
            if not clip_model:
                return

            # Update status
            self.db.update_clip_status(session, clip_id, JobStatus.PROCESSING)
            session.commit()

            # Get source video
            source_video_model = session.get(SourceVideoModel, clip_model.source_video_id)
            if not source_video_model or not source_video_model.downloaded_path:
                self.db.update_clip_status(session, clip_id, JobStatus.FAILED, "Source video not downloaded")
                session.commit()
                return

            source_path = Path(source_video_model.downloaded_path)
            if not source_path.exists():
                self.db.update_clip_status(session, clip_id, JobStatus.FAILED, "Source file missing")
                session.commit()
                return

            # Reconstruct clip candidate
            candidate = ClipCandidate(
                id=clip_model.id,
                source_video_id=clip_model.source_video_id,
                start_seconds=clip_model.start_seconds,
                end_seconds=clip_model.end_seconds,
                title=clip_model.title,
                description=clip_model.description,
                engagement_score=clip_model.engagement_score,
                game_category=clip_model.game_category,
                streamer_name=clip_model.streamer_name,
                tags=clip_model.tags,
            )

            # Process video
            try:
                # If captions enabled, transcribe the clip segment for caption burning
                transcript_segments = None
                if self.settings.processing.captions.enabled:
                    transcript_segments = await self._transcribe_clip_segment(
                        source_path,
                        candidate.start_seconds,
                        candidate.duration
                    )

                processed = await process_clip_candidate(candidate, source_path, transcript_segments)

                # Save processed clip
                self.db.create_processed_clip(session, processed)

                # Update clip status
                self.db.update_clip_status(session, clip_id, JobStatus.PROCESSED)
                session.commit()

            except Exception as e:
                self.db.update_clip_status(session, clip_id, JobStatus.FAILED, str(e))
                session.commit()

        finally:
            session.close()

    async def _download_and_detect_clips(self, semaphore: asyncio.Semaphore, job_id: str):
        """Download video and detect clips for a discovery job."""
        async with semaphore:
            session = self.db.get_session()
            try:
                # Get job
                from clip_automation.storage.database import ProcessingJobModel, SourceVideoModel
                from clip_automation.models import JobStatus

                job_model = session.get(ProcessingJobModel, job_id)
                if not job_model or not job_model.source_video_id:
                    return

                # Update job status
                job_model.status = JobStatus.DOWNLOADING
                job_model.current_stage = "downloading"
                job_model.started_at = datetime.now(timezone.utc)
                session.commit()

                # Get source video
                source_video_model = session.get(SourceVideoModel, job_model.source_video_id)
                if not source_video_model:
                    job_model.status = JobStatus.FAILED
                    job_model.error_message = "Source video not found"
                    session.commit()
                    return

                # Get adapter for this platform
                adapter = self.source_manager.get_adapter(source_video_model.platform)
                if not adapter:
                    job_model.status = JobStatus.FAILED
                    job_model.error_message = f"No adapter for platform {source_video_model.platform}"
                    session.commit()
                    return

                # Download video
                storage_path = Path(self.settings.storage.local_storage_path)
                video_path = storage_path / f"{source_video_model.id}.mp4"

                # Get video metadata for download
                video_meta = await adapter.get_video_metadata(source_video_model.external_id)
                if not video_meta:
                    job_model.status = JobStatus.FAILED
                    job_model.error_message = "Failed to get video metadata"
                    session.commit()
                    return

                # Get download quality from config
                platform_config = getattr(self.settings.sources, adapter.platform.value)
                download_quality_str = getattr(platform_config, 'download_quality', 'HD_720P')
                download_quality = VideoQuality[download_quality_str]

                await adapter.download_video(video_meta, video_path, quality=download_quality)

                # Update source video with downloaded path
                source_video_model.downloaded_path = str(video_path)
                job_model.status = JobStatus.DOWNLOADED
                job_model.current_stage = "analyzing"
                session.commit()

                # Reconstruct SourceVideo for detection
                from clip_automation.models import SourceVideo, Streamer
                streamer = None
                if source_video_model.streamer:
                    streamer = Streamer(
                        platform=source_video_model.platform,
                        identifier=source_video_model.streamer.identifier,
                        display_name=source_video_model.streamer.display_name,
                        avatar_url=source_video_model.streamer.avatar_url,
                        profile_url=source_video_model.streamer.profile_url,
                        metadata=source_video_model.streamer.metadata,
                    )

                source_video = SourceVideo(
                    id=source_video_model.id,
                    platform=source_video_model.platform,
                    streamer=streamer,
                    external_id=source_video_model.external_id,
                    title=source_video_model.title,
                    description=source_video_model.description,
                    url=source_video_model.url,
                    thumbnail_url=source_video_model.thumbnail_url,
                    duration_seconds=source_video_model.duration_seconds,
                    view_count=source_video_model.view_count,
                    peak_viewers=source_video_model.peak_viewers,
                    average_viewers=source_video_model.average_viewers,
                    game_category=source_video_model.game_category,
                    tags=source_video_model.tags,
                    started_at=source_video_model.started_at,
                    published_at=source_video_model.published_at,
                    downloaded_path=video_path,
                    download_quality=source_video_model.download_quality,
                    metadata=source_video_model.metadata,
                )

                # Detect clips
                segments = await detect_clips(source_video, video_path)

                # Create clip candidates
                from clip_automation.models import ClipCandidate
                clip_count = 0
                for segment in segments:
                    candidate = ClipCandidate(
                        source_video_id=source_video.id,
                        start_seconds=segment.start_seconds,
                        end_seconds=segment.end_seconds,
                        title=f"{streamer.display_name if streamer else 'Streamer'}: {segment.triggers[0] if segment.triggers else 'Highlight'}",
                        description=f"Auto-detected clip from {streamer.display_name if streamer else 'streamer'}'s stream",
                        engagement_score=segment.score,
                        game_category=source_video.game_category,
                        streamer_name=streamer.display_name if streamer else "",
                        tags=segment.triggers,
                        status=JobStatus.PENDING,
                    )
                    self.db.create_clip_candidate(session, candidate)
                    clip_count += 1

                # Update job
                job_model.status = JobStatus.CLIPS_DETECTED
                job_model.current_stage = "clips_detected"
                job_model.completed_at = datetime.now(timezone.utc)
                session.commit()

                print(f"Job {job_id}: Detected {clip_count} clips from {source_video.title}")

            except Exception as e:
                print(f"Download/detect failed for job {job_id}: {e}")
                try:
                    job_model = session.get(ProcessingJobModel, job_id)
                    if job_model:
                        job_model.status = JobStatus.FAILED
                        job_model.error_message = str(e)
                        session.commit()
                except Exception:
                    pass
            finally:
                session.close()

    async def _transcribe_clip_segment(
        self,
        source_path: Path,
        start_seconds: float,
        duration: float
    ) -> list[TranscriptSegment] | None:
        """Transcribe a specific segment of the source video for captions."""
        import tempfile
        import subprocess

        # Extract just the clip segment as audio for transcription
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            audio_path = Path(f.name)

        try:
            # Extract audio for the clip segment only
            cmd = [
                "ffmpeg", "-y",
                "-ss", str(start_seconds),
                "-t", str(duration),
                "-i", str(source_path),
                "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
                str(audio_path),
            ]
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            await proc.communicate()

            if proc.returncode != 0 or not audio_path.exists():
                return None

            # Transcribe the clip audio
            # Use the model/language from config
            captions_config = self.settings.processing.captions
            transcript = await transcribe_video(
                audio_path,
                model=captions_config.model,
                language=captions_config.language,
                use_faster=True
            )

            return transcript.segments

        except Exception as e:
            print(f"Transcription failed: {e}")
            return None
        finally:
            if audio_path.exists():
                audio_path.unlink()

    def _should_post_now(self, platform: DestinationPlatform) -> bool:
        """Check if it's time to post based on cron schedule."""
        config = getattr(self.settings.destinations, platform.value, None)
        if not config or not config.enabled or not getattr(config, 'schedule', None):
            return True  # Post immediately if no schedule

        try:
            cron = croniter.croniter(config.schedule, datetime.now(timezone.utc))
            next_run = cron.get_next(datetime)
            # If next run is within 1 minute, it's time to post
            return (next_run - datetime.now(timezone.utc)).total_seconds() <= 60
        except Exception:
            return True

    async def _posting_loop(self):
        """Post processed clips to destination platforms on schedule."""
        while self._running:
            session = self.db.get_session()
            try:
                for platform in DestinationPlatform:
                    if not self._should_post_now(platform):
                        continue

                    poster = self.destination_manager.get_poster(platform)
                    if not poster:
                        continue

                    clips = self.db.get_clips_for_posting(session, platform)
                    for clip_model in clips[:5]:  # Limit per cycle
                        await self._post_clip(clip_model, poster, platform)

            finally:
                session.close()

            # Check every minute
            await asyncio.sleep(60)

    async def _post_clip(self, clip_model: ClipCandidateModel, poster: DestinationPoster, platform: DestinationPlatform):
        """Post a single clip to a platform."""
        session = self.db.get_session()
        try:
            # Get processed clip
            processed_model = session.get(ProcessedClipModel, clip_model.id)
            if not processed_model:
                return

            processed = ProcessedClip(
                clip_candidate_id=clip_model.id,
                file_path=Path(processed_model.file_path),
                file_size_bytes=processed_model.file_size_bytes,
                duration_seconds=processed_model.duration_seconds,
                width=processed_model.width,
                height=processed_model.height,
                fps=processed_model.fps,
                codec=processed_model.codec,
                has_captions=processed_model.has_captions,
                has_watermark=processed_model.has_watermark,
                thumbnail_path=Path(processed_model.thumbnail_path) if processed_model.thumbnail_path else None,
            )

            # Build post config
            post_config = poster.build_post_config(processed, {
                "title": clip_model.title,
                "description": clip_model.description,
                "streamer": clip_model.streamer_name,
                "game": clip_model.game_category,
            })

            # Post
            result = await poster.post(processed, post_config)

            # Save result
            self.db.create_post_result(session, result)
            session.commit()

            # Update clip status if all platforms posted
            # (Check if posted to all enabled platforms)

        finally:
            session.close()

    async def _cleanup_loop(self):
        """Clean up old files and database records."""
        retention_days = self.settings.storage.retention_days
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)

        while self._running:
            session = self.db.get_session()
            try:
                # Delete old processed files
                # (Would implement file cleanup here)

                # Delete old job records
                # session.query(ProcessingJobModel).filter(
                #     ProcessingJobModel.created_at < cutoff
                # ).delete()

                session.commit()
            finally:
                session.close()

            await asyncio.sleep(3600)  # Hourly

    # --- Manual trigger methods ---
    async def process_streamer_now(self, platform: SourcePlatform, identifier: str) -> ProcessingJob:
        """Manually trigger processing for a streamer's latest content."""
        adapter = self.source_manager.get_adapter(platform)
        if not adapter:
            raise ValueError(f"Platform {platform} not enabled")

        streamer = await adapter.get_streamer(identifier)
        if not streamer:
            raise ValueError(f"Streamer {identifier} not found")

        # Use config values for lookback and min_viewers
        config = getattr(self.settings.sources, platform.value)
        lookback_hours = config.lookback_hours
        min_viewers = getattr(config, 'min_viewers', 0)

        videos = await adapter.get_recent_videos(streamer, lookback_hours, min_viewers)
        if not videos:
            raise ValueError("No recent videos found")

        # Process first video
        video_meta = videos[0]
        session = self.db.get_session()
        try:
            source_video = adapter.to_source_video(video_meta)
            self.db.upsert_source_video(session, source_video)

            # Download video
            storage_path = Path(self.settings.storage.local_storage_path)
            video_path = storage_path / f"{source_video.id}.mp4"
            await adapter.download_video(video_meta, video_path)

            source_video.downloaded_path = video_path
            self.db.upsert_source_video(session, source_video)

            # Detect clips
            segments = await detect_clips(source_video, video_path)

            # Create clip candidates
            for segment in segments:
                candidate = ClipCandidate(
                    source_video_id=source_video.id,
                    start_seconds=segment.start_seconds,
                    end_seconds=segment.end_seconds,
                    title=f"{streamer.display_name}: {segment.triggers[0] if segment.triggers else 'Highlight'}",
                    description=f"Auto-detected clip from {streamer.display_name}'s stream",
                    engagement_score=segment.score,
                    game_category=source_video.game_category,
                    streamer_name=streamer.display_name,
                    tags=segment.triggers,
                    status=JobStatus.PENDING,
                )
                self.db.create_clip_candidate(session, candidate)

            # Create job
            job = ProcessingJob(
                source_video=source_video,
                status=JobStatus.CLIPS_DETECTED,
                current_stage="clips_detected",
            )
            self.db.create_job(session, job)

            session.commit()
            return job
        finally:
            session.close()


# Import for type hints
from clip_automation.storage.database import (
    ClipCandidateModel,
    ProcessedClipModel,
    SourceVideoModel,
)
