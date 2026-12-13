"""Database models and operations using SQLAlchemy."""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    create_engine,
    select,
    text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.sqlite import JSON as SQLiteJSON
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

from clip_automation.models import (
    ClipCandidate,
    DestinationPlatform,
    JobStatus,
    PostResult,
    ProcessedClip,
    ProcessingJob,
    SourcePlatform,
    SourceVideo,
    Streamer,
    VideoQuality,
)


class Base(DeclarativeBase):
    pass


class StreamerModel(Base):
    __tablename__ = "streamers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    platform: Mapped[str] = mapped_column(SQLEnum(SourcePlatform), index=True)
    identifier: Mapped[str] = mapped_column(String(255), index=True)
    display_name: Mapped[str] = mapped_column(String(255))
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    profile_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    metadata: Mapped[dict] = mapped_column(SQLiteJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc), onupdate=datetime.now(timezone.utc))

    __table_args__ = (
        Index("ix_streamers_platform_identifier", "platform", "identifier", unique=True),
    )


class SourceVideoModel(Base):
    __tablename__ = "source_videos"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    platform: Mapped[str] = mapped_column(SQLEnum(SourcePlatform), index=True)
    streamer_id: Mapped[str] = mapped_column(String(36), ForeignKey("streamers.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(255), index=True)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(500))
    thumbnail_url: Mapped[str] = mapped_column(String(500), default="")
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    view_count: Mapped[int] = mapped_column(Integer, default=0)
    peak_viewers: Mapped[int] = mapped_column(Integer, default=0)
    average_viewers: Mapped[int] = mapped_column(Integer, default=0)
    game_category: Mapped[str] = mapped_column(String(255), default="", index=True)
    tags: Mapped[list] = mapped_column(SQLiteJSON, default=list)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    downloaded_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    download_quality: Mapped[str] = mapped_column(SQLEnum(VideoQuality), default=VideoQuality.SOURCE)
    metadata: Mapped[dict] = mapped_column(SQLiteJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc), onupdate=datetime.now(timezone.utc))

    streamer: Mapped[StreamerModel] = relationship("StreamerModel", backref="videos")

    __table_args__ = (
        Index("ix_source_videos_platform_external", "platform", "external_id", unique=True),
    )


class ClipCandidateModel(Base):
    __tablename__ = "clip_candidates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_video_id: Mapped[str] = mapped_column(String(36), ForeignKey("source_videos.id"), index=True)
    start_seconds: Mapped[float] = mapped_column(Float)
    end_seconds: Mapped[float] = mapped_column(Float)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    engagement_score: Mapped[float] = mapped_column(Float, index=True)
    game_category: Mapped[str] = mapped_column(String(255), default="", index=True)
    streamer_name: Mapped[str] = mapped_column(String(255), index=True)
    tags: Mapped[list] = mapped_column(SQLiteJSON, default=list)
    status: Mapped[str] = mapped_column(SQLEnum(JobStatus), default=JobStatus.PENDING, index=True)
    processed_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata: Mapped[dict] = mapped_column(SQLiteJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc), onupdate=datetime.now(timezone.utc))

    source_video: Mapped[SourceVideoModel] = relationship("SourceVideoModel", backref="clips")


class ProcessedClipModel(Base):
    __tablename__ = "processed_clips"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clip_candidate_id: Mapped[str] = mapped_column(String(36), ForeignKey("clip_candidates.id"), index=True, unique=True)
    file_path: Mapped[str] = mapped_column(String(500))
    file_size_bytes: Mapped[int] = mapped_column(Integer)
    duration_seconds: Mapped[float] = mapped_column(Float)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    fps: Mapped[int] = mapped_column(Integer)
    codec: Mapped[str] = mapped_column(String(50))
    has_captions: Mapped[bool] = mapped_column(Boolean, default=False)
    has_watermark: Mapped[bool] = mapped_column(Boolean, default=False)
    thumbnail_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    metadata: Mapped[dict] = mapped_column(SQLiteJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc))

    clip_candidate: Mapped[ClipCandidateModel] = relationship("ClipCandidateModel", backref="processed_clip")


class PostResultModel(Base):
    __tablename__ = "post_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clip_candidate_id: Mapped[str] = mapped_column(String(36), ForeignKey("clip_candidates.id"), index=True)
    platform: Mapped[str] = mapped_column(SQLEnum(DestinationPlatform), index=True)
    success: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    metadata: Mapped[dict] = mapped_column(SQLiteJSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc))

    clip_candidate: Mapped[ClipCandidateModel] = relationship("ClipCandidateModel", backref="post_results")


