"""What the GPU child runs for the gpu job kinds. Only the child imports this module.

Each function takes the payload, the cancel event, and a progress function, and returns a
JSON-able result. None of them uses the database: what a function needs from it arrives in
the payload, and what it learns goes back in the result.
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from marquee.jobs.gpu_child import describe_error, run_async
from marquee.jobs.registry import JobDataError, JobError, PermanentJobError, ProgressFn
from marquee.taste.rebuild import NO_PROFILE

SELFTEST_BATCH = 8

_clip: tuple[Any, Any] | None = None
"""The self-test's CLIP session and encoder, loaded once per child."""


def gpu_selftest(payload: dict[str, Any], cancel: Any, progress: ProgressFn) -> dict[str, Any]:
    """Load CLIP as ``marquee doctor`` does (once per child), embed one batch, and report."""
    global _clip
    import numpy as np
    import onnxruntime as ort

    from marquee.config import pipeline_settings
    from marquee.ml import hardware
    from marquee.ml.embedding import CLIPImageEncoder

    already_loaded = _clip is not None
    started = time.perf_counter()
    if _clip is None:
        ort.set_default_logger_severity(3)
        session = hardware.create_onnx_session(pipeline_settings.CLIP_MODEL_PATH)
        _clip = (session, CLIPImageEncoder(pipeline_settings.CLIP_MODEL_PATH, session=session))
    session, encoder = _clip
    loaded = time.perf_counter()
    rng = np.random.default_rng(0)
    images = [
        rng.standard_normal((1, 3, 224, 224)).astype(np.float32) for _ in range(SELFTEST_BATCH)
    ]
    vectors = encoder.encode_batch(images)
    done = time.perf_counter()
    if vectors.shape != (SELFTEST_BATCH, 512) or not np.all(np.isfinite(vectors)):
        raise JobError("GPU self-test failed", f"CLIP returned shape {vectors.shape}")
    return {
        "provider": session.get_providers()[0],
        "already_loaded": already_loaded,
        "batch": SELFTEST_BATCH,
        "load_seconds": round(loaded - started, 4),
        "embed_seconds": round(done - loaded, 4),
        "seconds": round(done - started, 4),
        "pid": os.getpid(),
    }


def health_check(payload: dict[str, Any], cancel: Any, progress: ProgressFn) -> dict[str, Any]:
    """The Settings page's engine checks (ONNX Runtime, the GPU, the text reader, the
    backend's own), here where the engine runs, judged against the payload's Processor
    setting."""
    from marquee.maintenance.health import run_gpu_checks
    from marquee.ml.backends import AUTO, PROCESSOR_CHOICES

    choice = payload.get("processor", AUTO)
    if choice not in PROCESSOR_CHOICES:
        raise JobDataError(f"the payload's processor is not one of {PROCESSOR_CHOICES}")
    progress(None, None, "Checking")
    return {"results": run_gpu_checks(choice), "pid": os.getpid()}


def _optional_int(payload: dict[str, Any], name: str) -> int | None:
    value = payload.get(name)
    if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
        raise JobDataError(f"the payload's {name} must be a whole number")
    return value


@dataclass(frozen=True)
class _MovieGateInputs:
    """The attributes ``OcrGateContext.from_movie`` reads, by the names it reads them.

    The engine reads ``production_companies_json``; the movies table calls the column
    ``production_companies``.
    """

    director: str | None
    production_companies_json: list[str]
    tagline: str | None
    tmdb_titles: dict[str, Any] | None


def _run_folder(payload: dict[str, Any]) -> str:
    name = payload.get("run_folder")
    if not isinstance(name, str) or not name or name in {".", ".."} or "/" in name:
        raise JobDataError("the payload needs the run folder's name")
    return name


def _required_int(payload: dict[str, Any], name: str) -> int:
    value = _optional_int(payload, name)
    if value is None:
        raise JobDataError(f"the payload needs {name}")
    return value


