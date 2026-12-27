"""The gpu kinds' functions, called directly with fakes: no GPU, no model, no network."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from marquee.jobs.handlers import gpu
from marquee.jobs.registry import PermanentJobError
from marquee.pipeline.runner import ProgressEvent


@dataclass
class _Output:
    run_id: str = "e" * 32
    status: str = "completed"
    scorer_name: str | None = "weighted"
    counts: dict[str, int] = field(default_factory=lambda: {"posters_found": 3, "ranked": 2})
    ranked: list[dict] = field(default_factory=lambda: [{}, {}])
    recommendation: dict = field(
        default_factory=lambda: {
            "rank": 1,
            "orig_filename": "a.jpg",
            "final_score": 0.9,
            "stack_label": "A",
        }
    )
    payload: dict = field(
        default_factory=lambda: {
            "diagnostic_ledger": {"candidates": [{"orig_filename": "a.jpg", "stack_rank": 1}]}
        }
    )


class _FakeSession:
    def get_providers(self) -> list[str]:
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]


class _FakeEncoder:
    def __init__(self, path: object, session: object) -> None:
        self.session = session

    def encode_batch(self, images: list) -> np.ndarray:
        return np.zeros((len(images), 512), dtype=np.float32)


def test_gpu_selftest_loads_once_per_process(monkeypatch: pytest.MonkeyPatch) -> None:
    loads: list[object] = []

    def create_session(path: object) -> _FakeSession:
        loads.append(path)
        return _FakeSession()

    monkeypatch.setattr("marquee.ml.hardware.create_onnx_session", create_session)
    monkeypatch.setattr("marquee.ml.embedding.CLIPImageEncoder", _FakeEncoder)
    monkeypatch.setattr(gpu, "_clip", None)

    first = gpu.gpu_selftest({}, threading.Event(), lambda *_: None)
    second = gpu.gpu_selftest({}, threading.Event(), lambda *_: None)

    assert len(loads) == 1
    assert (first["already_loaded"], second["already_loaded"]) == (False, True)
    assert first["provider"] == "CUDAExecutionProvider"
    assert first["batch"] == 8


# ── poster_run, in the child ──────────────────────────────────────────────


def _run_payload(**values: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "run_folder": "00000007-die-hard",
        "tmdb_token": "token-from-the-worker",
        "movie_id": 7,
        "title": "Die Hard",
        "tmdb_id": 562,
        "director": "John McTiernan",
        "production_companies": ["Twentieth Century Fox", "Gordon Company"],
        "tagline": "Twelve terrorists. One cop.",
        "tmdb_titles": {"original_title": "Die Hard"},
    }
    payload.update(values)
    return payload


@pytest.fixture
def child_setup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """A taste profile and a TMDB token, and a fake engine that records what it was given."""
    from pydantic import SecretStr

    from marquee.config import pipeline_settings, settings

    profile = tmp_path / "profile.npz"
    profile.write_bytes(b"a profile")
    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", profile)
    monkeypatch.setattr(settings, "TMDB_READ_ACCESS_TOKEN", SecretStr("token"))
    seen: dict[str, Any] = {"profile": profile}

    async def fake_run(**kwargs: Any) -> _Output:
        seen.update(kwargs)
        kwargs["progress"](ProgressEvent(stage="fetch", state="end", survivors=3, elapsed_s=0.5))
        assert kwargs["should_cancel"]() is False
        return _Output()

    monkeypatch.setattr("marquee.pipeline.single_run.run_single_subject", fake_run)
    return seen


def test_poster_run_hands_the_engine_the_gate_fields_by_its_names(
    child_setup: dict[str, Any],
) -> None:
    import hashlib

    from marquee.config import settings

    progress: list[tuple] = []
    result = gpu.poster_run(_run_payload(), threading.Event(), lambda *v: progress.append(v))

    subject = child_setup["subject"]
    assert (subject.title, subject.tmdb_id, subject.movie_id) == ("Die Hard", 562, 7)
    assert child_setup["run_dir"] == settings.runs_dir / "00000007-die-hard"
    gate = child_setup["ocr_gate"]
    assert gate.director == "John McTiernan"
    assert gate.studios == ["Twentieth Century Fox", "Gordon Company"]
    assert gate.tagline == "Twelve terrorists. One cop."
    assert gate.tmdb_titles == {"original_title": "Die Hard"}
    assert result["pick_file"] == "a.jpg"
    assert result["status"] == "completed"
    assert result["stages"] == [{"stage": "fetch", "survivors": 3, "seconds": 0.5}]
    assert result["profile_sha256"] == hashlib.sha256(b"a profile").hexdigest()
    assert progress == [(None, None, "fetch end")]
    # The token the worker read from the database, not the environment's.
    assert child_setup["tmdb_token"] == "token-from-the-worker"


def test_a_tmdb_failure_is_told_once_in_plain_words(
    child_setup: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.integrations.tmdb.exceptions import TMDBConnectionError
    from marquee.jobs.gpu_child import describe_error
    from marquee.jobs.registry import JobError, PermanentJobError

    async def no_answer(**_: Any) -> None:
        raise TMDBConnectionError("TMDB unreachable")

    monkeypatch.setattr("marquee.pipeline.single_run.run_single_subject", no_answer)
    with pytest.raises(JobError) as raised:
        gpu.poster_run(_run_payload(), threading.Event(), lambda *_: None)
    assert describe_error(raised.value) == "TMDB unreachable"
    assert not isinstance(raised.value, PermanentJobError)  # it is tried again


def test_poster_run_needs_the_token_from_the_worker(child_setup: dict[str, Any]) -> None:
    payload = _run_payload()
    del payload["tmdb_token"]
    with pytest.raises(PermanentJobError, match="TMDB is not set"):
        gpu.poster_run(payload, threading.Event(), lambda *_: None)


def test_poster_run_gives_no_studios_as_an_empty_list(child_setup: dict[str, Any]) -> None:
    # TMDB's details give [] when a movie lists no studio; the engine must see the same.
    gpu.poster_run(_run_payload(production_companies=None), threading.Event(), lambda *_: None)
    assert child_setup["ocr_gate"].studios == []


@pytest.mark.parametrize(
    "values",
    [
        {"run_folder": "../escape"},
        {"run_folder": ""},
        {"movie_id": None},
        {"tmdb_id": "562"},
        {"title": " "},
    ],
)
def test_poster_run_refuses_a_bad_payload(child_setup: dict[str, Any], values: dict) -> None:
    with pytest.raises(PermanentJobError):
        gpu.poster_run(_run_payload(**values), threading.Event(), lambda *_: None)


def test_poster_run_needs_a_taste_profile(
    child_setup: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.config import pipeline_settings

    monkeypatch.setattr(
        pipeline_settings, "TASTE_PROFILE_PATH", child_setup["profile"].parent / "none"
    )
    with pytest.raises(PermanentJobError, match="^No taste profile exists"):
        gpu.poster_run(_run_payload(), threading.Event(), lambda *_: None)


@pytest.mark.parametrize(
    "payload",
    [
        {"positive_weights": {}, "negative_weights": {}},
        {"build": "../x", "positive_weights": {}, "negative_weights": {}},
        {"build": "7", "positive_weights": {}},
        {"build": "7", "positive_weights": [], "negative_weights": {}},
    ],
)
def test_taste_rebuild_refuses_a_bad_payload(payload: dict) -> None:
    with pytest.raises(PermanentJobError):
        gpu.taste_rebuild(payload, threading.Event(), lambda *_: None)


def test_taste_rebuild_hands_the_trainer_the_staged_folders(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from marquee.config import settings
    from marquee.taste import trainer

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    build = tmp_path / "cache" / "taste-build" / "7"
    (build / "positive").mkdir(parents=True)
    (build / "negative").mkdir()
    calls: list[dict[str, Any]] = []

    def fake_rebuild_profile(**kwargs: Any) -> Path:
        calls.append(kwargs)
        kwargs["progress_callback"]({"stage": "clip", "processed": 1, "total": 2})
        kwargs["output"].write_bytes(b"profile")
        return kwargs["output"]

    monkeypatch.setattr(trainer, "rebuild_profile", fake_rebuild_profile)
    progress: list[tuple] = []
    cancel = threading.Event()
    result = gpu.taste_rebuild(
        {"build": "7", "positive_weights": {"A (2001).png": 0.75}, "negative_weights": {}},
        cancel,
        lambda *args: progress.append(args),
    )

    (call,) = calls
    assert call["training_dir"] == build / "positive"
    assert call["negative_dir"] is None  # an empty negative folder is no negatives
    assert call["output"] == build / "profile.npz"
    assert call["cancel_event"] is cancel
    assert call["positive_weights"] == {"A (2001).png": 0.75}
    assert progress == [(1, 2, "clip")]
    assert result["sha256"] == hashlib.sha256(b"profile").hexdigest()


def test_taste_seed_calls_the_trainer_as_the_command_does(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The command builds with ``seed.build_with_trainer``: the staged folder and its weights,
    every other argument the trainer's default (the profile goes to TASTE_PROFILE_PATH). The
    job adds only its progress and cancel signal, which decide nothing."""
    import json

    from marquee.config import pipeline_settings
    from marquee.taste import seed, trainer

    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_DIR", tmp_path / "seed")
    paths = seed.SeedPaths.from_settings()
    paths.staged_dir.mkdir(parents=True)
    (paths.staged_dir / "Heat (1995).png").write_bytes(b"png")
    paths.record.write_text(
        json.dumps({"exemplars": [{"staged_name": "Heat (1995).png", "weight": 1.0}]})
    )
    profile = tmp_path / "profile.npz"
    calls: list[dict[str, Any]] = []

    def fake_rebuild_profile(**kwargs: Any) -> Path:
        calls.append(kwargs)
        if "progress_callback" in kwargs:
            kwargs["progress_callback"]({"stage": "calibration", "processed": 3, "total": 9})
        np.savez(profile, embeddings=np.ones((1, 512), dtype=np.float32))
        return profile

    monkeypatch.setattr(trainer, "rebuild_profile", fake_rebuild_profile)
    weights = seed.load_staged_weights(paths)
    seed.build_with_trainer(paths.staged_dir, weights)
    progress: list[tuple] = []
    cancel = threading.Event()
    result = gpu.taste_seed({"movies": None}, cancel, lambda *args: progress.append(args))

    command, job = calls
    assert command == {"training_dir": paths.staged_dir, "positive_weights": weights}
    extra = {k: v for k, v in job.items() if k not in command}
    assert {k: job[k] for k in command} == command
    assert extra == {"progress_callback": extra["progress_callback"], "cancel_event": cancel}
    assert progress == [(3, 9, seed.PROGRESS_BUILDING)]
    assert result["reused"] is True and result["exemplars"] == 1
    assert result["sha256"] == hashlib.sha256(profile.read_bytes()).hexdigest()
    with pytest.raises(PermanentJobError):
        gpu.taste_seed({"movies": "all"}, cancel, lambda *_: None)
    # The read of the library always reads it: a staged set needs no child.
    with pytest.raises(PermanentJobError):
        gpu.library_read({"movies": None}, cancel, lambda *_: None)