class ProcessingJobModel(Base):
    __tablename__ = "processing_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_video_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("source_videos.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(SQLEnum(JobStatus), default=JobStatus.PENDING, index=True)
    current_stage: Mapped[str] = mapped_column(String(100), default="")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(timezone.utc), onupdate=datetime.now(timezone.utc))

    source_video: Mapped[SourceVideoModel | None] = relationship("SourceVideoModel", backref="jobs")


class Database:
    """Database connection and session management."""

    def __init__(self, database_url: str):
        connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
        self.engine = create_engine(
            database_url,
            connect_args=connect_args,
            pool_pre_ping=True,
        )
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)

        # Enable WAL mode for SQLite to allow concurrent reads/writes (run once)
        if database_url.startswith("sqlite"):
            self._enable_wal_mode()

    def _enable_wal_mode(self):
        """Enable WAL mode for SQLite. Runs once per database file."""
        import os
        wal_file = self.engine.url.database.replace('.db', '-wal')
        if not os.path.exists(wal_file):
            try:
                with self.engine.connect() as conn:
                    conn.execute(text("PRAGMA journal_mode=WAL;"))
                    conn.execute(text("PRAGMA busy_timeout=5000;"))
                    conn.commit()
            except Exception as e:
                print(f"Warning: Could not enable WAL mode: {e}")

    def create_tables(self):
        Base.metadata.create_all(self.engine)

    def drop_tables(self):
        Base.metadata.drop_all(self.engine)

    def get_session(self) -> Session:
        return self.SessionLocal()

    # --- Streamer operations ---
    def upsert_streamer(self, session: Session, streamer: Streamer) -> StreamerModel:
        stmt = select(StreamerModel).where(
            StreamerModel.platform == streamer.platform,
            StreamerModel.identifier == streamer.identifier
        )
        model = session.execute(stmt).scalar_one_or_none()
        if model:
            model.display_name = streamer.display_name
            model.avatar_url = streamer.avatar_url
            model.profile_url = streamer.profile_url
            model.metadata = streamer.metadata
            model.updated_at = datetime.now(timezone.utc)()
        else:
            model = StreamerModel(
                id=streamer.unique_key,
                platform=streamer.platform,
                identifier=streamer.identifier,
                display_name=streamer.display_name,
                avatar_url=streamer.avatar_url,
                profile_url=streamer.profile_url,
                metadata=streamer.metadata,
            )
            session.add(model)
        session.flush()
        return model

    def get_streamer(self, session: Session, platform: SourcePlatform, identifier: str) -> StreamerModel | None:
        stmt = select(StreamerModel).where(
            StreamerModel.platform == platform,
            StreamerModel.identifier == identifier
        )
        return session.execute(stmt).scalar_one_or_none()

    # --- Source Video operations ---
    def upsert_source_video(self, session: Session, video: SourceVideo) -> SourceVideoModel:
        stmt = select(SourceVideoModel).where(
            SourceVideoModel.platform == video.platform,
            SourceVideoModel.external_id == video.external_id
        )
        model = session.execute(stmt).scalar_one_or_none()
        streamer_model = None
        if video.streamer:
            streamer_model = self.upsert_streamer(session, video.streamer)

        if model:
            model.title = video.title
            model.description = video.description
            model.url = video.url
            model.thumbnail_url = video.thumbnail_url
            model.duration_seconds = video.duration_seconds
            model.view_count = video.view_count
            model.peak_viewers = video.peak_viewers
            model.average_viewers = video.average_viewers
            model.game_category = video.game_category
            model.tags = video.tags
            model.started_at = video.started_at
            model.published_at = video.published_at
            model.downloaded_path = str(video.downloaded_path) if video.downloaded_path else None
            model.download_quality = video.download_quality
            model.metadata = video.metadata
            model.updated_at = datetime.now(timezone.utc)()
            if streamer_model:
                model.streamer_id = streamer_model.id
        else:
            model = SourceVideoModel(
                id=video.id,
                platform=video.platform,
                streamer_id=streamer_model.id if streamer_model else None,
                external_id=video.external_id,
                title=video.title,
                description=video.description,
                url=video.url,
                thumbnail_url=video.thumbnail_url,
                duration_seconds=video.duration_seconds,
                view_count=video.view_count,
                peak_viewers=video.peak_viewers,
                average_viewers=video.average_viewers,
                game_category=video.game_category,
                tags=video.tags,
                started_at=video.started_at,
                published_at=video.published_at,
                downloaded_path=str(video.downloaded_path) if video.downloaded_path else None,
                download_quality=video.download_quality,
                metadata=video.metadata,
            )
            session.add(model)
        session.flush()
        return model

    def get_source_video(self, session: Session, platform: SourcePlatform, external_id: str) -> SourceVideoModel | None:
        stmt = select(SourceVideoModel).where(
            SourceVideoModel.platform == platform,
            SourceVideoModel.external_id == external_id
        )
        return session.execute(stmt).scalar_one_or_none()

    def get_unprocessed_videos(self, session: Session, limit: int = 50) -> list[SourceVideoModel]:
        """Get videos that haven't been fully processed."""
        stmt = (
            select(SourceVideoModel)
            .where(SourceVideoModel.downloaded_path.isnot(None))
            .order_by(SourceVideoModel.started_at.desc())
            .limit(limit)
        )
        return list(session.execute(stmt).scalars().all())

    # --- Clip Candidate operations ---
    def create_clip_candidate(self, session: Session, clip: ClipCandidate) -> ClipCandidateModel:
        model = ClipCandidateModel(
            id=clip.id,
            source_video_id=clip.source_video_id,
            start_seconds=clip.start_seconds,
            end_seconds=clip.end_seconds,
            title=clip.title,
            description=clip.description,
            engagement_score=clip.engagement_score,
            game_category=clip.game_category,
            streamer_name=clip.streamer_name,
            tags=clip.tags,
            status=clip.status,
            processed_path=str(clip.processed_path) if clip.processed_path else None,
            error_message=clip.error_message,
            metadata=clip.metadata,
        )
        session.add(model)
        session.flush()
        return model

    def update_clip_status(self, session: Session, clip_id: str, status: JobStatus, error: str | None = None):
        stmt = select(ClipCandidateModel).where(ClipCandidateModel.id == clip_id)
        model = session.execute(stmt).scalar_one_or_none()
        if model:
            model.status = status
            model.error_message = error
            model.updated_at = datetime.now(timezone.utc)()
            session.flush()

    def get_pending_clips(self, session: Session, limit: int = 20) -> list[ClipCandidateModel]:
        stmt = (
            select(ClipCandidateModel)
            .where(ClipCandidateModel.status == JobStatus.PENDING)
            .order_by(ClipCandidateModel.engagement_score.desc())
            .limit(limit)
        )
        return list(session.execute(stmt).scalars().all())

    def get_clips_for_posting(self, session: Session, platform: DestinationPlatform) -> list[ClipCandidateModel]:
        """Get processed clips that haven't been posted to a platform."""
        # Subquery for clips already posted to this platform
        posted_subq = select(PostResultModel.clip_candidate_id).where(
            PostResultModel.platform == platform,
            PostResultModel.success == True
        )
        stmt = (
            select(ClipCandidateModel)
            .join(ProcessedClipModel, ClipCandidateModel.id == ProcessedClipModel.clip_candidate_id)
            .where(
                ClipCandidateModel.id.not_in(posted_subq),
                ClipCandidateModel.status == JobStatus.PROCESSED,
            )
            .order_by(ClipCandidateModel.engagement_score.desc())
        )
        return list(session.execute(stmt).scalars().all())

    # --- Processed Clip operations ---
    def create_processed_clip(self, session: Session, clip: ProcessedClip) -> ProcessedClipModel:
        model = ProcessedClipModel(
            id=clip.id,
            clip_candidate_id=clip.clip_candidate_id,
            file_path=str(clip.file_path),
            file_size_bytes=clip.file_size_bytes,
            duration_seconds=clip.duration_seconds,
            width=clip.width,
            height=clip.height,
            fps=clip.fps,
            codec=clip.codec,
            has_captions=clip.has_captions,
            has_watermark=clip.has_watermark,
            thumbnail_path=str(clip.thumbnail_path) if clip.thumbnail_path else None,
            metadata=clip.metadata,
        )
        session.add(model)
        session.flush()
        return model

    # --- Post Result operations ---
    def create_post_result(self, session: Session, result: PostResult) -> PostResultModel:
        model = PostResultModel(
            id=str(__import__('uuid').uuid4()),
            clip_candidate_id=result.clip_id,
            platform=result.platform,
            success=result.success,
            external_id=result.external_id,
            url=result.url,
            error_message=result.error_message,
            posted_at=result.posted_at,
            metadata=result.metadata,
        )
        session.add(model)
        session.flush()
        return model

    # --- Job operations ---
    def create_job(self, session: Session, job: ProcessingJob) -> ProcessingJobModel:
        model = ProcessingJobModel(
            id=job.id,
            source_video_id=job.source_video.id if job.source_video else None,
            status=job.status,
            current_stage=job.current_stage,
            error_message=job.error_message,
            retry_count=job.retry_count,
            started_at=job.started_at,
            completed_at=job.completed_at,
        )
        session.add(model)
        session.flush()
        return model

    def update_job(self, session: Session, job_id: str, **kwargs):
        stmt = select(ProcessingJobModel).where(ProcessingJobModel.id == job_id)
        model = session.execute(stmt).scalar_one_or_none()
        if model:
            for key, value in kwargs.items():
                if hasattr(model, key):
                    setattr(model, key, value)
            model.updated_at = datetime.now(timezone.utc)()
            session.flush()