def _file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def _identity(payload: dict[str, Any], name: str) -> dict[str, Any] | None:
    """The ``{"id", "sha256", "file_name"}`` of the active profile or residual artifact the
    worker read, or ``None``."""
    value = payload.get(name)
    if value is None:
        return None
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("id"), int)
        or not isinstance(value.get("sha256"), str)
        or len(value["sha256"]) != 64
        or not isinstance(value.get("file_name"), str)
        or value["file_name"] != f"{value['sha256']}.npz"
    ):
        raise JobDataError(f"the payload's {name} is malformed")
    return value


def poster_proxy(payload: dict[str, Any]) -> Any:
    """The outbound proxy the worker read for this run (``ProxySettings``), or None; its
    password, if any, joins the scrubbers here."""
    from marquee.config import remember_secret
    from marquee.integrations.http_proxy import ProxySettings

    try:
        proxy = ProxySettings.from_payload(payload.get("proxy"))
    except ValueError as exc:
        raise JobDataError("the payload's proxy settings are malformed") from exc
    if proxy is not None and proxy.password:
        remember_secret(proxy.password)
    return proxy


def poster_sources(payload: dict[str, Any], proxy: Any = None) -> list[Any]:
    """The optional poster sources the worker switched on for this run, as clients, or as
    skipped sources that say why. Their keys travel through the pipe only; they are handed
    to the scrubbers here."""
    from marquee.config import remember_secret
    from marquee.integrations.fanart import FanartClient
    from marquee.integrations.http_proxy import transport
    from marquee.integrations.mediux import MediuxClient
    from marquee.integrations.sources.base import SkippedSource

    given = payload.get("sources") or {}
    if not isinstance(given, dict):
        raise JobDataError("the payload's poster sources are malformed")
    sources: list[Any] = []
    fanart = given.get("fanart") if isinstance(given.get("fanart"), dict) else {}
    if fanart.get("enabled") and isinstance(fanart.get("api_key"), str) and fanart["api_key"]:
        personal = fanart.get("client_key") if isinstance(fanart.get("client_key"), str) else None
        remember_secret(fanart["api_key"])
        if personal:
            remember_secret(personal)
        sources.append(
            FanartClient(fanart["api_key"], personal or None, transport=transport(proxy))
        )
    else:
        sources.append(SkippedSource("fanart", str(fanart.get("reason") or "Off in Settings")))
    mediux = given.get("mediux") if isinstance(given.get("mediux"), dict) else {}
    if mediux.get("enabled"):
        sources.append(MediuxClient(transport=transport(proxy)))
    else:
        sources.append(SkippedSource("mediux", str(mediux.get("reason") or "Off in Settings")))
    return sources


def _source_cache(payload: dict[str, Any]) -> Path | None:
    """Where this run keeps what fanart.tv and Mediux sent: its run id, eight digits."""
    from marquee.config import settings

    name = payload.get("source_cache")
    if name is None:
        return None
    if not isinstance(name, str) or not name.isdigit() or len(name) != 8:
        raise JobDataError("the payload's source cache folder is malformed")
    return settings.sources_cache_dir / name


def apply_engine(payload: dict[str, Any]) -> Any:
    """Set this child's engine values for the job, from the payload's ``engine``; return
    the run's text policy (:func:`text_policy`; Title only when the payload has none).

    The worker states the full set for every job (``{"fields": {...}, "text": {...}}``,
    :mod:`marquee.library.engine_settings`); a field it leaves out takes this process's
    starting value, so nothing one job set reaches the next. The values go onto the
    engine's settings object and into the environment the text reader's worker processes
    are spawned with (:func:`marquee.config.pipeline.apply_engine_values`).
    """
    from marquee.config.pipeline import apply_engine_values

    engine = payload.get("engine") or {}
    if not isinstance(engine, dict):
        raise JobDataError("the payload's engine values are malformed")
    fields = engine.get("fields") or {}
    text = engine.get("text")
    if not isinstance(fields, dict) or not (text is None or isinstance(text, dict)):
        raise JobDataError("the payload's engine values are malformed")
    try:
        apply_engine_values(fields)
    except ValueError as exc:
        raise JobDataError(f"the payload's engine values are refused: {exc}") from exc
    return text_policy(text)