# ── Masked runs and the residual ──────────────────────────────────────────


def _kept_profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """A real two-exemplar profile kept in ``profiles/`` under its hash."""
    import hashlib

    from marquee.config import pipeline_settings, settings
    from marquee.ml.artifact_codec import unicode_array, unicode_scalar
    from marquee.taste.trainer import compute_centroid

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    rng = np.random.default_rng(3)
    embeddings = rng.standard_normal((2, 512)).astype(np.float32)
    embeddings /= np.linalg.norm(embeddings, axis=1, keepdims=True)
    source = tmp_path / "built.npz"
    np.savez(
        source,
        embeddings=embeddings,
        poster_names=unicode_array(["Die Hard (1988).png", "Heat (1995).png"]),
        embedding_weights=np.ones(2, dtype=np.float32),
        centroid_emb=compute_centroid(embeddings),
        model_name=unicode_scalar(pipeline_settings.AI_MODEL),
    )
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    settings.profiles_dir.mkdir(parents=True)
    (settings.profiles_dir / f"{sha}.npz").write_bytes(source.read_bytes())
    return {"id": 4, "sha256": sha, "file_name": f"{sha}.npz"}


def test_a_masked_run_scores_against_the_derived_profile_and_deletes_it(
    child_setup: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from marquee.taste import blind

    active = _kept_profile(monkeypatch, tmp_path)
    seen_store: dict[str, Any] = {}

    class _Extractor:
        def __init__(self, *, personalization_mode: str, taste_store: Any) -> None:
            seen_store["names"] = [row["filename"] for row in taste_store.metadata]
            seen_store["path"] = taste_store.profile_path
            assert taste_store.profile_path.is_file()

    monkeypatch.setattr("marquee.pipeline.features.FeatureExtractor", _Extractor)
    result = gpu.poster_run(
        _run_payload(profile=active, mask={"positives": ["Die Hard (1988).png"], "negatives": []}),
        threading.Event(),
        lambda *_: None,
    )
    assert seen_store["names"] == ["Heat (1995).png"]
    assert seen_store["path"] == blind.blind_profile_path(active["sha256"], 7)
    assert not seen_store["path"].exists()  # deleted when the run ended
    assert isinstance(child_setup["feature_extractor"], _Extractor)
    assert result["masked"] is True
    assert result["profile_sha256"] == active["sha256"]  # the active one, not the derived


def test_the_derived_profile_is_deleted_when_the_run_fails(
    child_setup: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from marquee.taste import blind

    active = _kept_profile(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "marquee.pipeline.features.FeatureExtractor", lambda **kwargs: kwargs["taste_store"]
    )

    async def broken(**kwargs: Any) -> Any:
        assert blind.blind_profile_path(active["sha256"], 7).is_file()
        raise RuntimeError("the engine broke")

    monkeypatch.setattr("marquee.pipeline.single_run.run_single_subject", broken)
    with pytest.raises(RuntimeError, match="the engine broke"):
        gpu.poster_run(
            _run_payload(profile=active, mask={"positives": ["Heat (1995).png"], "negatives": []}),
            threading.Event(),
            lambda *_: None,
        )
    assert not blind.blind_profile_path(active["sha256"], 7).exists()


@pytest.mark.parametrize(
    ("mask", "message"),
    [
        (
            {"positives": ["Nope (2000).png"], "negatives": []},
            "Taste profile unreadable. Rebuild it on the Taste page.",
        ),
        ({"positives": [], "negatives": []}, "at least one positive"),
        ({"positives": "x"}, "positives and negatives"),
    ],
)
def test_a_mask_that_cannot_be_applied_fails_for_good(
    child_setup: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mask: dict[str, Any],
    message: str,
) -> None:
    active = _kept_profile(monkeypatch, tmp_path)
    with pytest.raises(PermanentJobError, match=message):
        gpu.poster_run(_run_payload(profile=active, mask=mask), threading.Event(), lambda *_: None)


def test_a_masked_run_needs_the_kept_copy_of_the_active_profile(
    child_setup: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    active = _kept_profile(monkeypatch, tmp_path)
    wrong = {**active, "sha256": "f" * 64, "file_name": f"{'f' * 64}.npz"}
    with pytest.raises(
        PermanentJobError, match="stored copy of the taste profile is missing or damaged"
    ):
        gpu.poster_run(
            _run_payload(profile=wrong, mask={"positives": ["Heat (1995).png"], "negatives": []}),
            threading.Event(),
            lambda *_: None,
        )


def test_the_active_residual_goes_to_the_engine_with_its_context(
    child_setup: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    from marquee.config import pipeline_settings, settings
    from marquee.ml.residual import baseline_signature

    profile_sha = hashlib.sha256(b"a profile").hexdigest()
    residual = {"id": 9, "sha256": "d" * 64, "file_name": f"{'d' * 64}.npz"}
    import marquee.pipeline.single_run as single_run

    recorded = single_run.run_single_subject

    async def ranked_by_residual(**kwargs: Any) -> _Output:
        await recorded(**kwargs)
        return _Output(scorer_name="residual")

    monkeypatch.setattr(single_run, "run_single_subject", ranked_by_residual)
    result = gpu.poster_run(
        _run_payload(
            profile={"id": 4, "sha256": profile_sha, "file_name": f"{profile_sha}.npz"},
            residual=residual,
        ),
        threading.Event(),
        lambda *_: None,
    )
    assert child_setup["residual_path"] == settings.residuals_dir / residual["file_name"]
    context = child_setup["residual_context"]
    assert context.library == "movies"
    assert context.baseline_signature == baseline_signature(pipeline_settings.scorer_weights)
    assert (context.profile_checksum, context.profile_generation) == (profile_sha, 4)
    assert (context.artifact_id, context.artifact_checksum) == (9, "d" * 64)
    assert result["scorer"] == "residual" and result["residual_id"] == 9


def test_without_an_active_profile_or_artifact_no_residual_is_passed(
    child_setup: dict[str, Any],
) -> None:
    result = gpu.poster_run(_run_payload(), threading.Event(), lambda *_: None)
    assert child_setup["residual_path"] is None and child_setup["residual_context"] is None
    assert result["scorer"] == "weighted" and result["residual_id"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "4", "sha256": "a" * 64, "file_name": f"{'a' * 64}.npz"},
        {"id": 4, "sha256": "a" * 63, "file_name": f"{'a' * 63}.npz"},
        {"id": 4, "sha256": "a" * 64, "file_name": "../x.npz"},
    ],
)
def test_a_malformed_identity_fails_for_good(
    child_setup: dict[str, Any], bad: dict[str, Any]
) -> None:
    with pytest.raises(PermanentJobError, match="malformed"):
        gpu.poster_run(_run_payload(residual=bad), threading.Event(), lambda *_: None)


# ── Engine values, set by the child for each job ──────────────────────────


def test_each_job_runs_with_its_own_values_and_nothing_leaks(
    child_setup: dict[str, Any],
) -> None:
    from marquee.config.pipeline import engine_values, pipeline_settings, starting_pipeline_settings

    seen: list[dict[str, Any]] = []
    import marquee.pipeline.single_run as single_run

    recorded = single_run.run_single_subject

    async def record(**kwargs: Any) -> _Output:
        seen.append(engine_values(pipeline_settings))
        return await recorded(**kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(single_run, "run_single_subject", record)
        first = {"GATE_MIN_WIDTH": 1000, "OCR_SMALL_COPY_RETRY": False, "WEIGHT_KNN_SIM": 0.3}
        gpu.poster_run(
            _run_payload(engine={"fields": first, "text": {"mode": None}}),
            threading.Event(),
            lambda *_: None,
        )
        gpu.poster_run(
            _run_payload(engine={"fields": {"GATE_MIN_WIDTH": 2000}}),
            threading.Event(),
            lambda *_: None,
        )
        gpu.poster_run(_run_payload(), threading.Event(), lambda *_: None)
    starting = engine_values(starting_pipeline_settings)
    assert seen[0] == {**starting, **first}
    assert seen[1] == {**starting, "GATE_MIN_WIDTH": 2000}
    assert seen[2] == starting


def test_no_text_mode_leaves_the_engine_its_own_profile(child_setup: dict[str, Any]) -> None:
    gpu.poster_run(_run_payload(), threading.Event(), lambda *_: None)
    assert child_setup["ocr_gate"].profile.id == "title_only"


@pytest.mark.parametrize("mode", ["title_only", "textless"])
def test_a_built_in_text_mode_is_the_engines_built_in_profile(
    child_setup: dict[str, Any], mode: str
) -> None:
    gpu.poster_run(
        _run_payload(engine={"fields": {}, "text": {"mode": mode, "allowed": []}}),
        threading.Event(),
        lambda *_: None,
    )
    profile = child_setup["ocr_gate"].profile
    assert (profile.id, profile.builtin, profile.key) == (mode, True, mode)
    assert profile.gate_payload() == {"mode": mode}


def test_custom_allows_the_title_and_the_chosen_categories(child_setup: dict[str, Any]) -> None:
    gpu.poster_run(
        _run_payload(
            engine={"fields": {}, "text": {"mode": "custom", "allowed": ["tagline", "rating"]}}
        ),
        threading.Event(),
        lambda *_: None,
    )
    profile = child_setup["ocr_gate"].profile
    assert (profile.id, profile.builtin) == ("custom", False)
    assert profile.name == "Custom (title, tagline, rating)"
    # An older custom mode is the title required and each chosen category optional.
    assert profile.gate_payload() == {
        "mode": "custom",
        "rules": {"title": "required", "tagline": "optional", "rating": "optional"},
    }
    # The movie's own gate inputs stay.
    assert child_setup["ocr_gate"].director == "John McTiernan"


def test_custom_with_nothing_chosen_is_title_only_text(child_setup: dict[str, Any]) -> None:
    gpu.poster_run(
        _run_payload(engine={"fields": {}, "text": {"mode": "custom", "allowed": []}}),
        threading.Event(),
        lambda *_: None,
    )
    chosen = child_setup["ocr_gate"].profile.gate_payload()
    assert chosen == {"mode": "custom", "rules": {"title": "required"}}


@pytest.mark.parametrize("key", ["title_only", "textless"])
def test_a_built_in_profile_hands_the_gate_only_its_mode(
    child_setup: dict[str, Any], key: str
) -> None:
    from marquee.library import text_profiles
    from marquee.pipeline.text_profiles import BUILTINS

    text = text_profiles.policy_payload(text_profiles.TextPolicy(BUILTINS[key]))
    gpu.poster_run(
        _run_payload(engine={"fields": {}, "text": text}), threading.Event(), lambda *_: None
    )
    gate = child_setup["ocr_gate"]
    assert gate.profile.gate_payload() == {"mode": key}
    assert gate.extra_allowed == []


def test_a_custom_profile_hands_the_gate_its_rules_and_name(child_setup: dict[str, Any]) -> None:
    text = {
        "profile": {
            "key": "custom-7",
            "name": "Title and rating",
            "builtin": False,
            "rules": {"title": "required", "rating": "optional", "format": "not_allowed"},
        },
        "extra_allowed": [],
    }
    gpu.poster_run(
        _run_payload(engine={"fields": {}, "text": text}), threading.Event(), lambda *_: None
    )
    profile = child_setup["ocr_gate"].profile
    assert (profile.id, profile.name) == ("custom-7", "Title and rating")
    assert profile.gate_payload() == {
        "mode": "custom",
        "rules": {"title": "required", "rating": "optional"},
    }


@pytest.mark.parametrize(
    "engine",
    [
        "fast",
        {"fields": {"AI_MODEL": "x"}},
        {"fields": {"SCORER": "sometimes"}},
        {"fields": {}, "text": {"mode": "season"}},
        {"fields": {}, "text": {"mode": "custom", "allowed": ["title"]}},
        {"fields": {}, "text": {"profile": "title_only"}},
        {
            "fields": {},
            "text": {
                "profile": {
                    "key": "custom-1",
                    "name": "X",
                    "builtin": False,
                    "rules": {"other": "required"},
                }
            },
        },
        {"fields": {}, "text": {"profile": {"key": "season", "name": "X", "builtin": True}}},
        {
            "fields": {},
            "text": {
                "profile": {
                    "key": "custom-1",
                    "name": "X",
                    "builtin": False,
                    "rules": {"logo": "optional"},
                }
            },
        },
    ],
)
def test_refused_engine_values_fail_for_good(child_setup: dict[str, Any], engine: Any) -> None:
    with pytest.raises(PermanentJobError):
        gpu.poster_run(_run_payload(engine=engine), threading.Event(), lambda *_: None)


def test_the_residual_is_bound_to_the_jobs_weights(child_setup: dict[str, Any]) -> None:
    import hashlib

    from marquee.ml.residual import baseline_signature

    profile_sha = hashlib.sha256(b"a profile").hexdigest()
    gpu.poster_run(
        _run_payload(
            profile={"id": 4, "sha256": profile_sha, "file_name": f"{profile_sha}.npz"},
            residual={"id": 9, "sha256": "d" * 64, "file_name": f"{'d' * 64}.npz"},
            engine={"fields": {"WEIGHT_KNN_SIM": 0.33}},
        ),
        threading.Event(),
        lambda *_: None,
    )
    from marquee.config.pipeline import pipeline_with

    weights = pipeline_with({"WEIGHT_KNN_SIM": 0.33}).scorer_weights
    assert child_setup["residual_context"].baseline_signature == baseline_signature(weights)


def test_taste_rebuild_measures_with_the_jobs_reader_rules(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from marquee.config import pipeline_settings, settings
    from marquee.taste import trainer

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    build = tmp_path / "cache" / "taste-build" / "8"
    (build / "positive").mkdir(parents=True)
    seen: list[bool] = []

    def fake_rebuild_profile(**kwargs: Any) -> Path:
        seen.append(pipeline_settings.OCR_SECOND_READ_RULE)
        kwargs["output"].write_bytes(b"profile")
        return kwargs["output"]

    monkeypatch.setattr(trainer, "rebuild_profile", fake_rebuild_profile)
    gpu.taste_rebuild(
        {
            "build": "8",
            "positive_weights": {},
            "negative_weights": {},
            "engine": {"fields": {"OCR_SECOND_READ_RULE": False}},
        },
        threading.Event(),
        lambda *_: None,
    )
    assert seen == [False]


def test_the_health_check_runs_the_cuda_checks_in_the_child(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marquee.maintenance import health

    rows = [{"name": "GPU", "status": "PASS", "detail": "a card"}]
    judged: list[str] = []
    monkeypatch.setattr(health, "run_gpu_checks", lambda choice: judged.append(choice) or rows)
    progress: list[tuple] = []
    result = gpu.health_check(
        {"processor": "cpu"}, threading.Event(), lambda *args: progress.append(args)
    )
    assert result["results"] == rows
    assert progress == [(None, None, "Checking")]
    assert judged == ["cpu"]
    # A queued job from before the Processor setting judges against auto.
    gpu.health_check({}, threading.Event(), lambda *args: None)
    assert judged == ["cpu", "auto"]
    with pytest.raises(PermanentJobError, match="processor"):
        gpu.health_check({"processor": "openvino"}, threading.Event(), lambda *args: None)


def test_the_child_builds_the_sources_the_worker_switched_on() -> None:
    import asyncio

    from marquee.integrations.fanart import FanartClient
    from marquee.integrations.mediux import MediuxClient
    from marquee.integrations.sources.base import SkippedSource

    sources = gpu.poster_sources(
        {
            "sources": {
                "fanart": {"enabled": True, "api_key": "k-123456", "client_key": None},
                "mediux": {"enabled": False, "reason": "Off in Settings"},
            }
        }
    )
    try:
        assert isinstance(sources[0], FanartClient)
        assert isinstance(sources[1], SkippedSource) and sources[1].reason == "Off in Settings"
    finally:
        for source in sources:
            asyncio.run(source.close())
    none = gpu.poster_sources({})
    assert [type(s) for s in none] == [SkippedSource, SkippedSource]
    on = gpu.poster_sources({"sources": {"mediux": {"enabled": True}}})
    assert isinstance(on[1], MediuxClient)
    asyncio.run(on[1].close())
    with pytest.raises(gpu.PermanentJobError):
        gpu.poster_sources({"sources": "nope"})
    with pytest.raises(gpu.PermanentJobError):
        gpu._source_cache({"source_cache": "../x"})
    assert gpu._source_cache({}) is None


async def test_the_run_s_proxy_reaches_its_poster_sources() -> None:
    from marquee.config import settings
    from marquee.integrations import http_proxy

    proxy = http_proxy.ProxySettings(
        kind="http", host="proxy.example.com", port=3128, username="m", password="pass-7781-xyz"
    )
    payload = {
        "proxy": proxy.to_payload(),
        "sources": {
            "fanart": {"enabled": True, "api_key": "fanart-project-key-123"},
            "mediux": {"enabled": True},
        },
    }
    found = gpu.poster_proxy(payload)
    assert found == proxy
    assert "pass-7781-xyz" in settings.secret_values()
    sources = gpu.poster_sources(payload, found)
    try:
        for source in sources:
            assert isinstance(source._client._transport, http_proxy.RoutingTransport)
    finally:
        for source in sources:
            await source.close()
    assert gpu.poster_proxy({}) is None
    with pytest.raises(PermanentJobError, match="proxy"):
        gpu.poster_proxy({"proxy": {"kind": "socks5", "host": "h", "port": 1}})


# ── poster_run_unranked, in the child ─────────────────────────────────────


@pytest.fixture
def unranked_child(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """No taste profile, a reader that must not start, and a fake unranked engine."""
    from marquee.config import pipeline_settings
    from marquee.pipeline import ocr_filter
    from marquee.pipeline.unranked import UnrankedOutput

    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", tmp_path / "none.npz")
    seen: dict[str, Any] = {}

    def no_reader(*_: Any, **__: Any) -> None:
        raise AssertionError("an unranked run starts no text reader")

    monkeypatch.setattr(ocr_filter, "_load_ocr", no_reader)
    monkeypatch.setattr(ocr_filter.PosterTextFilter, "start_ocr_pool", no_reader)

    async def fake_run(**kwargs: Any) -> UnrankedOutput:
        seen.update(kwargs)
        kwargs["progress"](ProgressEvent(stage="designs", state="end", survivors=3, elapsed_s=0.5))
        assert kwargs["should_cancel"]() is False
        return UnrankedOutput(
            run_id="d" * 32, status="completed", counts={"posters": 3, "designs": 2}, payload={}
        )

    monkeypatch.setattr("marquee.pipeline.unranked.run_unranked", fake_run)
    return seen


def test_an_unranked_run_needs_no_profile_and_names_no_pick(
    unranked_child: dict[str, Any],
) -> None:
    from marquee.config import settings

    result = gpu.poster_run_unranked(_run_payload(), threading.Event(), lambda *_: None)

    movie = unranked_child["movie"]
    assert (movie.id, movie.title, movie.tmdb_id) == (7, "Die Hard", 562)
    assert unranked_child["run_dir"] == settings.runs_dir / "00000007-die-hard"
    assert unranked_child["tmdb_token"] == "token-from-the-worker"
    assert result["counts"] == {"posters": 3, "designs": 2}
    assert result["stages"] == [{"stage": "designs", "survivors": 3, "seconds": 0.5}]
    assert {result[key] for key in ("scorer", "ai_model", "profile_sha256", "pick_file")} == {None}
    assert result["masked"] is False


def test_an_unranked_run_groups_as_the_runs_values_say(unranked_child: dict[str, Any]) -> None:
    from marquee.config import pipeline_settings
    from marquee.library import engine_settings

    engine = engine_settings.payload_of({})
    engine["fields"] = {**engine["fields"], "STACK_SIM_THRESHOLD": 0.71}
    gpu.poster_run_unranked(_run_payload(engine=engine), threading.Event(), lambda *_: None)
    assert pipeline_settings.STACK_SIM_THRESHOLD == 0.71


@pytest.mark.parametrize(
    "values",
    [
        {"run_folder": "../escape"},
        {"movie_id": None},
        {"tmdb_id": "562"},
        {"title": " "},
        {"tmdb_token": ""},
    ],
)
def test_an_unranked_run_refuses_a_bad_payload(
    unranked_child: dict[str, Any], values: dict[str, Any]
) -> None:
    with pytest.raises(PermanentJobError):
        gpu.poster_run_unranked(_run_payload(**values), threading.Event(), lambda *_: None)
    assert unranked_child == {}


def test_a_tmdb_failure_of_an_unranked_run_is_told_in_plain_words(
    unranked_child: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.integrations.tmdb.exceptions import TMDBConnectionError
    from marquee.jobs.registry import JobError

    async def no_answer(**_: Any) -> None:
        raise TMDBConnectionError("TMDB unreachable")

    monkeypatch.setattr("marquee.pipeline.unranked.run_unranked", no_answer)
    with pytest.raises(JobError, match="^TMDB unreachable$"):
        gpu.poster_run_unranked(_run_payload(), threading.Event(), lambda *_: None)
