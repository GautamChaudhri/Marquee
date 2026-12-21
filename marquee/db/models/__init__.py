"""The ORM models. Importing this package registers every table on ``Base.metadata``."""

from __future__ import annotations

from marquee.db.models.app_setting import AppSetting
from marquee.db.models.artwork import (
    ARTWORK_POSTER,
    ORIGIN_LIBRARY,
    ORIGIN_MARQUEE,
    SUBJECT_MOVIE,
    Artwork,
)
from marquee.db.models.auth import Account, ApiKey, AuthSession
from marquee.db.models.connection import Connection
from marquee.db.models.deployment import Deployment
from marquee.db.models.evaluation import Evaluation, EvaluationResult
from marquee.db.models.health import HealthCheck
from marquee.db.models.job import Job, JobEvent, JobSchedule, WorkerGpu
from marquee.db.models.movie import Movie
from marquee.db.models.notification import Notification, NotificationTarget, NotificationWatch
from marquee.db.models.residual import ResidualTraining
from marquee.db.models.run import PosterRun, RunCandidate
from marquee.db.models.taste import Exemplar, PreferenceEvent, TasteProfile
from marquee.db.models.text_profile import MovieTextSettings, TextProfileRow

__all__ = [
    "ARTWORK_POSTER",
    "ORIGIN_LIBRARY",
    "ORIGIN_MARQUEE",
    "SUBJECT_MOVIE",
    "Account",
    "ApiKey",
    "AppSetting",
    "Artwork",
    "AuthSession",
    "Connection",
    "Deployment",
    "Evaluation",
    "EvaluationResult",
    "Exemplar",
    "HealthCheck",
    "Job",
    "JobEvent",
    "JobSchedule",
    "Movie",
    "MovieTextSettings",
    "Notification",
    "NotificationTarget",
    "NotificationWatch",
    "PosterRun",
    "PreferenceEvent",
    "ResidualTraining",
    "RunCandidate",
    "TasteProfile",
    "TextProfileRow",
    "WorkerGpu",
]