def text_policy(text: Any) -> Any:
    """The run's text policy from the payload's ``engine.text``, in either shape
    (:func:`marquee.library.text_profiles.policy_from_payload`): ``{"profile", "extra_allowed"}``,
    or the older ``{"mode", "allowed"}`` that queued jobs may still hold."""
    from marquee.library.text_profiles import TextProfileError, policy_from_payload

    try:
        return policy_from_payload(text)
    except TextProfileError as exc:
        raise JobDataError(f"the payload's text policy is refused: {exc}") from exc


def _mask(payload: dict[str, Any]) -> tuple[list[str], list[str]] | None:
    value = payload.get("mask")
    if value is None:
        return None
    positives, negatives = (
        value.get(key) if isinstance(value, dict) else None for key in ("positives", "negatives")
    )
    if not isinstance(positives, list) or not isinstance(negatives, list):
        raise JobDataError("the payload's mask needs its positives and negatives")
    if not positives or not all(isinstance(n, str) for n in (*positives, *negatives)):
        raise JobDataError("a masked run leaves out at least one positive, by name")
    return positives, negatives


def poster_run(payload: dict[str, Any], cancel: Any, progress: ProgressFn) -> dict[str, Any]:
    """Run one movie through the real pipeline in the run folder the worker named.

    The payload carries everything the engine needs (the folder's name, the movie's id,
    title, and TMDB id, the three text-gate fields from the movies table, and the engine
    values for this run: :func:`apply_engine`), the active
    profile's and residual artifact's identity as the worker read them, and for a masked run
    the exemplars to leave out. The result is small; the archive the pipeline writes into
    the folder is the full record.

    A masked run scores against a derived copy of the active profile without the movie's own
    exemplars (:mod:`marquee.taste.blind`), deleted when the run ends whatever happens; its
    profile is the active one. A residual artifact is passed to the engine with the runtime
    context it must match (the scorer weights, the profile's checksum and id); the engine
    decides whether it ranks, and falls back to the weighted scorer when it does not.
    """
    from marquee.config import pipeline_settings, remember_secret, settings
    from marquee.integrations.tmdb.exceptions import TMDBError
    from marquee.ml.residual import baseline_signature
    from marquee.pipeline.orchestrator import PosterSubjectInput
    from marquee.pipeline.scorer import ResidualRuntimeContext
    from marquee.pipeline.single_run import run_single_subject
    from marquee.pipeline.text_profiles import OcrGateContext

    folder = _run_folder(payload)
    policy = apply_engine(payload)
    movie_id = _required_int(payload, "movie_id")
    tmdb_id = _required_int(payload, "tmdb_id")
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        raise JobDataError("the payload needs a title")
    active = _identity(payload, "profile")
    residual = _identity(payload, "residual")
    mask = _mask(payload)
    # The worker reads TMDB's token from the database for each run and hands it over here,
    # so a token changed on the Settings page reaches the next run without a restart. It
    # travels only through the pipe to this process, never in the job's stored payload.
    token = payload.get("tmdb_token")
    if not isinstance(token, str) or not token:
        raise PermanentJobError("TMDB is not set. Enter its token in Settings, Connections.")
    remember_secret(token)
    profile = Path(pipeline_settings.TASTE_PROFILE_PATH)
    if not profile.is_file():
        raise PermanentJobError(NO_PROFILE)
    profile_sha256 = _file_sha256(profile)
    gate = OcrGateContext.from_movie(
        _MovieGateInputs(
            director=payload.get("director"),
            production_companies_json=list(payload.get("production_companies") or []),
            tagline=payload.get("tagline"),
            tmdb_titles=payload.get("tmdb_titles"),
        )
    )
    gate.profile = policy.profile
    gate.extra_allowed = list(policy.extra_allowed)
    stages: list[dict[str, Any]] = []

    def on_event(event: Any) -> None:
        if event.state == "end":
            stages.append(
                {"stage": event.stage, "survivors": event.survivors, "seconds": event.elapsed_s}
            )
        progress(event.done, event.total, f"{event.stage} {event.state}")

    started = time.perf_counter()
    blind_path: Path | None = None
    try:
        extractor = None
        if mask is not None:
            from marquee.ml.taste_store import NumpyTasteStore
            from marquee.pipeline.features import FeatureExtractor
            from marquee.taste import blind, rebuild

            if active is None:
                raise PermanentJobError("No taste profile exists")
            source = rebuild.profile_copy(active["file_name"])
            if not source.is_file() or _file_sha256(source) != active["sha256"]:
                raise PermanentJobError(
                    "The stored copy of the taste profile is missing or damaged. "
                    "Rebuild the taste profile."
                )
            blind_path = blind.blind_profile_path(active["sha256"], movie_id)
            try:
                blind.mask_profile(source, blind_path, positives=mask[0], negatives=mask[1])
            except blind.MaskError as exc:
                raise PermanentJobError(str(exc)) from exc
            extractor = FeatureExtractor(
                personalization_mode="personalized",
                taste_store=NumpyTasteStore(
                    blind_path, expected_model_name=pipeline_settings.AI_MODEL
                ),
            )
            # The run is of the active profile, less one movie: that is the profile it names.
            profile_sha256 = active["sha256"]
        residual_path = None
        residual_context = None
        if residual is not None and active is not None:
            residual_path = settings.residuals_dir / residual["file_name"]
            residual_context = ResidualRuntimeContext(
                library="movies",
                baseline_signature=baseline_signature(pipeline_settings.scorer_weights),
                profile_checksum=profile_sha256,
                profile_generation=active["id"],
                artifact_id=residual["id"],
                artifact_checksum=residual["sha256"],
            )
        proxy = poster_proxy(payload)
        sources = poster_sources(payload, proxy)
        source_cache = _source_cache(payload)

        async def run_with_sources() -> Any:
            try:
                return await run_single_subject(
                    subject=PosterSubjectInput(title=title, tmdb_id=tmdb_id, movie_id=movie_id),
                    run_dir=settings.runs_dir / folder,
                    ocr_gate=gate,
                    progress=on_event,
                    should_cancel=cancel.is_set,
                    feature_extractor=extractor,
                    residual_path=residual_path,
                    residual_context=residual_context,
                    tmdb_token=token,
                    sources=sources,
                    source_cache=source_cache,
                    # A masked run keeps its readings but measures only what it ranks.
                    score_text_rejected=mask is None,
                    # The Settings page's run diagnostics, read by the worker for this run.
                    keep_ocr_trace=payload.get("run_diagnostics") is True,
                    proxy=proxy,
                )
            finally:
                for source in sources:
                    await source.close()

        output = run_async(run_with_sources())
    except TMDBError as exc:
        raise JobError(str(exc)) from exc  # its message names TMDB
    finally:
        if blind_path is not None:
            blind_path.unlink(missing_ok=True)
    pick = output.recommendation
    # The engine names the scorer that ranked; a run that ranked nothing keeps the archive's
    # label, as before.
    scorer = output.scorer_name or output.payload.get("scorer")
    return {
        "status": output.status,
        "counts": output.counts,
        "stages": stages,
        "scorer": scorer,
        "residual_id": residual["id"] if scorer == "residual" and residual else None,
        "engine_run_id": output.run_id,
        "ai_model": pipeline_settings.AI_MODEL,
        "profile_sha256": profile_sha256,
        "pick_file": str(pick["orig_filename"]) if pick else None,
        "masked": mask is not None,
        "seconds": round(time.perf_counter() - started, 2),
        "pid": os.getpid(),
    }


