"""The migrations against a real PostgreSQL server (see tests/conftest.py)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, pool, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.db import migrate
from marquee.db.base import Base
from marquee.db.models import (
    Artwork,
    Deployment,
    Evaluation,
    EvaluationResult,
    Exemplar,
    Movie,
    PosterRun,
    PreferenceEvent,
    ResidualTraining,
    RunCandidate,
    TasteProfile,
)

pytestmark = pytest.mark.db

SHA = "a" * 64
TASTE_COLUMNS = {"id", "title", "year", "tmdb_id", "genres"}
JOB_TABLES = {"jobs", "job_events", "job_schedules"}
RUN_TABLES = {"poster_runs", "run_candidates", "deployments"}
TASTE_TABLES = {"preference_events", "exemplars", "taste_profiles"}
LEARNING_TABLES = {"residual_trainings", "evaluations", "evaluation_results"}


def _sync_engine(url: str):  # noqa: ANN202 - a sqlalchemy Engine
    return create_engine(url, poolclass=pool.NullPool)


def _tables(url: str) -> set[str]:
    engine = _sync_engine(url)
    try:
        with engine.connect() as conn:
            return set(inspect(conn).get_table_names())
    finally:
        engine.dispose()


def _now() -> datetime:
    return datetime.now(UTC)


def _movie(radarr_id: int = 1, **values: object) -> Movie:
    defaults: dict[str, object] = {
        "radarr_id": radarr_id,
        "title": f"Movie {radarr_id}",
        "sort_title": f"movie {radarr_id}",
        "radarr_path": f"/radarr/movies/Movie {radarr_id}",
        "has_file": True,
        "last_seen_at": _now(),
    }
    return Movie(**{**defaults, **values})


def _poster(movie_id: int, **values: object) -> Artwork:
    defaults: dict[str, object] = {
        "movie_id": movie_id,
        "artwork_kind": "poster",
        "file_name": "poster.jpg",
        "sha256": SHA,
        "size_bytes": 10,
        "file_modified_at": _now(),
        "origin": "library",
        "first_seen_at": _now(),
        "last_seen_at": _now(),
    }
    return Artwork(**{**defaults, **values})


# ── Applying and undoing the migration ────────────────────────────────────


def test_the_migration_applies_to_an_empty_database(empty_database_url: str) -> None:
    before = migrate.status(url=empty_database_url)
    assert before.current is None
    assert not before.at_head

    after = migrate.upgrade(url=empty_database_url)
    assert after.at_head
    assert after.current == migrate.head_revision() == "0025"
    assert _tables(empty_database_url) == {
        "alembic_version",
        "movies",
        "artwork",
        *JOB_TABLES,
        *RUN_TABLES,
        *TASTE_TABLES,
        *LEARNING_TABLES,
        "connections",
        "app_settings",
        "notification_targets",
        "notifications",
        "notification_watch",
        "health_checks",
        "worker_gpu",
        "text_profiles",
        "movie_text_settings",
        "api_keys",
        "auth_sessions",
        "accounts",
    }


def test_downgrade_then_upgrade_works(empty_database_url: str) -> None:
    migrate.upgrade(url=empty_database_url)
    down = migrate.downgrade("base", url=empty_database_url)
    assert down.current is None
    assert _tables(empty_database_url) == {"alembic_version"}

    up = migrate.upgrade(url=empty_database_url)
    assert up.at_head
    assert {"movies", "artwork", *JOB_TABLES, *RUN_TABLES, *TASTE_TABLES} <= _tables(
        empty_database_url
    )


def test_the_taste_migration_downgrades_to_the_runs_schema(empty_database_url: str) -> None:
    migrate.upgrade(url=empty_database_url)
    down = migrate.downgrade("0003", url=empty_database_url)
    assert down.current == "0003"
    assert _tables(empty_database_url) == {
        "alembic_version",
        "movies",
        "artwork",
        *JOB_TABLES,
        *RUN_TABLES,
    }
    assert migrate.upgrade(url=empty_database_url).at_head
    assert _tables(empty_database_url) >= TASTE_TABLES


def _columns(url: str, table: str) -> set[str]:
    engine = _sync_engine(url)
    try:
        with engine.connect() as conn:
            return {column["name"] for column in inspect(conn).get_columns(table)}
    finally:
        engine.dispose()


def test_the_exemplar_endings_migration_keeps_ended_rows_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0004", url=empty_database_url)
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into movies (radarr_id, title, sort_title, radarr_path, has_file, "
                    "last_seen_at) values (1, 'M', 'm', '/r/M', true, now())"
                )
            )
            conn.execute(
                text(
                    "insert into exemplars (movie_id, polarity, weight, source, state, sha256, "
                    "file_name, staged_name, ended_at) select id, 'positive', 1, 'seed', "
                    "'superseded', :sha, :name, 'M.png', now() from movies"
                ),
                {"sha": SHA, "name": f"{SHA}.png"},
            )
        assert migrate.upgrade(url=empty_database_url).current == "0025"
        with engine.connect() as conn:
            row = conn.execute(text("select ended_by_event_id, updated_at from exemplars")).one()
        assert row.ended_by_event_id is None and row.updated_at is not None
    finally:
        engine.dispose()

    assert migrate.downgrade("0004", url=empty_database_url).current == "0004"
    assert {"ended_by_event_id", "updated_at"}.isdisjoint(_columns(empty_database_url, "exemplars"))
    assert "updated_at" not in _columns(empty_database_url, "taste_profiles")
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_runs_migration_downgrades_to_the_jobs_schema(empty_database_url: str) -> None:
    migrate.upgrade(url=empty_database_url)
    down = migrate.downgrade("0002", url=empty_database_url)
    assert down.current == "0002"
    assert _tables(empty_database_url) == {"alembic_version", "movies", "artwork", *JOB_TABLES}
    assert _check_definition(empty_database_url, "ck_artwork_origin") == (
        "CHECK ((origin = 'library'::text))"
    )

    assert migrate.upgrade(url=empty_database_url).at_head
    assert "marquee" in _check_definition(empty_database_url, "ck_artwork_origin")


def test_the_runs_migration_refuses_to_forget_a_marquee_poster(empty_database_url: str) -> None:
    migrate.upgrade(url=empty_database_url)
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into movies (radarr_id, title, sort_title, radarr_path, has_file, "
                    "last_seen_at) values (1, 'M', 'm', '/r/M', true, now())"
                )
            )
            conn.execute(
                text(
                    "insert into artwork (movie_id, artwork_kind, file_name, sha256, size_bytes, "
                    "file_modified_at, origin, first_seen_at, last_seen_at) "
                    "select id, 'poster', 'poster.jpg', :sha, 1, now(), 'marquee', now(), now() "
                    "from movies"
                ),
                {"sha": SHA},
            )
    finally:
        engine.dispose()
    with pytest.raises(IntegrityError):
        migrate.downgrade("0002", url=empty_database_url)
    # The whole downgrade is one transaction: nothing was undone.
    assert migrate.status(url=empty_database_url).current == "0025"
    assert _tables(empty_database_url) >= TASTE_TABLES


def test_the_maintenance_class_migration_widens_one_constraint_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0006", url=empty_database_url)
    tables = _tables(empty_database_url)
    insert = text(
        "insert into jobs (kind, job_class, state) values ('db_backup', 'maintenance', 'queued')"
    )
    engine = _sync_engine(empty_database_url)
    try:
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(insert)
        assert migrate.upgrade("0008", url=empty_database_url).current == "0008"
        assert _tables(empty_database_url) == tables
        assert "'maintenance'::text" in _check_definition(empty_database_url, "ck_jobs_job_class")
        with engine.begin() as conn:
            conn.execute(insert)
        # A maintenance job is kept, so the old constraint cannot come back; nothing changes.
        with pytest.raises(IntegrityError):
            migrate.downgrade("0006", url=empty_database_url)
        assert migrate.status(url=empty_database_url).current == "0008"
        with engine.begin() as conn:
            conn.execute(text("delete from jobs"))
    finally:
        engine.dispose()
    assert migrate.downgrade("0006", url=empty_database_url).current == "0006"
    assert "maintenance" not in _check_definition(empty_database_url, "ck_jobs_job_class")
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_removal_migration_widens_two_constraints_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0007", url=empty_database_url)
    tables = _tables(empty_database_url)
    columns = {name: _columns(empty_database_url, name) for name in TASTE_TABLES}
    engine = _sync_engine(empty_database_url)
    movie = text(
        "insert into movies (radarr_id, title, sort_title, radarr_path, has_file, "
        "last_seen_at) values (1, 'M', 'm', '/r/M', true, now())"
    )
    event = text(
        "insert into preference_events (movie_id, action, exposed, context, idempotency_key) "
        "select id, 'remove', '[]', '{}', 'k' from movies"
    )
    exemplar = text(
        "insert into exemplars (movie_id, polarity, weight, source, state, sha256, file_name, "
        "staged_name, ended_at) select id, 'positive', 1, 'seed', 'removed', :sha, :name, "
        "'M.png', now() from movies"
    )
    values = {"sha": SHA, "name": f"{SHA}.png"}
    try:
        with engine.begin() as conn:
            conn.execute(movie)
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(event)
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(exemplar, values)
        assert migrate.upgrade("0008", url=empty_database_url).current == "0008"
        assert _tables(empty_database_url) == tables
        assert {name: _columns(empty_database_url, name) for name in TASTE_TABLES} == columns
        assert "'remove'::text" in _check_definition(
            empty_database_url, "ck_preference_events_action"
        )
        assert "'removed'::text" in _check_definition(empty_database_url, "ck_exemplars_state")
        with engine.begin() as conn:
            conn.execute(event)
            conn.execute(exemplar, values)
        # A remove event and a removed exemplar are kept, so the old constraints cannot come
        # back; nothing changes.
        with pytest.raises(IntegrityError):
            migrate.downgrade("0007", url=empty_database_url)
        assert migrate.status(url=empty_database_url).current == "0008"
        with engine.begin() as conn:
            conn.execute(text("delete from exemplars"))
            conn.execute(text("delete from preference_events"))
    finally:
        engine.dispose()
    assert migrate.downgrade("0007", url=empty_database_url).current == "0007"
    assert "remove" not in _check_definition(empty_database_url, "ck_preference_events_action")
    assert "removed" not in _check_definition(empty_database_url, "ck_exemplars_state")
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_jobs_migration_downgrades_to_the_baseline(empty_database_url: str) -> None:
    migrate.upgrade(url=empty_database_url)
    down = migrate.downgrade("0001", url=empty_database_url)
    assert down.current == "0001"
    assert _tables(empty_database_url) == {"alembic_version", "movies", "artwork"}

    assert migrate.upgrade(url=empty_database_url).at_head


def test_models_and_the_migrated_database_agree(database_url: str) -> None:
    engine = _sync_engine(database_url)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(
                conn, opts={"compare_type": True, "compare_server_default": True}
            )
            assert compare_metadata(context, Base.metadata) == []
    finally:
        engine.dispose()


def _check_constraints(url: str, table: str) -> set[str]:
    engine = _sync_engine(url)
    try:
        with engine.connect() as conn:
            return set(
                conn.execute(
                    text(
                        "select conname from pg_constraint "
                        "where conrelid = cast(:table as regclass) and contype = 'c'"
                    ),
                    {"table": table},
                ).scalars()
            )
    finally:
        engine.dispose()


def _check_definition(url: str, name: str) -> str:
    engine = _sync_engine(url)
    try:
        with engine.connect() as conn:
            return conn.execute(
                text(
                    "select pg_get_constraintdef(oid) from pg_constraint "
                    "where conname = :name and contype = 'c'"
                ),
                {"name": name},
            ).scalar_one()
    finally:
        engine.dispose()


def test_check_constraints_are_in_the_database(database_url: str) -> None:
    # Autogenerate does not compare CHECK constraints, so look for them by name.
    assert _check_constraints(database_url, "artwork") == {
        "ck_artwork_subject_kind",
        "ck_artwork_artwork_kind",
        "ck_artwork_origin",
        "ck_artwork_sha256",
        "ck_artwork_file_name",
        "ck_artwork_size_bytes",
    }
    assert _check_constraints(database_url, "jobs") == {"ck_jobs_job_class", "ck_jobs_state"}
    assert _check_constraints(database_url, "job_events") == {"ck_job_events_type"}
    assert _check_constraints(database_url, "worker_gpu") == {"ck_worker_gpu_one_row"}
    assert _check_constraints(database_url, "poster_runs") == {
        "ck_poster_runs_subject_kind",
        "ck_poster_runs_state",
        "ck_poster_runs_run_folder",
        "ck_poster_runs_profile_sha256",
        "ck_poster_runs_run_type",
        "ck_poster_runs_masked_ranked",
    }
    assert _check_constraints(database_url, "run_candidates") == {
        "ck_run_candidates_sha256",
        "ck_run_candidates_source_file",
        "ck_run_candidates_provider",
        "ck_run_candidates_provider_meta",
    }
    assert _check_constraints(database_url, "deployments") == {
        "ck_deployments_subject_kind",
        "ck_deployments_artwork_kind",
        "ck_deployments_action",
        "ck_deployments_initiated_by",
        "ck_deployments_previous_origin",
        "ck_deployments_new_sha256",
        "ck_deployments_previous_sha256",
        "ck_deployments_new_file",
        "ck_deployments_file_name",
        "ck_deployments_backup_file",
        "ck_deployments_restores",
        "ck_deployments_provider",
        "ck_deployments_provider_meta",
        "ck_deployments_run_type",
    }
    assert _check_definition(database_url, "ck_artwork_origin") == (
        "CHECK ((origin = ANY (ARRAY['library'::text, 'marquee'::text])))"
    )
    assert _check_constraints(database_url, "preference_events") == {
        "ck_preference_events_subject_kind",
        "ck_preference_events_action",
        "ck_preference_events_revokes",
        "ck_preference_events_chosen_sha256",
        "ck_preference_events_profile_sha256",
        "ck_preference_events_chosen_source_file",
        "ck_preference_events_pick_source_file",
        "ck_preference_events_exposed",
        "ck_preference_events_context",
        "ck_preference_events_idempotency_key",
    }
    assert _check_constraints(database_url, "exemplars") == {
        "ck_exemplars_subject_kind",
        "ck_exemplars_polarity",
        "ck_exemplars_weight",
        "ck_exemplars_source",
        "ck_exemplars_state",
        "ck_exemplars_event",
        "ck_exemplars_feedback_file",
        "ck_exemplars_staged",
        "ck_exemplars_ended",
        "ck_exemplars_ended_by",
        "ck_exemplars_sha256",
        "ck_exemplars_file_name",
        "ck_exemplars_staged_name",
        "ck_exemplars_source_file",
        "ck_exemplars_provider",
    }
    assert _check_constraints(database_url, "taste_profiles") == {
        "ck_taste_profiles_sha256",
        "ck_taste_profiles_revision",
        "ck_taste_profiles_source",
        "ck_taste_profiles_counts",
        "ck_taste_profiles_positive_movie_ids",
        "ck_taste_profiles_file_name",
    }
    assert _check_constraints(database_url, "accounts") == {"ck_accounts_one_row"}


def test_the_job_indexes_are_in_the_database(database_url: str) -> None:
    engine = _sync_engine(database_url)
    try:
        with engine.connect() as conn:
            indexes = dict(
                conn.execute(
                    text("select indexname, indexdef from pg_indexes where tablename = 'jobs'")
                ).all()
            )
    finally:
        engine.dispose()
    assert "UNIQUE" in indexes["ix_jobs_dedupe_key_active"]
    assert "WHERE (state = ANY" in indexes["ix_jobs_dedupe_key_active"]
    assert "priority DESC, id" in indexes["ix_jobs_claim"]
    assert "WHERE (state = 'queued'" in indexes["ix_jobs_claim"]
    assert "parent_id" in indexes["ix_jobs_parent_id"]


def _indexes(url: str, table: str) -> dict[str, str]:
    engine = _sync_engine(url)
    try:
        with engine.connect() as conn:
            return dict(
                conn.execute(
                    text("select indexname, indexdef from pg_indexes where tablename = :t"),
                    {"t": table},
                ).all()
            )
    finally:
        engine.dispose()


def test_the_run_and_deployment_indexes_are_in_the_database(database_url: str) -> None:
    runs = _indexes(database_url, "poster_runs")
    assert "(movie_id)" in runs["ix_poster_runs_movie_id"]
    assert "UNIQUE" in runs["uq_poster_runs_job_id"]
    candidates = _indexes(database_url, "run_candidates")
    assert "(run_id)" in candidates["ix_run_candidates_run_id"]
    assert "UNIQUE" in candidates["uq_run_candidates_run_id_source_file"]
    assert "UNIQUE" in candidates["ix_run_candidates_pick"]
    assert "WHERE is_pick" in candidates["ix_run_candidates_pick"]
    deployments = _indexes(database_url, "deployments")
    assert "(movie_id)" in deployments["ix_deployments_movie_id"]
    assert "UNIQUE" in deployments["uq_deployments_job_id"]


def test_the_taste_indexes_are_in_the_database(database_url: str) -> None:
    events = _indexes(database_url, "preference_events")
    assert "(movie_id)" in events["ix_preference_events_movie_id"]
    assert "(run_id)" in events["ix_preference_events_run_id"]
    assert "UNIQUE" in events["uq_preference_events_idempotency_key"]
    assert "UNIQUE" in events["uq_preference_events_revokes_event_id"]
    exemplars = _indexes(database_url, "exemplars")
    assert "(movie_id)" in exemplars["ix_exemplars_movie_id"]
    assert "(event_id)" in exemplars["ix_exemplars_event_id"]
    positive = exemplars["ix_exemplars_active_positive"]
    assert "UNIQUE" in positive and "(movie_id)" in positive
    assert "WHERE ((state = 'active'::text) AND (polarity = 'positive'::text))" in positive
    content = exemplars["ix_exemplars_active_content"]
    assert "UNIQUE" in content and "(movie_id, polarity, sha256)" in content
    assert "WHERE (state = 'active'::text)" in content
    profiles = _indexes(database_url, "taste_profiles")
    assert "UNIQUE" in profiles["uq_taste_profiles_sha256"]
    assert "UNIQUE" in profiles["ix_taste_profiles_active"]
    assert "WHERE is_active" in profiles["ix_taste_profiles_active"]


def test_the_taste_code_columns_exist(database_url: str) -> None:
    engine = _sync_engine(database_url)
    try:
        with engine.connect() as conn:
            columns = {column["name"] for column in inspect(conn).get_columns("movies")}
    finally:
        engine.dispose()
    assert columns >= TASTE_COLUMNS


def test_every_timestamp_column_is_timestamptz(database_url: str) -> None:
    engine = _sync_engine(database_url)
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "select table_name, column_name, data_type from information_schema.columns "
                    "where table_schema = 'public' and column_name like '%\\_at'"
                )
            ).all()
    finally:
        engine.dispose()
    assert rows
    assert {row.data_type for row in rows} == {"timestamp with time zone"}


def _poster_file_name(url: str) -> object:
    engine = _sync_engine(url)
    try:
        with engine.connect() as conn:
            return conn.execute(
                text("select value from app_settings where key = 'poster_file_name'")
            ).scalar()
    finally:
        engine.dispose()


def test_the_poster_name_migration_names_a_new_installations_posters_after_the_movie_file(
    empty_database_url: str,
) -> None:
    migrate.upgrade(url=empty_database_url)
    assert _poster_file_name(empty_database_url) == "{filename}"
    assert migrate.downgrade("0015", url=empty_database_url).current == "0015"
    assert _poster_file_name(empty_database_url) is None


def test_the_poster_name_migration_keeps_poster_for_an_installation_with_movies(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0015", url=empty_database_url)
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into movies (radarr_id, title, sort_title, radarr_path, has_file, "
                    "last_seen_at) values (1, 'M', 'm', '/r/M', true, now())"
                )
            )
    finally:
        engine.dispose()
    assert migrate.upgrade(url=empty_database_url).current == "0025"
    assert _poster_file_name(empty_database_url) == "poster"


def test_the_poster_name_migration_leaves_a_saved_value_alone(empty_database_url: str) -> None:
    migrate.upgrade("0015", url=empty_database_url)
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into app_settings (key, value) "
                    "values ('poster_file_name', '\"cover\"'::jsonb)"
                )
            )
    finally:
        engine.dispose()
    migrate.upgrade(url=empty_database_url)
    assert _poster_file_name(empty_database_url) == "cover"


def test_the_next_revision_is_numbered_after_the_newest() -> None:
    assert migrate._next_revision_id() == "0026"


def test_the_poster_recovery_migration_widens_deployment_action_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0019", url=empty_database_url)
    engine = _sync_engine(empty_database_url)
    movie = text(
        "insert into movies (radarr_id, title, sort_title, radarr_path, has_file, "
        "last_seen_at) values (1, 'M', 'm', '/r/M', true, now())"
    )
    recover_row = text(
        "insert into deployments (movie_id, artwork_kind, action, initiated_by, file_name, "
        "new_sha256, new_size_bytes) select id, 'poster', 'recover', 'owner', 'poster.jpg', "
        ":sha, 10 from movies"
    )
    try:
        with engine.begin() as conn:
            conn.execute(movie)
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(recover_row, {"sha": SHA})
        assert migrate.upgrade("0020", url=empty_database_url).current == "0020"
        assert "'recover'::text" in _check_definition(empty_database_url, "ck_deployments_action")
        with engine.begin() as conn:
            conn.execute(recover_row, {"sha": SHA})
            conn.execute(
                text(
                    "insert into app_settings (key, value) "
                    "values ('poster_recovery_interval_hours', '12'::jsonb)"
                )
            )
            conn.execute(
                text(
                    "insert into job_schedules (name, next_due_at) "
                    "values ('poster_recovery', now())"
                )
            )
        with pytest.raises(IntegrityError):
            migrate.downgrade("0019", url=empty_database_url)
        assert migrate.status(url=empty_database_url).current == "0020"
        with engine.begin() as conn:
            conn.execute(text("delete from deployments"))
        assert migrate.downgrade("0019", url=empty_database_url).current == "0019"
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text(
                        "select count(*) from app_settings "
                        "where key = 'poster_recovery_interval_hours'"
                    )
                ).scalar_one()
                == 0
            )
            assert (
                conn.execute(
                    text("select count(*) from job_schedules where name = 'poster_recovery'")
                ).scalar_one()
                == 0
            )
    finally:
        engine.dispose()
    assert "recover" not in _check_definition(empty_database_url, "ck_deployments_action")
    assert migrate.upgrade(url=empty_database_url).at_head


def _setup_completed_at(url: str) -> object:
    engine = _sync_engine(url)
    try:
        with engine.connect() as conn:
            return conn.execute(
                text("select value from app_settings where key = 'setup_completed_at'")
            ).scalar()
    finally:
        engine.dispose()


def test_the_account_migration_leaves_a_new_installation_to_the_setup_pages(
    empty_database_url: str,
) -> None:
    migrate.upgrade(url=empty_database_url)
    assert _setup_completed_at(empty_database_url) is None
    engine = _sync_engine(empty_database_url)
    row = text("insert into accounts (id, username, password_hash) values (:id, 'o', 'h')")
    try:
        with engine.begin() as conn:
            conn.execute(row, {"id": 1})
        # One account, ever: the table holds row 1 and nothing else.
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(row, {"id": 2})
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(row, {"id": 1})
    finally:
        engine.dispose()
    assert migrate.downgrade("0022", url=empty_database_url).current == "0022"
    engine = _sync_engine(empty_database_url)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("select to_regclass('accounts')")).scalar() is None
    finally:
        engine.dispose()


def test_the_account_migration_marks_an_installation_with_movies_set_up(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0022", url=empty_database_url)
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into movies (radarr_id, title, sort_title, radarr_path, has_file, "
                    "last_seen_at) values (1, 'M', 'm', '/r/M', true, now())"
                )
            )
    finally:
        engine.dispose()
    assert migrate.upgrade(url=empty_database_url).current == "0025"
    completed = _setup_completed_at(empty_database_url)
    assert isinstance(completed, str)
    assert datetime.fromisoformat(completed).utcoffset() == timedelta(0)
    assert migrate.downgrade("0022", url=empty_database_url).current == "0022"
    assert _setup_completed_at(empty_database_url) is None


# ── Constraints ───────────────────────────────────────────────────────────


async def _flush_fails(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_defaults_fill_in(db_session: AsyncSession) -> None:
    movie = _movie()
    db_session.add(movie)
    await db_session.flush()
    await db_session.refresh(movie)
    assert movie.genres == []
    assert movie.is_present is True
    assert movie.created_at.tzinfo is not None
    assert movie.updated_at.tzinfo is not None


async def test_radarr_id_is_unique(db_session: AsyncSession) -> None:
    await _flush_fails(db_session, _movie(1), _movie(1, title="Again"))


async def test_tmdb_id_is_not_unique(db_session: AsyncSession) -> None:
    db_session.add_all([_movie(1, tmdb_id=603), _movie(2, tmdb_id=603)])
    await db_session.flush()


@pytest.mark.parametrize(
    "values",
    [
        {"subject_kind": "series"},
        {"artwork_kind": "backdrop"},
        {"origin": "deployed"},
        {"origin": "policy"},
        {"sha256": "not-a-digest"},
        {"sha256": "A" * 64},
        {"file_name": "folder/poster.jpg"},
        {"file_name": ".."},
        {"file_name": ""},
        {"size_bytes": -1},
    ],
)
async def test_artwork_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    movie = _movie()
    db_session.add(movie)
    await db_session.flush()
    await _flush_fails(db_session, _poster(movie.id, **values))


async def test_one_poster_per_movie(db_session: AsyncSession) -> None:
    movie = _movie()
    db_session.add(movie)
    await db_session.flush()
    await _flush_fails(db_session, _poster(movie.id), _poster(movie.id, file_name="other.jpg"))


async def test_artwork_needs_its_movie(db_session: AsyncSession) -> None:
    await _flush_fails(db_session, _poster(9999))


async def test_artwork_goes_with_its_movie(
    db_engine: AsyncEngine, db_session: AsyncSession
) -> None:
    movie = _movie()
    db_session.add(movie)
    await db_session.flush()
    db_session.add(_poster(movie.id))
    await db_session.commit()

    async with db_engine.begin() as conn:
        await conn.execute(text("delete from movies"))
        remaining = (await conn.execute(text("select count(*) from artwork"))).scalar_one()
    assert remaining == 0


async def test_artwork_accepts_origin_marquee(db_session: AsyncSession) -> None:
    movie = _movie()
    db_session.add(movie)
    await db_session.flush()
    db_session.add(_poster(movie.id, origin="marquee"))
    await db_session.flush()


# ── Runs, candidates, and deployments ─────────────────────────────────────


def _run(movie_id: int, **values: object) -> PosterRun:
    defaults: dict[str, object] = {
        "movie_id": movie_id,
        "state": "running",
        "run_folder": "00000001-movie",
        "started_at": _now(),
    }
    return PosterRun(**{**defaults, **values})


def _candidate(run_id: int, **values: object) -> RunCandidate:
    defaults: dict[str, object] = {"run_id": run_id, "source_file": "a.jpg"}
    return RunCandidate(**{**defaults, **values})


def _deployment(movie_id: int, **values: object) -> Deployment:
    defaults: dict[str, object] = {
        "movie_id": movie_id,
        "artwork_kind": "poster",
        "action": "deploy",
        "initiated_by": "owner",
        "file_name": "poster.jpg",
        "new_sha256": SHA,
        "new_size_bytes": 10,
    }
    return Deployment(**{**defaults, **values})


async def _with_movie(session: AsyncSession) -> Movie:
    movie = _movie()
    session.add(movie)
    await session.flush()
    return movie


async def test_run_defaults_fill_in(db_session: AsyncSession) -> None:
    movie = await _with_movie(db_session)
    run = _run(movie.id)
    db_session.add(run)
    await db_session.flush()
    await db_session.refresh(run)
    assert run.subject_kind == "movie"
    assert run.job_id is None
    assert run.masked is False
    assert run.residual_id is None
    candidate = _candidate(run.id)
    db_session.add(candidate)
    await db_session.flush()
    await db_session.refresh(candidate)
    assert candidate.is_pick is False


@pytest.mark.parametrize(
    "values",
    [
        {"subject_kind": "series"},
        {"state": "queued"},
        {"run_folder": "runs/00000001-movie"},
        {"run_folder": ".."},
        {"run_folder": ""},
        {"profile_sha256": "abc"},
    ],
)
async def test_run_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    movie = await _with_movie(db_session)
    await _flush_fails(db_session, _run(movie.id, **values))


async def test_a_job_has_at_most_one_run(db_session: AsyncSession) -> None:
    movie = await _with_movie(db_session)
    await db_session.execute(
        text(
            "insert into jobs (id, kind, job_class, state) values (5, 'poster_run', 'gpu', 'running')"
        )
    )
    await _flush_fails(db_session, _run(movie.id, job_id=5), _run(movie.id, job_id=5))


async def test_a_candidate_file_appears_once_per_run(db_session: AsyncSession) -> None:
    movie = await _with_movie(db_session)
    run = _run(movie.id)
    db_session.add(run)
    await db_session.flush()
    db_session.add_all(
        [_candidate(run.id, source_file="a.jpg"), _candidate(run.id, source_file="b.jpg")]
    )
    await db_session.flush()
    await _flush_fails(db_session, _candidate(run.id, source_file="a.jpg"))


async def test_a_run_has_one_pick(db_session: AsyncSession) -> None:
    movie = await _with_movie(db_session)
    run = _run(movie.id)
    db_session.add(run)
    await db_session.flush()
    await _flush_fails(
        db_session,
        _candidate(run.id, source_file="a.jpg", is_pick=True),
        _candidate(run.id, source_file="b.jpg", is_pick=True),
    )


@pytest.mark.parametrize(
    "values",
    [
        {"sha256": "nope"},
        {"source_file": "dir/a.jpg"},
        {"source_file": ""},
    ],
)
async def test_candidate_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    movie = await _with_movie(db_session)
    run = _run(movie.id)
    db_session.add(run)
    await db_session.flush()
    await _flush_fails(db_session, _candidate(run.id, **values))


async def test_candidates_go_with_their_run_and_runs_stay_with_their_movie(
    db_engine: AsyncEngine, db_session: AsyncSession
) -> None:
    movie = await _with_movie(db_session)
    run = _run(movie.id)
    db_session.add(run)
    await db_session.flush()
    db_session.add(_candidate(run.id))
    await db_session.commit()

    async with db_engine.begin() as conn:
        await conn.execute(text("delete from poster_runs"))
        remaining = (await conn.execute(text("select count(*) from run_candidates"))).scalar_one()
    assert remaining == 0

    db_session.add(_run(movie.id))
    await db_session.commit()
    with pytest.raises(IntegrityError):
        async with db_engine.begin() as conn:
            await conn.execute(text("delete from movies"))


@pytest.mark.parametrize(
    "values",
    [
        {"subject_kind": "series"},
        {"artwork_kind": "backdrop"},
        {"action": "heal"},
        {"initiated_by": "schedule"},
        {"previous_origin": "tmdb"},
        {"new_sha256": "x"},
        {"previous_sha256": "x"},
        {"new_sha256": None},
        {"new_size_bytes": None},
        {"file_name": "a/poster.jpg"},
        {"backup_file": "/abs/x.jpg"},
        {"backup_file": "posters/../x.jpg"},
        {"backup_file": ""},
        {"action": "restore"},
    ],
)
async def test_deployment_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    movie = await _with_movie(db_session)
    await _flush_fails(db_session, _deployment(movie.id, **values))


async def test_a_restore_names_the_row_it_undoes(db_session: AsyncSession) -> None:
    movie = await _with_movie(db_session)
    deploy = _deployment(movie.id, backup_file="posters/1/" + SHA + ".jpg", previous_sha256=SHA)
    db_session.add(deploy)
    await db_session.flush()
    restore = _deployment(
        movie.id,
        action="restore",
        restores_deployment_id=deploy.id,
        new_sha256=None,
        new_size_bytes=None,
    )
    db_session.add(restore)
    await db_session.flush()
    await _flush_fails(db_session, _deployment(movie.id, restores_deployment_id=deploy.id))


async def test_a_job_writes_at_most_one_deployment(db_session: AsyncSession) -> None:
    movie = await _with_movie(db_session)
    await db_session.execute(
        text(
            "insert into jobs (id, kind, job_class, state) values (7, 'poster_deploy', 'media_write', 'running')"
        )
    )
    await _flush_fails(db_session, _deployment(movie.id, job_id=7), _deployment(movie.id, job_id=7))


# ── Taste ─────────────────────────────────────────────────────────────────


def _event(movie_id: int, **values: object) -> PreferenceEvent:
    defaults: dict[str, object] = {
        "movie_id": movie_id,
        "action": "approval",
        "exposed": [],
        "context": {},
        "idempotency_key": "k1",
    }
    return PreferenceEvent(**{**defaults, **values})


def _exemplar(movie_id: int, **values: object) -> Exemplar:
    defaults: dict[str, object] = {
        "movie_id": movie_id,
        "polarity": "positive",
        "weight": 1.0,
        "source": "seed",
        "state": "active",
        "sha256": SHA,
        "file_name": f"{SHA}.png",
        "staged_name": "Movie (2000).png",
    }
    return Exemplar(**{**defaults, **values})


def _profile(**values: object) -> TasteProfile:
    defaults: dict[str, object] = {
        "sha256": SHA,
        "revision": "b" * 64,
        "source": "seed",
        "positives": 1,
        "negatives": 0,
        "positive_movie_ids": [1],
        "file_name": f"{SHA}.npz",
    }
    return TasteProfile(**{**defaults, **values})


@pytest.mark.parametrize(
    "values",
    [
        {"subject_kind": "series"},
        {"action": "hate"},
        {"action": "revoke"},
        {"chosen_sha256": "x"},
        {"profile_sha256": "x"},
        {"chosen_source_file": "a/b.jpg"},
        {"pick_source_file": ".."},
        {"exposed": {}},
        {"exposed": [{}] * 101},
        {"context": []},
        {"idempotency_key": ""},
        {"idempotency_key": "k" * 161},
    ],
)
async def test_event_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    movie = await _with_movie(db_session)
    await _flush_fails(db_session, _event(movie.id, **values))


async def test_events_are_keyed_once_and_revoked_once(db_session: AsyncSession) -> None:
    movie = await _with_movie(db_session)
    first = _event(movie.id, exposed=[{}] * 100)
    db_session.add(first)
    await db_session.flush()
    db_session.add(
        _event(movie.id, idempotency_key="k2", action="revoke", revokes_event_id=first.id)
    )
    await db_session.flush()
    await _flush_fails(
        db_session,
        _event(movie.id, idempotency_key="k3", action="revoke", revokes_event_id=first.id),
    )
    movie = await _with_movie(db_session)
    db_session.add(_event(movie.id))
    await db_session.flush()
    await _flush_fails(db_session, _event(movie.id))


@pytest.mark.parametrize(
    "values",
    [
        {"polarity": "neutral"},
        {"weight": 0.0},
        {"weight": 1.5},
        {"source": "library"},
        {"state": "pending"},
        {"source": "feedback"},  # a feedback exemplar names its event and TMDB file
        {"source_file": "a.jpg"},  # a seed exemplar has no TMDB file
        {"staged_name": None},  # a positive has a staged name
        {"polarity": "negative"},  # a negative has none
        {"state": "superseded"},  # an ended one says when
        {"ended_at": datetime(2026, 1, 1, tzinfo=UTC)},  # an active one has not ended
        {"sha256": "x"},
        {"file_name": "a/b.png"},
        {"staged_name": "x/Movie (2000).png"},
    ],
)
async def test_exemplar_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    movie = await _with_movie(db_session)
    await _flush_fails(db_session, _exemplar(movie.id, **values))


async def test_one_active_positive_per_movie_and_one_active_row_per_image(
    db_session: AsyncSession,
) -> None:
    movie = await _with_movie(db_session)
    db_session.add(_exemplar(movie.id))
    await db_session.flush()
    await _flush_fails(db_session, _exemplar(movie.id, sha256="c" * 64))

    movie = await _with_movie(db_session)
    old = _exemplar(movie.id, state="superseded", ended_at=_now())
    db_session.add_all([_exemplar(movie.id), old])
    await db_session.flush()
    db_session.add(_exemplar(movie.id, polarity="negative", staged_name=None))  # other polarity
    await db_session.flush()
    await _flush_fails(db_session, _exemplar(movie.id, polarity="negative", staged_name=None))


@pytest.mark.parametrize(
    "values",
    [
        {"sha256": "x"},
        {"revision": "x"},
        {"source": "library"},
        {"positives": -1},
        {"positive_movie_ids": {}},
        {"file_name": "profiles/x.npz"},
    ],
)
async def test_profile_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    await _flush_fails(db_session, _profile(**values))


async def test_one_active_profile_and_one_row_per_file(db_session: AsyncSession) -> None:
    db_session.add_all([_profile(is_active=True), _profile(sha256="c" * 64)])
    await db_session.flush()
    await _flush_fails(db_session, _profile(sha256="d" * 64, is_active=True))
    db_session.add(_profile())
    await db_session.flush()
    await _flush_fails(db_session, _profile())


# ── Residual trainings and blind evaluations (0006) ───────────────────────


def _training(**values: object) -> ResidualTraining:
    defaults: dict[str, object] = {
        "profile_sha256": SHA,
        "outcome": "no_change",
        "reason": "insufficient_evidence",
        "subjects": 1,
        "pairs": 1,
        "events": 1,
        "evidence_digest": "b" * 64,
        "report": {"outcome": "no_change"},
    }
    return ResidualTraining(**{**defaults, **values})


def _activated(sha: str = "c" * 64, **values: object) -> ResidualTraining:
    return _training(outcome="activate", artifact_sha256=sha, file_name=f"{sha}.npz", **values)


@pytest.mark.parametrize(
    "values",
    [
        {"outcome": "maybe"},
        {"subjects": -1},
        {"profile_sha256": "x"},
        {"evidence_digest": "x"},
        {"outcome": "activate"},  # an activation keeps an artifact
        {"artifact_sha256": "c" * 64, "file_name": f"{'c' * 64}.npz"},  # only an activation
        {"is_active": True},  # only a row with an artifact
    ],
)
async def test_training_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    await _flush_fails(db_session, _training(**values))


async def test_an_artifact_is_named_by_its_hash_and_one_is_active(
    db_session: AsyncSession,
) -> None:
    await _flush_fails(
        db_session, _training(outcome="activate", artifact_sha256="c" * 64, file_name="x.npz")
    )
    db_session.add_all([_activated(is_active=True), _activated("d" * 64)])
    await db_session.flush()
    await _flush_fails(db_session, _activated("e" * 64, is_active=True))
    db_session.add(_activated())
    await db_session.flush()
    await _flush_fails(db_session, _activated())  # one row per artifact


def _evaluation(**values: object) -> Evaluation:
    defaults: dict[str, object] = {
        "profile_sha256": SHA,
        "scorer": "weighted",
        "movies": 2,
        "queued": 2,
    }
    return Evaluation(**{**defaults, **values})


def _result(evaluation_id: int, movie_id: int, **values: object) -> EvaluationResult:
    defaults: dict[str, object] = {
        "evaluation_id": evaluation_id,
        "movie_id": movie_id,
        "exemplar_source": "seed",
        "outcome": "ranked",
        "match_file": "a.jpg",
        "rank": 2,
        "ranked_count": 5,
        "card": 1,
        "cards": 3,
        "pick_is_match": False,
        "same_design": True,
    }
    return EvaluationResult(**{**defaults, **values})


@pytest.mark.parametrize(
    "values",
    [
        {"scorer": "neural"},
        {"queued": 3},
        {"movies": -1},
        {"profile_sha256": "x"},
    ],
)
async def test_evaluation_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    await _flush_fails(db_session, _evaluation(**values))


@pytest.mark.parametrize(
    "values",
    [
        {"subject_kind": "series"},
        {"outcome": "lost"},
        {"exemplar_source": "library"},
        {"rank": 6},  # past the ranked count
        {"card": None},
        {"pick_is_match": None},
        {"match_file": None},  # a ranked match names its file
        {"outcome": "not_offered"},  # which names none
        {"match_sha256": "x"},
        {"match_cosine": 1.5},
    ],
)
async def test_result_checks_hold(db_session: AsyncSession, values: dict[str, object]) -> None:
    movie = await _with_movie(db_session)
    evaluation = _evaluation()
    db_session.add(evaluation)
    await db_session.flush()
    await _flush_fails(db_session, _result(evaluation.id, movie.id, **values))


async def test_a_result_outlives_its_run_and_goes_with_its_evaluation(
    db_session: AsyncSession,
) -> None:
    movie = await _with_movie(db_session)
    run = _run(movie.id, masked=True)
    evaluation = _evaluation()
    db_session.add_all([run, evaluation])
    await db_session.flush()
    result = _result(evaluation.id, movie.id, run_id=run.id)
    db_session.add(result)
    await db_session.flush()
    await _flush_fails(db_session, _result(evaluation.id, movie.id))  # one per movie
    movie = await _with_movie(db_session)
    run = _run(movie.id, masked=True)
    evaluation = _evaluation()
    db_session.add_all([run, evaluation])
    await db_session.flush()
    result = _result(evaluation.id, movie.id, run_id=run.id)
    db_session.add(result)
    await db_session.flush()
    result_id = result.id
    await db_session.delete(run)
    await db_session.flush()
    db_session.expire_all()
    kept = await db_session.get(EvaluationResult, result_id)
    assert kept is not None and kept.run_id is None and kept.rank == 2
    await db_session.delete(evaluation)
    await db_session.flush()
    db_session.expire_all()
    assert await db_session.get(EvaluationResult, result_id) is None


def test_the_connections_migration_adds_one_table_and_downgrades(empty_database_url: str) -> None:
    migrate.upgrade("0008", url=empty_database_url)
    tables = _tables(empty_database_url)
    assert migrate.upgrade("0009", url=empty_database_url).current == "0009"
    assert _tables(empty_database_url) == tables | {"connections"}
    assert _columns(empty_database_url, "connections") == {
        "id",
        "kind",
        "name",
        "address",
        "secret",
        "secret_hint",
        "checked_at",
        "status",
        "detail",
        "app_version",
        "folders",
        "created_at",
        "updated_at",
    }
    assert "'radarr'::text" in _check_definition(empty_database_url, "ck_connections_kind")
    assert "'key_refused'::text" in _check_definition(empty_database_url, "ck_connections_status")
    assert migrate.downgrade("0008", url=empty_database_url).current == "0008"
    assert _tables(empty_database_url) == tables
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_settings_migration_adds_one_table_and_downgrades(empty_database_url: str) -> None:
    migrate.upgrade("0009", url=empty_database_url)
    tables = _tables(empty_database_url)
    assert migrate.upgrade("0010", url=empty_database_url).current == "0010"
    assert _tables(empty_database_url) == tables | {"app_settings"}
    assert _columns(empty_database_url, "app_settings") == {"key", "value", "updated_at"}
    assert migrate.downgrade("0009", url=empty_database_url).current == "0009"
    assert _tables(empty_database_url) == tables
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_evaluation_engine_migration_adds_one_column_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0010", url=empty_database_url)
    before = _columns(empty_database_url, "evaluations")
    assert migrate.upgrade("0011", url=empty_database_url).current == "0011"
    assert _columns(empty_database_url, "evaluations") == before | {"engine"}
    assert migrate.downgrade("0010", url=empty_database_url).current == "0010"
    assert _columns(empty_database_url, "evaluations") == before
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_notifications_migration_adds_three_tables_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0011", url=empty_database_url)
    tables = _tables(empty_database_url)
    assert migrate.upgrade("0012", url=empty_database_url).current == "0012"
    added = {"notification_targets", "notifications", "notification_watch"}
    assert _tables(empty_database_url) == tables | added
    assert "address" in _columns(empty_database_url, "notification_targets")
    assert migrate.downgrade("0011", url=empty_database_url).current == "0011"
    assert _tables(empty_database_url) == tables
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_health_check_migration_adds_one_table_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0012", url=empty_database_url)
    tables = _tables(empty_database_url)
    assert migrate.upgrade("0013", url=empty_database_url).current == "0013"
    assert _tables(empty_database_url) == tables | {"health_checks"}
    assert migrate.downgrade("0012", url=empty_database_url).current == "0012"
    assert _tables(empty_database_url) == tables
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_webhook_only_migration_deletes_other_kinds_and_narrows_the_check(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0013", url=empty_database_url)
    engine = create_engine(empty_database_url, poolclass=pool.NullPool)
    try:
        with engine.begin() as conn:
            for kind in ("discord", "webhook"):
                conn.execute(
                    text(
                        "INSERT INTO notification_targets (kind, address, hint) "
                        "VALUES (:kind, '\\x00', '')"
                    ),
                    {"kind": kind},
                )
        assert migrate.upgrade(url=empty_database_url).current == "0025"
        with engine.connect() as conn:
            kinds = conn.execute(text("SELECT kind FROM notification_targets")).scalars().all()
        assert kinds == ["webhook"]
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO notification_targets (kind, address, hint) "
                    "VALUES ('discord', '\\x00', '')"
                )
            )
        assert migrate.downgrade("0013", url=empty_database_url).current == "0013"
        assert migrate.upgrade(url=empty_database_url).at_head
    finally:
        engine.dispose()


def test_the_activity_migration_adds_dismissal_and_the_gpu_row_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0014", url=empty_database_url)
    assert "worker_gpu" not in _tables(empty_database_url)
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            job_id = conn.execute(
                text(
                    "insert into jobs (kind, job_class, state) "
                    "values ('library_sync', 'network', 'failed') returning id"
                )
            ).scalar_one()
        assert migrate.upgrade(url=empty_database_url).current == "0025"
        assert "dismissed_at" in _columns(empty_database_url, "jobs")
        with engine.begin() as conn:
            conn.execute(text("update jobs set dismissed_at = now()"))
            conn.execute(
                text("insert into job_events (job_id, type) values (:id, 'dismissed')"),
                {"id": job_id},
            )
            conn.execute(text("insert into worker_gpu (loaded) values (false)"))
        # One row only.
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text("insert into worker_gpu (id, loaded) values (2, true)"))
        # A dismissed event is kept, so the old check cannot come back; nothing changes.
        with pytest.raises(IntegrityError):
            migrate.downgrade("0014", url=empty_database_url)
        assert migrate.status(url=empty_database_url).current == "0025"
        with engine.begin() as conn:
            conn.execute(text("delete from job_events"))
    finally:
        engine.dispose()
    assert migrate.downgrade("0014", url=empty_database_url).current == "0014"
    assert "dismissed_at" not in _columns(empty_database_url, "jobs")
    assert "worker_gpu" not in _tables(empty_database_url)
    assert "dismissed" not in _check_definition(empty_database_url, "ck_job_events_type")
    assert migrate.upgrade(url=empty_database_url).at_head


def _text_profiles(url: str) -> list[tuple[str, str, bool, dict, bool]]:
    engine = _sync_engine(url)
    try:
        with engine.connect() as conn:
            return [
                tuple(row)
                for row in conn.execute(
                    text(
                        "select key, name, builtin, rules, is_active from text_profiles order by id"
                    )
                )
            ]
    finally:
        engine.dispose()


def _engine_text_rows(url: str) -> dict[str, object]:
    engine = _sync_engine(url)
    try:
        with engine.connect() as conn:
            return dict(
                conn.execute(
                    text("select key, value from app_settings where key like 'engine_text_%'")
                ).all()
            )
    finally:
        engine.dispose()


def _save_text_mode(url: str, mode: str, allowed: list[str]) -> None:
    engine = _sync_engine(url)
    try:
        with engine.begin() as conn:
            for key, value in (("engine_text_mode", mode), ("engine_text_allowed", allowed)):
                conn.execute(
                    text(
                        "insert into app_settings (key, value) values (:key, cast(:value as jsonb))"
                    ),
                    {"key": key, "value": json.dumps(value)},
                )
    finally:
        engine.dispose()


BUILT_INS = [
    ("title_only", "Title only", True, {"title": "required"}, True),
    ("textless", "Textless", True, {}, False),
]


def test_the_text_profiles_migration_adds_the_built_ins_with_title_only_active(
    empty_database_url: str,
) -> None:
    migrate.upgrade(url=empty_database_url)
    assert _text_profiles(empty_database_url) == BUILT_INS
    engine = _sync_engine(empty_database_url)
    try:
        # Only one row can be active, and a name is unique without regard to case.
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text("update text_profiles set is_active = true"))
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text("insert into text_profiles (key, name) values ('custom-9', 'TITLE ONLY')")
            )
    finally:
        engine.dispose()


def test_the_text_profiles_migration_turns_a_saved_custom_mode_into_the_active_profile(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0016", url=empty_database_url)
    _save_text_mode(empty_database_url, "custom", ["studio"])
    assert migrate.upgrade(url=empty_database_url).current == "0025"
    found = _text_profiles(empty_database_url)
    assert found[:2] == [(*BUILT_INS[0][:4], False), BUILT_INS[1]]
    assert found[2] == (
        "custom-3",
        "Title and studio",
        False,
        {"title": "required", "studio": "optional"},
        True,
    )
    assert _engine_text_rows(empty_database_url) == {}
    # The downgrade puts back what the old store can hold.
    assert migrate.downgrade("0016", url=empty_database_url).current == "0016"
    assert _engine_text_rows(empty_database_url) == {
        "engine_text_mode": "custom",
        "engine_text_allowed": ["studio"],
    }
    assert "text_profiles" not in _tables(empty_database_url)
    assert migrate.upgrade(url=empty_database_url).at_head
    assert _text_profiles(empty_database_url)[2][1] == "Title and studio"


def test_the_text_profiles_migration_leaves_title_only_for_a_saved_title_only(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0016", url=empty_database_url)
    _save_text_mode(empty_database_url, "title_only", [])
    migrate.upgrade(url=empty_database_url)
    assert _text_profiles(empty_database_url) == BUILT_INS
    assert _engine_text_rows(empty_database_url) == {}


def test_the_text_profiles_downgrade_saves_nothing_it_cannot_hold(
    empty_database_url: str,
) -> None:
    migrate.upgrade(url=empty_database_url)
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("update text_profiles set is_active = false"))
            conn.execute(text("update text_profiles set is_active = true where key = 'textless'"))
    finally:
        engine.dispose()
    assert migrate.downgrade("0016", url=empty_database_url).current == "0016"
    assert _engine_text_rows(empty_database_url) == {}
    migrate.upgrade(url=empty_database_url)
    assert _text_profiles(empty_database_url) == BUILT_INS


def _insert_run_with_candidate(url: str) -> None:
    engine = _sync_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into movies (id, radarr_id, title, sort_title, radarr_path, "
                    "has_file, last_seen_at) values (1, 1, 'M', 'm', '/r/M', true, now())"
                )
            )
            conn.execute(
                text(
                    "insert into poster_runs (id, movie_id, state, run_folder, started_at) "
                    "values (1, 1, 'completed', '00000001-m', now())"
                )
            )
            conn.execute(
                text("insert into run_candidates (run_id, source_file) values (1, 'abc.jpg')")
            )
    finally:
        engine.dispose()


def test_the_poster_sources_migration_marks_existing_rows_tmdb_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0017", url=empty_database_url)
    _insert_run_with_candidate(empty_database_url)
    assert migrate.upgrade("0018", url=empty_database_url).current == "0018"
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            row = conn.execute(
                text("select provider, provider_ref, provider_meta from run_candidates")
            ).one()
            assert tuple(row) == ("tmdb", None, {})
            conn.execute(
                text(
                    "insert into connections (kind, name, secret) "
                    "values ('fanart', 'fanart.tv', '\\x00'::bytea)"
                )
            )
    finally:
        engine.dispose()
    assert "address IS NOT NULL" in _check_definition(empty_database_url, "ck_connections_address")
    with pytest.raises(Exception, match="fanart.tv connection"):
        migrate.downgrade("0017", url=empty_database_url)
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("delete from connections where kind = 'fanart'"))
            conn.execute(text("update run_candidates set provider = 'mediux'"))
    finally:
        engine.dispose()
    with pytest.raises(Exception, match="fanart.tv or Mediux"):
        migrate.downgrade("0017", url=empty_database_url)
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("update run_candidates set provider = 'tmdb'"))
    finally:
        engine.dispose()
    assert migrate.downgrade("0017", url=empty_database_url).current == "0017"
    assert "provider" not in _columns(empty_database_url, "run_candidates")
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_movie_text_settings_migration_adds_its_table_and_two_run_columns(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0018", url=empty_database_url)
    assert "movie_text_settings" not in _tables(empty_database_url)
    assert migrate.upgrade(url=empty_database_url).current == "0025"
    assert "movie_text_settings" in _tables(empty_database_url)
    assert {"text_policy", "resorted_at"} <= _columns(empty_database_url, "poster_runs")
    engine = _sync_engine(empty_database_url)
    try:
        # A row needs its movie.
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text("insert into movie_text_settings (movie_id) values (1)"))
    finally:
        engine.dispose()
    assert migrate.downgrade("0018", url=empty_database_url).current == "0018"
    assert "movie_text_settings" not in _tables(empty_database_url)
    assert "text_policy" not in _columns(empty_database_url, "poster_runs")
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_api_key_migration_adds_two_tables_and_downgrades(empty_database_url: str) -> None:
    migrate.upgrade("0020", url=empty_database_url)
    tables = _tables(empty_database_url)
    assert migrate.upgrade("0021", url=empty_database_url).current == "0021"
    assert _tables(empty_database_url) == tables | {"api_keys", "auth_sessions"}
    assert _columns(empty_database_url, "api_keys") == {
        "id",
        "secret",
        "secret_hint",
        "origin",
        "created_at",
        "updated_at",
    }
    assert _columns(empty_database_url, "auth_sessions") == {
        "id",
        "token_sha256",
        "created_at",
        "expires_at",
    }
    engine = _sync_engine(empty_database_url)
    try:
        # One key row, and a session stores a 32-byte digest, never a token.
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text("insert into api_keys (id, secret, origin) values (2, 'x', 'generated')")
            )
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    "insert into auth_sessions (token_sha256, expires_at) "
                    "values ('mqs_token', now())"
                )
            )
    finally:
        engine.dispose()
    assert migrate.downgrade("0020", url=empty_database_url).current == "0020"
    assert _tables(empty_database_url) == tables
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_certificate_migration_adds_verify_tls_for_radarr_only(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0021", url=empty_database_url)
    assert "verify_tls" not in _columns(empty_database_url, "connections")
    engine = _sync_engine(empty_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into connections (kind, name, address, secret) "
                    "values ('radarr', 'Radarr', 'https://radarr.example', 'x')"
                )
            )
        assert migrate.upgrade("0022", url=empty_database_url).current == "0022"
        with engine.begin() as conn:
            # A row from before keeps validating; only Radarr's can stop.
            assert conn.execute(text("select verify_tls from connections")).scalar_one() is True
            conn.execute(text("update connections set verify_tls = false"))
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    "insert into connections (kind, name, secret, verify_tls) "
                    "values ('tmdb', 'TMDB', 'x', false)"
                )
            )
    finally:
        engine.dispose()
    assert migrate.downgrade("0021", url=empty_database_url).current == "0021"
    assert "verify_tls" not in _columns(empty_database_url, "connections")
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_unranked_runs_migration_marks_what_is_there_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0023", url=empty_database_url)
    _insert_run_with_candidate(empty_database_url)
    engine = _sync_engine(empty_database_url)
    sha = "a" * 64
    deployment = (
        "insert into deployments (id, movie_id, artwork_kind, run_id, action, initiated_by, "
        "new_sha256, new_size_bytes, file_name, restores_deployment_id) "
        "values (:id, 1, 'poster', :run, :action, 'owner', :sha, 9, 'poster.jpg', :of)"
    )
    try:
        with engine.begin() as conn:
            for row in (
                {"id": 1, "run": 1, "action": "deploy", "sha": sha, "of": None},
                # Its run is gone, so nothing says what kind it was.
                {"id": 2, "run": None, "action": "deploy", "sha": sha, "of": None},
                {"id": 3, "run": None, "action": "restore", "sha": sha, "of": 1},
            ):
                conn.execute(text(deployment), row)

        assert migrate.upgrade("0024", url=empty_database_url).current == "0024"
        with engine.begin() as conn:
            assert conn.scalar(text("select run_type from poster_runs")) == "ranked"
            types = conn.execute(text("select run_type from deployments order by id")).scalars()
            assert list(types) == ["ranked", None, None]

        for refused in (
            "update poster_runs set run_type = 'other'",
            "update poster_runs set run_type = null",
            "update poster_runs set run_type = 'unranked', masked = true",
            "update deployments set run_type = 'other'",
            "insert into preference_events (movie_id, action, idempotency_key, exposed, context) "
            "values (1, 'other', 'k', '[]', '{}')",
        ):
            with pytest.raises(IntegrityError), engine.begin() as conn:
                conn.execute(text(refused))

        # The schema before cannot say any of the three, so going back is refused.
        for set_up, undo in (
            (
                "update poster_runs set run_type = 'unranked'",
                "update poster_runs set run_type = 'ranked'",
            ),
            (
                "insert into preference_events "
                "(movie_id, action, idempotency_key, exposed, context) "
                "values (1, 'dismiss', 'k', '[]', '{}')",
                "delete from preference_events",
            ),
            (
                "update deployments set run_type = 'unranked' where id = 1",
                "update deployments set run_type = 'ranked' where id = 1",
            ),
        ):
            with engine.begin() as conn:
                conn.execute(text(set_up))
            with pytest.raises(RuntimeError, match="unranked"):
                migrate.downgrade("0023", url=empty_database_url)
            assert migrate.status(url=empty_database_url).current == "0024"
            with engine.begin() as conn:
                conn.execute(text(undo))
    finally:
        engine.dispose()
    assert migrate.downgrade("0023", url=empty_database_url).current == "0023"
    assert "run_type" not in _columns(empty_database_url, "poster_runs")
    assert "run_type" not in _columns(empty_database_url, "deployments")
    assert migrate.upgrade(url=empty_database_url).at_head


def test_the_tmdb_titles_migration_leaves_a_movie_without_any_and_downgrades(
    empty_database_url: str,
) -> None:
    migrate.upgrade("0024", url=empty_database_url)
    _insert_run_with_candidate(empty_database_url)
    before = _columns(empty_database_url, "movies")
    assert migrate.upgrade("0025", url=empty_database_url).current == "0025"
    assert _columns(empty_database_url, "movies") == before | {"tmdb_titles"}
    engine = _sync_engine(empty_database_url)
    try:
        with engine.connect() as conn:
            # The next sync asks for them.
            assert conn.scalar(text("select count(*) from movies where tmdb_titles is null")) == 1
    finally:
        engine.dispose()
    assert migrate.downgrade("0024", url=empty_database_url).current == "0024"
    assert _columns(empty_database_url, "movies") == before