def poster_run_unranked(
    payload: dict[str, Any], cancel: Any, progress: ProgressFn
) -> dict[str, Any]:
    """Fetch one movie's posters and group them by design, ranking nothing
    (:mod:`marquee.pipeline.unranked`), in the run folder the worker named.

    It takes :func:`poster_run`'s payload and uses the part that says where to fetch and how
    designs are grouped. It needs no taste profile and starts no text reader.
    """
    from marquee.config import remember_secret, settings
    from marquee.integrations.tmdb.exceptions import TMDBError
    from marquee.pipeline.types import SubjectRef
    from marquee.pipeline.unranked import run_unranked

    folder = _run_folder(payload)
    apply_engine(payload)
    movie_id = _required_int(payload, "movie_id")
    tmdb_id = _required_int(payload, "tmdb_id")
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        raise JobDataError("the payload needs a title")
    token = payload.get("tmdb_token")
    if not isinstance(token, str) or not token:
        raise PermanentJobError("TMDB is not set. Enter its token in Settings, Connections.")
    remember_secret(token)
    stages: list[dict[str, Any]] = []

    def on_event(event: Any) -> None:
        if event.state == "end":
            stages.append(
                {"stage": event.stage, "survivors": event.survivors, "seconds": event.elapsed_s}
            )
        progress(event.done, event.total, f"{event.stage} {event.state}")

    started = time.perf_counter()
    proxy = poster_proxy(payload)
    sources = poster_sources(payload, proxy)
    source_cache = _source_cache(payload)

    async def run_with_sources() -> Any:
        try:
            return await run_unranked(
                movie=SubjectRef(id=movie_id, title=title, tmdb_id=tmdb_id),
                run_dir=settings.runs_dir / folder,
                tmdb_token=token,
                progress=on_event,
                should_cancel=cancel.is_set,
                sources=sources,
                source_cache=source_cache,
                proxy=proxy,
            )
        finally:
            for source in sources:
                await source.close()

    try:
        output = run_async(run_with_sources())
    except TMDBError as exc:
        raise JobError(str(exc)) from exc  # its message names TMDB
    return {
        "status": output.status,
        "counts": output.counts,
        "stages": stages,
        "scorer": None,
        "residual_id": None,
        "engine_run_id": output.run_id,
        "ai_model": None,
        "profile_sha256": None,
        "pick_file": None,
        "masked": False,
        "seconds": round(time.perf_counter() - started, 2),
        "pid": os.getpid(),
    }


def _stage_library(
    movies: list[Any], paths: Any, cancel: Any, progress: ProgressFn, words: Any
) -> tuple[dict[str, float], dict[str, int]]:
    """Read each recorded library poster, stage what seeds, and say what was read: the
    staged files' weights, and the counts of the library."""
    from marquee.cancellation import raise_if_cancelled
    from marquee.db.models import ORIGIN_LIBRARY
    from marquee.taste import seed

    total = sum(1 for movie in movies if movie.poster_origin == ORIGIN_LIBRARY)
    read = 0

    def on_read(_movie: Any) -> None:
        nonlocal read
        raise_if_cancelled(cancel)
        read += 1
        progress(read, total, seed.PROGRESS_READING)

    progress(0, total, seed.PROGRESS_READING)
    plan = seed.plan_seed(movies, on_read)
    if not plan.exemplars:
        raise seed.SeedError("No library poster could be read")
    seed.stage(plan, paths, words)
    return {e.staged_name: seed.SEED_WEIGHT for e in plan.exemplars}, {
        "read": plan.scanned,
        "skipped": len(plan.skipped),
        "duplicates": len(plan.duplicates),
        "same_name": len(plan.same_name),
    }


def library_read(payload: dict[str, Any], cancel: Any, progress: ProgressFn) -> dict[str, Any]:
    """Read the library's posters and stage them, as :func:`taste_seed` does, and stop there:
    no profile is built. The worker then imports the staged set as training posters."""
    from marquee.taste import seed

    movies = payload.get("movies")
    if not isinstance(movies, list):
        raise JobDataError("the payload's movies must be a list")
    started = time.perf_counter()
    paths = seed.SeedPaths.from_settings()
    try:
        _, library = _stage_library(movies, paths, cancel, progress, seed.READ_WORDS)
    except (seed.SeedError, OSError, ValueError, KeyError) as exc:
        raise PermanentJobError(describe_error(exc)) from exc
    return {"library": library, "seconds": round(time.perf_counter() - started, 2)}


def taste_seed(payload: dict[str, Any], cancel: Any, progress: ProgressFn) -> dict[str, Any]:
    """Read the library's posters, stage them, and build the first taste profile, as
    ``marquee taste seed`` does.

    The worker read the library from the database (``movies``: the
    :class:`marquee.taste.seed.LibraryMovie` list, or ``None`` to build from the staged set
    already on disk, as ``--reuse`` does). This plans and stages with the command's own code
    and calls the trainer exactly as the command does
    (:func:`marquee.taste.seed.build_with_trainer`: the staged folder and its weights, written
    to ``TASTE_PROFILE_PATH``), with this job's progress and cancel signal added, which
    decide nothing. The worker then imports the result as records.
    """
    from marquee.taste import seed
    from marquee.taste.trainer import rebuild_profile

    movies = payload.get("movies")
    if movies is not None and not isinstance(movies, list):
        raise JobDataError("the payload's movies must be a list or null")
    apply_engine(payload)
    paths = seed.SeedPaths.from_settings()
    library: dict[str, int] | None = None
    try:
        if movies is None:
            weights = seed.load_staged_weights(paths)
        else:
            weights, library = _stage_library(movies, paths, cancel, progress, seed.BUILD_WORDS)
    except (seed.SeedError, OSError, ValueError, KeyError) as exc:
        raise PermanentJobError(describe_error(exc)) from exc

    def on_progress(update: dict[str, Any]) -> None:
        progress(update.get("processed"), update.get("total"), seed.PROGRESS_BUILDING)

    started = time.perf_counter()
    output = rebuild_profile(
        training_dir=paths.staged_dir,
        positive_weights=weights,
        progress_callback=on_progress,
        cancel_event=cancel,
    )
    summary = seed.summarize_profile(Path(output))
    return {
        "reused": movies is None,
        "library": library,
        "exemplars": len(weights),
        "title_boxes": summary.title_boxes,
        "sha256": _file_sha256(Path(output)),
        "seconds": round(time.perf_counter() - started, 2),
        "pid": os.getpid(),
    }


def taste_rebuild(payload: dict[str, Any], cancel: Any, progress: ProgressFn) -> dict[str, Any]:
    """Build a taste profile from the exemplars the worker staged, with the trainer as it is.

    The payload names the build folder (inside the taste build directory) and the two weight
    maps; the trainer reads ``positive/`` and ``negative/`` there and writes ``profile.npz``
    beside them. The worker checks and publishes the result.
    """
    from marquee.config import settings
    from marquee.taste.rebuild import BUILT, NEGATIVE, POSITIVE
    from marquee.taste.trainer import rebuild_profile

    name = payload.get("build")
    if not isinstance(name, str) or not name or name in {".", ".."} or "/" in name:
        raise JobDataError("the payload needs the build folder's name")
    positive_weights = payload.get("positive_weights")
    negative_weights = payload.get("negative_weights")
    if not isinstance(positive_weights, dict) or not isinstance(negative_weights, dict):
        raise JobDataError("the payload needs both weight maps")
    # The trainer measures each exemplar with the text reader, so it reads with the rules
    # the worker stated for this job.
    apply_engine(payload)
    build = settings.taste_build_dir / name
    negatives = build / NEGATIVE
    has_negatives = negatives.is_dir() and any(negatives.iterdir())

    def on_progress(update: dict[str, Any]) -> None:
        message = update.get("message") or update.get("stage")
        progress(update.get("processed"), update.get("total"), message)

    started = time.perf_counter()
    output = rebuild_profile(
        training_dir=build / POSITIVE,
        negative_dir=negatives if has_negatives else None,
        output=build / BUILT,
        progress_callback=on_progress,
        cancel_event=cancel,
        positive_weights=positive_weights,
        negative_weights=negative_weights,
    )
    return {
        "sha256": _file_sha256(Path(output)),
        "seconds": round(time.perf_counter() - started, 2),
        "pid": os.getpid(),
    }
