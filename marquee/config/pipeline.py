"""Environment-overridable configuration for the revised poster pipeline."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from marquee.config.app import ENV_FILE, REPO_ROOT, settings

# Path defaults come from Settings, so every runtime file lives under DATA_DIR.
_MODELS_DIR = settings.models_dir
_DATA_DIR = settings.DATA_DIR
_DATA_ML_DIR = settings.ml_dir

_TMDB_SIZES = {"w92", "w154", "w185", "w342", "w500", "w780", "original"}

# PaddleOCR's document preprocessor (orientation classification and unwarping) is for scanned
# pages. On posters it turned about a third of them before reading, so text boxes came back in
# the turned image's coordinates, and it bent every poster. The text reader is built without
# it. A constant, not a setting: two coordinate frames must not live side by side. The run
# archive reports it as config.ocr.document_preprocessor; an archive without that field was
# made by the reader before this change.
OCR_DOCUMENT_PREPROCESSOR = False

RecognitionModel = Literal["PP-OCRv5_server_rec", "PP-OCRv6_medium_rec"]
"""The models OCR_RECOGNITION_MODEL may name: today's, and the newer one."""


class PipelineSettings(BaseSettings):
    """All tunable knobs for the GATE-then-RANK poster pipeline."""

    AI_MODEL: str = "clip-vit-b-32"
    # Which processor the engine runs on is the Settings page's Processor setting, read per
    # job (marquee/library/processor.py), not a setting here.
    # CLIP images per ONNX run. 0 = the processor's default (marquee/ml/backends/).
    # Only takes effect with a dynamic-batch export; fixed-batch models loop.
    CLIP_BATCH_SIZE: int = 0
    # Lower is more permissive/multimodal/noisier; higher is smoother and
    # more conservative, with centroid-like blur returning at large values.
    K_NEIGHBORS: int = 10
    # How the k nearest exemplar similarities are combined into knn_sim:
    # "mean" = plain average; "softmax" = similarity-weighted average, which
    # favours the closest exemplars and sharpens multimodal taste clusters.
    KNN_WEIGHTING: str = "softmax"
    # Softmax temperature for KNN_WEIGHTING="softmax". Smaller = the nearest
    # exemplar dominates; larger = approaches the plain mean.
    KNN_SOFTMAX_TEMP: float = 0.1
    # Penalty multiplier when a candidate is closer to the negative (disliked)
    # exemplars than the positive ones: knn_sim -= w * max(0, neg - pos).
    # Only active when the taste profile contains negative exemplars.
    TASTE_NEG_WEIGHT: float = 1.0
    # The TV profile trains on artwork already deployed in the library rather than
    # on recorded preference events, so its floor
    # counts poster files — every show.jpg and seasonNN.jpg found — not subjects.
    # Below this the k-NN corpus is too small to express taste and the build fails
    # loudly instead of publishing a profile that ranks on noise.
    TV_TASTE_MIN_POSTERS: int = 50

    # The library seed (`marquee taste seed`): lossless copies 500 px wide of the posters
    # the owner picked by hand, one sub-folder per library (movies/), beside a record of
    # what was seeded (movies.json). The first taste profile is built from them, and they
    # stay as the lasting record of those picks.
    TASTE_SEEDING_DIR: Path = _DATA_ML_DIR / "seed"
    # How many liked posters a taste profile built from the owner's answers needs: a first
    # profile is not built below it, a rebuild below it keeps the current profile, and
    # "Stop learning from this" never goes below it. Jump start collects this many. Measured:
    # in a blind evaluation with the profile cut down to N random posters, the gains flatten
    # past about 25 to 30.
    TASTE_SEEDING_MIN_POSTERS: int = 30

    PREFERRED_LANG: str = "en"

    # ── Taste map clustering ──────────────────────────────────────────
    # Minimum cluster size as fraction of profile size (e.g. 0.03 → ~15 at
    # 500 exemplars). Larger = fewer, larger clusters.
    TASTE_MAP_MIN_CLUSTER_SIZE_RATIO: float = 0.03
    # HDBSCAN cluster_selection_epsilon: max distance within a cluster on
    # the UMAP/PCA projection. 0 = let HDBSCAN choose. Smaller = tighter
    # clusters and more noise. 0.2-0.6 works well for UMAP coords.
    TASTE_MAP_CLUSTER_EPSILON: float = 0.4
    # HDBSCAN cluster_selection_method: 'eom' (excess of mass, fewer larger
    # clusters) or 'leaf' (more, smaller, more homogeneous clusters).
    TASTE_MAP_CLUSTER_METHOD: str = "leaf"

    CLIP_MODEL_PATH: Path = _MODELS_DIR / "clip-vit-b-32.onnx"
    AESTHETIC_MODEL_PATH: Path = _MODELS_DIR / "sa_0_4_vit_b_32_linear.pth"
    FACE_MODEL_PATH: Path = _MODELS_DIR / "scrfd_500m_bnkps.onnx"
    TASTE_PROFILE_PATH: Path = _DATA_ML_DIR / "taste_profile.clip-vit-b-32.npz"
    TASTE_PROFILE_TV_PATH: Path = _DATA_ML_DIR / "taste_profile.tv.clip-vit-b-32.npz"
    EMBEDDING_CACHE_DIR: Path = settings.embedding_cache_dir

    # ── Extended features (recs 1-6) ─────────────────────────────────
    # DINOv2 second style opinion: "auto" enables it on every processor, so the CPU
    # decides as the GPU does; "on"/"off" force.
    DINO_ENABLED: str = "auto"
    DINO_MODEL_PATH: Path = _MODELS_DIR / "dinov2-vits14.onnx"
    # Rec 5 master switch: quality-artifact metrics (blockiness + sensor
    # noise) and the person detector. Easy A/B: EXTRA_QUALITY_ENABLED=false.
    EXTRA_QUALITY_ENABLED: bool = True
    PERSON_MODEL_PATH: Path = _MODELS_DIR / "yolo11n.onnx"
    PERSON_CONFIDENCE_THRESHOLD: float = 0.40
    # Exemplar-calibrated normalization: score each taste-band
    # feature by KDE typicality against the taste profile's per-feature
    # distributions instead of fixed higher-is-better ramps.
    CALIBRATION_ENABLED: bool = True
    # Bandwidth multiplier for the per-feature KDE. >1 = smoother/more
    # forgiving taste bands; <1 = sharper peaks around exemplar clusters.
    CALIBRATION_BANDWIDTH_SCALE: float = 1.0
    # Minimum non-NaN exemplar samples before a feature is calibrated;
    # below this the fixed normalization fallback is used.
    CALIBRATION_MIN_SAMPLES: int = 20
    # Zero-shot CLIP axes artifact (text-prompt directions). Built by
    # `marquee models fetch`; skipped with a warning if absent.
    ZEROSHOT_AXES_PATH: Path = _DATA_ML_DIR / "zeroshot_axes.clip-vit-b-32.npz"
    # Residual artifacts are supplied only through immutable publication staging.
    SCORER: str = "auto"

    # ── Feedback loop ─────────────────────────────────────────────────
    FEEDBACK_GATE_ALERT_THRESHOLD: int = 5
    FEEDBACK_DEPLOY_DEFAULT: bool = True
    RESIDUAL_MIN_SUBJECTS: int = 25
    RESIDUAL_MIN_PAIRS: int = 200
    # A hated poster becomes a *negative exemplar* (taste-profile Channel 1) only
    # when the pipeline ranked it this high or better — i.e. a hard negative the
    # model was confidently wrong about. Easy negatives (ranked worse, or never
    # ranked) feed only the pairwise order, never the negative exemplar set.
    FEEDBACK_HARD_NEGATIVE_RANK_MAX: int = 10

    # ── Batch poster pipeline ─────────────────────────────────────────
    # Upper bound on movies admitted to one batch submission, so an accidental
    # "run the whole library" cannot queue unbounded work.
    PIPELINE_BATCH_MAX_MOVIES: int = 500
    # Roll stage-major poster groups out independently of the single-subject path.
    POSTER_GROUP_ENABLED: bool = False
    # "all_at_once" freezes the submitted selection into one stage-major group;
    # cancelling that group therefore cancels the entire selection.
    POSTER_GROUP_BATCH_MODE: Literal["chunked", "all_at_once"] = Field(
        default="chunked",
        description=(
            "Choose chunked groups or process the entire submitted movie/TV queue in one "
            "stage-major run. All-at-once is faster, but cancellation discards the whole run."
        ),
    )
    # Used only by chunked mode. All-at-once uses the frozen selection size.
    POSTER_GROUP_CHUNK_SIZE: int = 8
    # Fixed Phase-0 normalization ranges.
    NORM_KNN_MIN: float = 0.4
    NORM_KNN_MAX: float = 0.9
    NORM_AESTHETIC_MAX: float = 10.0
    NORM_TITLE_COLORFULNESS_MAX: float = 60.0
    # Normalized title_colorfulness when OCR found no title box at all
    # (stylized/unreadable typography). Neutral instead of 0 so posters whose
    # title the OCR cannot read are not punished as if they had a white title.
    NORM_TITLE_COLORFULNESS_NEUTRAL: float = 0.5
    NORM_RESOLUTION_MAX_MP: float = 6.0
    NORM_SHARPNESS_MAX: float = 2000.0
    # official_family CLIP-cosine ramp. Measured on Avengers/Interstellar/
    # Strange Darling (2026-06-11): same-art-family candidates sit at
    # 0.90+, official alternates 0.75-0.90, fan art 0.60-0.80.
    NORM_OFFICIAL_MIN: float = 0.60
    NORM_OFFICIAL_MAX: float = 0.95

    # Scorer weights. The scorer renormalizes by the total of the weights whose
    # features are actually available, so a feature can be switched off (or its
    # model be absent) without breaking the [0,1] range.
    # Fitted on 2026-11-25 from blind evaluation 4's run archives: pairwise
    # logistic, the owner's poster against other designs, pulled towards the
    # earlier weights, trained on four fifths of the movies and measured on the
    # other fifth over six shuffles. Held out, the pick is the owner's design
    # about 73 times in 147 (53 with the earlier weights). Resolution and
    # language match stay unweighted. See docs/architecture.md, "The ranking
    # weights".
    WEIGHT_KNN_SIM: float = 0.20
    WEIGHT_AESTHETIC: float = 0.10
    WEIGHT_TITLE_COLORFULNESS: float = 0.04
    WEIGHT_FACE_AREA: float = 0.19
    WEIGHT_TEXT_RESIDUAL: float = 0.14
    WEIGHT_PROVENANCE: float = 0.04
    WEIGHT_SHARPNESS: float = 0.06
    WEIGHT_RESOLUTION: float = 0.0
    WEIGHT_LANG_MATCH: float = 0.0
    # dino_knn only participates on GPU tiers; taste_typicality is the mean KDE
    # typicality over TYPICALITY_FEATURES; quality_artifacts is monotonic
    # (clean = 1).
    WEIGHT_DINO_KNN: float = 0.03
    WEIGHT_TASTE_TYPICALITY: float = 0.18
    WEIGHT_QUALITY_ARTIFACTS: float = 0.10
    # CLIP cosine to the movie's TMDB primary poster — "is this the official
    # key-art family?". Fan art diverges from the primary; official variants
    # (including clean title-only versions of a text-heavy primary) cluster
    # around it. None (weight redistributed) when the primary was never
    # embedded this run.
    WEIGHT_OFFICIAL_FAMILY: float = 0.18

    # Fine-grained features aggregated into taste_typicality. Each is scored
    # by closeness to the taste profile's own distribution of that feature.
    TYPICALITY_FEATURES: list[str] = [
        # palette / mood
        "darkness",
        "mean_saturation",
        "hue_entropy",
        "global_colorfulness",
        "contrast_rms",
        # composition
        "negative_space_frac",
        "edge_density",
        "visual_entropy",
        "symmetry",
        # typography geometry
        "title_height_frac",
        "title_y_center",
        "title_centeredness",
        # subject / faces / people
        "face_count",
        "largest_face_frac",
        "person_count",
        "person_area_frac",
        # CLIP zero-shot style axes
        "axis_illustrated",
        "axis_minimalist",
        "axis_vintage",
        # personalized quality band
        "aesthetic",
    ]

    # Quality-artifact raw blend saturation points (values at which each
    # component is considered fully bad).
    QUALITY_BLOCKINESS_SAT: float = 6.0
    QUALITY_NOISE_SAT: float = 12.0

    # Hard gate thresholds.
    GATE_MIN_WIDTH: int = 500
    GATE_MIN_AESTHETIC: float = 4.5
    GATE_MIN_KNN_SIM: float = 0.45
    GATE_FAN_JUNK_ENABLED: bool = False
    GATE_FAN_JUNK_MAX_AESTHETIC: float = 5.0
    GATE_FAN_JUNK_MAX_PROVENANCE: float = 0.55
    GATE_FAN_JUNK_MAX_RESOLUTION_MP: float = 1.0
    # Aesthetic rescue: if knn_sim >= GATE_AESTHETIC_RESCUE_KNN the taste profile
    # validates the poster, so relax the aesthetic floor to GATE_MIN_AESTHETIC_RESCUED.
    # Stylized/graphic-design posters score lower on photographic-quality models but
    # are on-brand — the taste profile is the higher-quality signal here.
    GATE_AESTHETIC_RESCUE_KNN: float = 0.55
    GATE_MIN_AESTHETIC_RESCUED: float = 2.0
    # When the style gate (the two floors above) runs. On: the text reader reads every
    # poster past the resolution and duplicate checks, and the style gate removes from the
    # ones it accepts, so a poster under a floor has a kept reading, shows its text reason
    # when it has one, and can come back in a re-sort. Off: before the reader, as it was.
    # What is ranked is the same either way.
    GATE_STYLE_AFTER_TEXT: bool = True

    PROV_PRIOR_MEAN: float = 6.5
    PROV_CONFIDENCE: float = 25.0
    RESIDUAL_COUNT_SAT: int = 5
    RESIDUAL_WEIGHT_COUNT: float = 0.5
    RESIDUAL_WEIGHT_AREA: float = 0.5

    DEDUP_PHASH_THRESHOLD: int = 6
    DEDUP_MIN_POSTER_WIDTH: int = 500

    # ── Stacks ──────────────────────────────────────────────────────────
    # Instead of *deleting* near-duplicate posters, group same-design
    # variants (title moved, recolored, slightly cropped) into a "stack".
    # Every poster is still scored individually; stacks are ranked against
    # each other and variants ranked within their stack (1A, 1B, ...), so
    # the user compares distinct designs first, then drills into one.
    # When disabled, the legacy pHash-removal stage (DEDUP_PHASH_THRESHOLD)
    # runs instead and ranking stays flat.
    STACK_ENABLED: bool = True
    # Similarity signal used to decide "same design":
    #   dino  — DINOv2 cosine (structure/composition; best at "same artwork,
    #           different text/recolor"); falls back to CLIP when DINO is off.
    #   clip  — CLIP cosine (already cached; more semantic, may over-group).
    #   phash — perceptual-hash Hamming distance (whole-image; recolors and
    #           large title-moves can split a design).
    STACK_SIGNAL: str = "dino"
    # Cosine-similarity floor for two posters to share a stack (dino/clip).
    # Higher = tighter (more, smaller stacks). Tune against the library.
    STACK_SIM_THRESHOLD: float = 0.88
    # Hamming-distance ceiling for STACK_SIGNAL="phash" (out of 64 bits).
    STACK_PHASH_MAX_DISTANCE: int = 12
    # A stack's overall score is the mean of its top-K member scores
    # (robust/trimmed mean): rewards designs with several strong variants
    # without letting one weak variant drag the design down. K=1 == max.
    STACK_AGG_TOPK: int = 3

    # TMDB poster size for initial pipeline fetch. "original" downloads
    # uncapped resolution (1-10 MB per poster); smaller sizes save bandwidth
    # at the cost of slightly degraded OCR and face-detection accuracy.
    # "w500" (500 px wide, ~50-200 KB) is the default sweet spot.
    TMDB_POSTER_SIZE: str = "w500"

    # The text reader runs on the processor's device (marquee/ml/backends/).
    # 0 = the processor's default count (cpu_count based, capped).
    OCR_WORKERS: int = 0
    # The model that turns each text box into letters. PP-OCRv6_medium_rec is newer and stays
    # off until a blind evaluation has scored it: it reads stylised titles better, and also
    # reads stray digits out of artwork, which then pass for a title. It changes what is read,
    # never a run that is sorted again. After changing it, run `marquee models fetch`, which gets
    # the model and checks it, and rebuild the taste profile, whose title boxes the reader found.
    OCR_RECOGNITION_MODEL: RecognitionModel = "PP-OCRv5_server_rec"
    # Run the extra top-strip and 2x-upscaled bottom-strip OCR passes.
    # Disable on very weak CPUs (e.g. Intel N150) to cut OCR time ~60% at the
    # cost of occasionally missing faint credit-block text.
    OCR_DETAIL_PASSES: bool = True
    # Text-heavy gate thresholds. A poster is rejected when it has MORE
    # significant residual boxes than OCR_MAX_RESIDUAL_BOXES OR their total
    # area exceeds OCR_MAX_RESIDUAL_AREA_FRACTION of the image.
    # Default 0 = STRICT title-only: any significant non-title text rejects
    # the poster (the current project target). Raise to 1-2 later to tolerate
    # taglines as a text_residual rank penalty instead of a rejection.
    OCR_MAX_RESIDUAL_BOXES: int = 0
    OCR_MAX_RESIDUAL_AREA_FRACTION: float = 0.04
    OCR_CONFIDENCE_THRESHOLD: float = 0.75
    OCR_STRIP_CONFIDENCE_THRESHOLD: float = 0.65
    OCR_BOTTOM_CONFIDENCE_THRESHOLD: float = 0.50
    # Fuzzy-match cutoff for classifying an OCR word as a title token.
    # Lower = more lenient (fewer garbled partial-reads become residual).
    OCR_FUZZY_CUTOFF: float = 0.60
    # Residual boxes whose center falls within this many pixels of the
    # identified title bbox are treated as OCR fragments of the title,
    # not independent text. Only applies to SMALL boxes — a box past either
    # geometry threshold below is real text even when it hugs the title
    # (studio branding, directed-by lines, taglines).
    OCR_TITLE_PROXIMITY_PIXELS: float = 30.0
    # Geometry-based residual significance: recognition often garbles small
    # or stylized non-title text into 1-2 char fragments ("70MM" -> "mm",
    # "DIRECTED BY CHRISTOPHER NOLAN" -> "r") which the 4+ char word rule
    # then ignores. The DETECTION box still spans the visible text, so a
    # residual box covering >= this fraction of image area, or wider than
    # this fraction of image width, is significant regardless of what the
    # recognizer read.
    OCR_RESIDUAL_SIGNIFICANT_AREA_FRACTION: float = 0.005
    OCR_RESIDUAL_SIGNIFICANT_WIDTH_FRACTION: float = 0.40
    # The project target is "movie title and nothing else", so a poster must
    # have an identified title box to pass OCR.  Posters whose detected text
    # never fuzzy-matches the title are rejected with reason=no_title.
    # Disable only if a movie's title typography defeats OCR entirely AND the
    # batch-level fallback below is not enough.
    OCR_REQUIRE_TITLE: bool = True
    # Batch-level FALLBACK ONLY: textless / no-title posters are rejected per
    # image. When explicitly enabled, a movie with zero titled survivors can
    # rescue no_text/no_title posters so it still gets output. Default False
    # preserves the current target: title text is required and truly textless
    # posters stay rejected.
    OCR_ACCEPT_NO_TEXT: bool = False
    # Try a contrast-enhanced image pass before concluding no_text.
    OCR_ENHANCE_RETRY: bool = True
    # Targeted title recovery: if the normal passes would reject a poster as
    # no_text/no_title with no meaningful residuals, run a low-threshold
    # contrast/upscaled OCR pass and keep only boxes that explain the title.
    OCR_TITLE_RECOVERY_ENABLED: bool = True
    OCR_TITLE_RECOVERY_CONFIDENCE_THRESHOLD: float = 0.50
    # Smaller-copy retry: when every pass above ends with no title found, read the
    # whole poster again at 60% and 40% of its size. Large or letter-spaced titles
    # the reader misses at 500 px are often read on a smaller copy.
    OCR_SMALL_COPY_RETRY: bool = True
    # Title pieces: a leftover box that sits with a title box, is about as tall, and
    # is made mostly of the title's letters counts as part of the title, not as other
    # text (a stylised title read in pieces, one of them misread). Off by default: on a blind
    # sample it let through 72% title-only posters against a bar of 90% (session E5).
    OCR_TITLE_PIECE_RULE: bool = False
    # Second reads: a leftover box that counts toward rejection is set aside when it is
    # another pass's misread of a title box it lies inside (the bottom strip reading the
    # title again as "NATT"). It adds no title evidence. Bounds in ocr_filter.py.
    OCR_SECOND_READ_RULE: bool = True
    # Short finds: the title recovery or a smaller copy that read only one or two characters of
    # the title ("d" for Ad Astra) has not found it, unless they were read at the full pass's
    # confidence and are exactly a piece of it. That pass then keeps nothing. This changes what
    # is read, so it never changes a run that is sorted again.
    OCR_RECOVERY_SHORT_PIECE_RULE: bool = True
    # The rules below change only what the gate decides from what was read, never what is
    # read. Bounds in ocr_filter.py. A run made before them replays with them off
    # (ADDED_SWITCHES in pipeline/resort.py).
    # Text near the title counts when it was read with confidence: OCR_TITLE_PROXIMITY_PIXELS
    # forgives garble there, and a studio mark set over the title is not garble.
    OCR_CONFIDENT_NEAR_TITLE_COUNTS: bool = True
    # The director's name is other text like any other ("A FILM BY ..."), except under a
    # custom profile that allows the director.
    OCR_DIRECTOR_WORDS_COUNT: bool = True
    # A24, MGM, FOX, HBO, and WB count although they are under the word rule's four letters.
    OCR_SHORT_STUDIO_MARKS: bool = True
    # "ray" alone is not a format mark (Ray Winstone; a "Blu-ray" still has its "blu"), and
    # neither is a word of the movie's own title.
    OCR_FORMAT_WHOLE_MARKS: bool = True
    # Single letters stacked in one column that spell most of the title are the title.
    OCR_COLUMN_TITLE: bool = True
    # A poster the gate rejects is decided once more with full-width, accented, and
    # look-alike letters read as a to z, and that answer stands only when it accepts.
    OCR_FOLD_RESCUE: bool = True
    # A token in square brackets ("[Table]") is something the reader made up, never the title.
    OCR_IGNORE_BRACKET_TOKENS: bool = True
    # A studio mark read surely ("A24", "MARVEL") is never a piece of the title, wherever it
    # stands, unless the title has the word (The Marvels).
    OCR_STUDIO_MARK_NEVER_TITLE: bool = True
    # Under Title only, a poster the gate rejects is decided again with each other title TMDB
    # lists for the movie (pipeline/title_aliases.py). Off: on the 128 movies it was not made on
    # its first form was right for 14 of 32 posters, its final form for 12 of 12, but that form
    # was settled after those posters were seen.
    OCR_TITLE_ALIASES: bool = False
    # Four rules for what the newer recognition model (OCR_RECOGNITION_MODEL) gets wrong. They
    # were worked out on its readings of the sixth blind evaluation's posters and change little
    # with today's model. Off until a blind evaluation has scored them with it. Bounds in
    # ocr_filter.py.
    # A character or two read out of the artwork (a stray "2" for Zootopia 2) is not the title:
    # one box alone must be exactly a word or a piece of it, and the title needs one find of
    # three characters. The only one of the four the reader asks too: its later passes then run,
    # so it also changes what is read. A run that is sorted again gets its deciding part alone.
    OCR_SHORT_FIND_RULE: bool = False
    # Several passes' reads of one mark ("007", "0075", "L00") are one member of a row of spaced
    # letters, not a row by themselves.
    OCR_BAND_GLYPH_ONCE: bool = False
    # The title with other signs where letters should be ("POSS三22OR") is the title, and the
    # title read upside down ("NOSSIW") is a second read of it. The second needs
    # OCR_SECOND_READ_RULE.
    OCR_ODD_SPELLING_RULE: bool = False
    # Short lettering as tall as the title's own that is no word and no number ("M:1-4") is the
    # title misread, not other text. Needs OCR_SECOND_READ_RULE.
    OCR_TITLE_SIZE_MISREAD_RULE: bool = False
    # A big leftover box that spells a piece of the title, or nearly one ("PANTHER E", "BL"), is
    # not other text for its size alone. Worked out on the newer recognition model's readings
    # with the four rules above on. Off until a blind evaluation has scored it.
    OCR_BIG_TITLE_LETTERING_RULE: bool = False

    # ── Text-gate mode presets ───────────────────────────────────────
    # "title_only" = current strict behaviour (require title, reject residual).
    # "textless"   = accept only textless posters (reject title + residual).
    # "custom"     = per-category allow/deny toggles below.
    OCR_TEXT_MODE: str = "title_only"
    OCR_ALLOW_TITLE: bool = True
    OCR_ALLOW_DIRECTOR: bool = False
    OCR_ALLOW_STUDIO: bool = False
    OCR_ALLOW_RATING: bool = False
    OCR_ALLOW_TAGLINE: bool = False
    OCR_ALLOW_BILLING: bool = False
    OCR_ALLOW_SEASON: bool = False

    FACE_CONFIDENCE_THRESHOLD: float = 0.5
    FACE_NMS_THRESHOLD: float = 0.4

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        env_file_override=False,
        env_prefix="",
        extra="ignore",
    )

    @model_validator(mode="after")
    def validate_pipeline_settings(self) -> PipelineSettings:
        # Keep model-specific artifacts in sync with AI_MODEL unless the user
        # pinned an explicit path (e.g. AI_MODEL=clip-vit-b-32-int8 picks up
        # clip-vit-b-32-int8.onnx and taste_profile.clip-vit-b-32-int8.npz).
        if self.CLIP_MODEL_PATH == _MODELS_DIR / "clip-vit-b-32.onnx":
            self.CLIP_MODEL_PATH = _MODELS_DIR / f"{self.AI_MODEL}.onnx"
        if self.TASTE_PROFILE_PATH == _DATA_ML_DIR / "taste_profile.clip-vit-b-32.npz":
            self.TASTE_PROFILE_PATH = _DATA_ML_DIR / f"taste_profile.{self.AI_MODEL}.npz"
        if self.TASTE_PROFILE_TV_PATH == _DATA_ML_DIR / "taste_profile.tv.clip-vit-b-32.npz":
            self.TASTE_PROFILE_TV_PATH = _DATA_ML_DIR / f"taste_profile.tv.{self.AI_MODEL}.npz"
        if self.ZEROSHOT_AXES_PATH == _DATA_ML_DIR / "zeroshot_axes.clip-vit-b-32.npz":
            self.ZEROSHOT_AXES_PATH = _DATA_ML_DIR / f"zeroshot_axes.{self.AI_MODEL}.npz"
        for field_name in (
            "CLIP_MODEL_PATH",
            "AESTHETIC_MODEL_PATH",
            "FACE_MODEL_PATH",
            "TASTE_PROFILE_PATH",
            "TASTE_PROFILE_TV_PATH",
            "ZEROSHOT_AXES_PATH",
            "EMBEDDING_CACHE_DIR",
            "TASTE_SEEDING_DIR",
        ):
            path = getattr(self, field_name)
            if not path.is_absolute():
                setattr(self, field_name, (REPO_ROOT / path).resolve())

        if self.K_NEIGHBORS < 1:
            raise ValueError("K_NEIGHBORS must be at least 1")
        if not 1 <= self.POSTER_GROUP_CHUNK_SIZE <= 16:
            raise ValueError("POSTER_GROUP_CHUNK_SIZE must be between 1 and 16")
        if self.KNN_WEIGHTING not in ("mean", "softmax"):
            raise ValueError("KNN_WEIGHTING must be 'mean' or 'softmax'")
        if self.KNN_SOFTMAX_TEMP <= 0:
            raise ValueError("KNN_SOFTMAX_TEMP must be positive")
        if self.TASTE_NEG_WEIGHT < 0:
            raise ValueError("TASTE_NEG_WEIGHT cannot be negative")
        if not 0.01 <= self.TASTE_MAP_MIN_CLUSTER_SIZE_RATIO <= 0.5:
            raise ValueError("TASTE_MAP_MIN_CLUSTER_SIZE_RATIO must be in [0.01, 0.5]")
        if self.TASTE_MAP_CLUSTER_EPSILON < 0:
            raise ValueError("TASTE_MAP_CLUSTER_EPSILON cannot be negative")
        if self.TASTE_MAP_CLUSTER_METHOD not in ("eom", "leaf"):
            raise ValueError("TASTE_MAP_CLUSTER_METHOD must be 'eom' or 'leaf'")
        if self.OCR_WORKERS < 0:
            raise ValueError("OCR_WORKERS cannot be negative")
        if self.OCR_MAX_RESIDUAL_BOXES < 0:
            raise ValueError("OCR_MAX_RESIDUAL_BOXES cannot be negative")
        if not 0 <= self.OCR_MAX_RESIDUAL_AREA_FRACTION <= 1:
            raise ValueError("OCR_MAX_RESIDUAL_AREA_FRACTION must be in [0, 1]")
        if not 0 <= self.OCR_TITLE_RECOVERY_CONFIDENCE_THRESHOLD <= 1:
            raise ValueError("OCR_TITLE_RECOVERY_CONFIDENCE_THRESHOLD must be in [0, 1]")
        if self.TMDB_POSTER_SIZE not in _TMDB_SIZES:
            raise ValueError(f"TMDB_POSTER_SIZE must be one of {sorted(_TMDB_SIZES)}")
        if self.OCR_TEXT_MODE not in ("title_only", "textless", "custom"):
            raise ValueError("OCR_TEXT_MODE must be 'title_only', 'textless', or 'custom'")
        if self.DINO_ENABLED not in ("auto", "on", "off"):
            raise ValueError("DINO_ENABLED must be 'auto', 'on', or 'off'")
        if self.SCORER not in ("auto", "weighted", "residual"):
            raise ValueError("SCORER must be 'auto', 'weighted', or 'residual'")
        if self.RESIDUAL_MIN_SUBJECTS < 1:
            raise ValueError("RESIDUAL_MIN_SUBJECTS must be at least 1")
        if self.RESIDUAL_MIN_PAIRS < 1:
            raise ValueError("RESIDUAL_MIN_PAIRS must be at least 1")
        if self.FEEDBACK_HARD_NEGATIVE_RANK_MAX < 0:
            raise ValueError("FEEDBACK_HARD_NEGATIVE_RANK_MAX cannot be negative")
        if self.CALIBRATION_BANDWIDTH_SCALE <= 0:
            raise ValueError("CALIBRATION_BANDWIDTH_SCALE must be positive")
        if self.CALIBRATION_MIN_SAMPLES < 2:
            raise ValueError("CALIBRATION_MIN_SAMPLES must be at least 2")
        if self.RESIDUAL_COUNT_SAT < 1:
            raise ValueError("RESIDUAL_COUNT_SAT must be at least 1")
        if self.RESIDUAL_WEIGHT_COUNT < 0 or self.RESIDUAL_WEIGHT_AREA < 0:
            raise ValueError("Residual blend weights cannot be negative")
        if any(weight < 0 for weight in self.scorer_weights.values()):
            raise ValueError("All scorer weights must be non-negative")
        if sum(self.scorer_weights.values()) <= 0:
            raise ValueError("At least one scorer weight must be positive")
        positive_ranges = {
            "NORM_AESTHETIC_MAX": self.NORM_AESTHETIC_MAX,
            "NORM_TITLE_COLORFULNESS_MAX": self.NORM_TITLE_COLORFULNESS_MAX,
            "NORM_RESOLUTION_MAX_MP": self.NORM_RESOLUTION_MAX_MP,
            "NORM_SHARPNESS_MAX": self.NORM_SHARPNESS_MAX,
        }
        for name, value in positive_ranges.items():
            if value <= 0:
                raise ValueError(f"{name} must be positive")
        if self.NORM_KNN_MAX <= self.NORM_KNN_MIN:
            raise ValueError("NORM_KNN_MAX must be greater than NORM_KNN_MIN")
        return self

    @property
    def scorer_weights(self) -> dict[str, float]:
        return {
            "knn_sim": self.WEIGHT_KNN_SIM,
            "aesthetic": self.WEIGHT_AESTHETIC,
            "title_colorfulness": self.WEIGHT_TITLE_COLORFULNESS,
            "face_area": self.WEIGHT_FACE_AREA,
            "text_residual": self.WEIGHT_TEXT_RESIDUAL,
            "provenance": self.WEIGHT_PROVENANCE,
            "sharpness": self.WEIGHT_SHARPNESS,
            "resolution": self.WEIGHT_RESOLUTION,
            "lang_match": self.WEIGHT_LANG_MATCH,
            "dino_knn": self.WEIGHT_DINO_KNN,
            "taste_typicality": self.WEIGHT_TASTE_TYPICALITY,
            "quality_artifacts": self.WEIGHT_QUALITY_ARTIFACTS,
            "official_family": self.WEIGHT_OFFICIAL_FAMILY,
        }

    def snapshot(self) -> dict[str, object]:
        """Return the active knobs needed to reproduce a pipeline run."""
        return {
            "ai_model": self.AI_MODEL,
            "clip_batch_size": self.CLIP_BATCH_SIZE,
            "k_neighbors": self.K_NEIGHBORS,
            "knn_weighting": self.KNN_WEIGHTING,
            "knn_softmax_temp": self.KNN_SOFTMAX_TEMP,
            "taste_neg_weight": self.TASTE_NEG_WEIGHT,
            "preferred_lang": self.PREFERRED_LANG,
            "taste_map_min_cluster_size_ratio": self.TASTE_MAP_MIN_CLUSTER_SIZE_RATIO,
            "taste_map_cluster_epsilon": self.TASTE_MAP_CLUSTER_EPSILON,
            "taste_map_cluster_method": self.TASTE_MAP_CLUSTER_METHOD,
            "weights": self.scorer_weights,
            "gates": {
                "min_width": self.GATE_MIN_WIDTH,
                "min_aesthetic": self.GATE_MIN_AESTHETIC,
                "aesthetic_rescue_knn": self.GATE_AESTHETIC_RESCUE_KNN,
                "min_aesthetic_rescued": self.GATE_MIN_AESTHETIC_RESCUED,
                "min_knn_sim": self.GATE_MIN_KNN_SIM,
                "style_after_text": self.GATE_STYLE_AFTER_TEXT,
                "fan_junk_enabled": self.GATE_FAN_JUNK_ENABLED,
                "fan_junk_max_aesthetic": self.GATE_FAN_JUNK_MAX_AESTHETIC,
                "fan_junk_max_provenance": self.GATE_FAN_JUNK_MAX_PROVENANCE,
                "fan_junk_max_resolution_mp": self.GATE_FAN_JUNK_MAX_RESOLUTION_MP,
            },
            "ocr": {
                "workers": self.OCR_WORKERS,
                "recognition_model": self.OCR_RECOGNITION_MODEL,
                "detail_passes": self.OCR_DETAIL_PASSES,
                "max_residual_boxes": self.OCR_MAX_RESIDUAL_BOXES,
                "max_residual_area_fraction": self.OCR_MAX_RESIDUAL_AREA_FRACTION,
                "mode": self.OCR_TEXT_MODE,
                "require_title": self.OCR_REQUIRE_TITLE,
                "accept_no_text_fallback": self.OCR_ACCEPT_NO_TEXT,
                "allow_title": self.OCR_ALLOW_TITLE,
                "allow_director": self.OCR_ALLOW_DIRECTOR,
                "allow_studio": self.OCR_ALLOW_STUDIO,
                "allow_rating": self.OCR_ALLOW_RATING,
                "allow_tagline": self.OCR_ALLOW_TAGLINE,
                "allow_billing": self.OCR_ALLOW_BILLING,
                "confidence_threshold": self.OCR_CONFIDENCE_THRESHOLD,
                "strip_confidence_threshold": self.OCR_STRIP_CONFIDENCE_THRESHOLD,
                "bottom_confidence_threshold": self.OCR_BOTTOM_CONFIDENCE_THRESHOLD,
                "fuzzy_cutoff": self.OCR_FUZZY_CUTOFF,
                "title_proximity_pixels": self.OCR_TITLE_PROXIMITY_PIXELS,
                "residual_significant_area_fraction": (self.OCR_RESIDUAL_SIGNIFICANT_AREA_FRACTION),
                "residual_significant_width_fraction": (
                    self.OCR_RESIDUAL_SIGNIFICANT_WIDTH_FRACTION
                ),
                "enhance_retry": self.OCR_ENHANCE_RETRY,
                "title_recovery_enabled": self.OCR_TITLE_RECOVERY_ENABLED,
                "title_recovery_confidence_threshold": (
                    self.OCR_TITLE_RECOVERY_CONFIDENCE_THRESHOLD
                ),
                "small_copy_retry": self.OCR_SMALL_COPY_RETRY,
                "title_piece_rule": self.OCR_TITLE_PIECE_RULE,
                "second_read_rule": self.OCR_SECOND_READ_RULE,
                "recovery_short_piece_rule": self.OCR_RECOVERY_SHORT_PIECE_RULE,
                "confident_near_title_counts": self.OCR_CONFIDENT_NEAR_TITLE_COUNTS,
                "director_words_count": self.OCR_DIRECTOR_WORDS_COUNT,
                "short_studio_marks": self.OCR_SHORT_STUDIO_MARKS,
                "format_whole_marks": self.OCR_FORMAT_WHOLE_MARKS,
                "column_title": self.OCR_COLUMN_TITLE,
                "fold_rescue": self.OCR_FOLD_RESCUE,
                "ignore_bracket_tokens": self.OCR_IGNORE_BRACKET_TOKENS,
                "studio_mark_never_title": self.OCR_STUDIO_MARK_NEVER_TITLE,
                "title_aliases": self.OCR_TITLE_ALIASES,
                "short_find_rule": self.OCR_SHORT_FIND_RULE,
                "band_glyph_once": self.OCR_BAND_GLYPH_ONCE,
                "odd_spelling_rule": self.OCR_ODD_SPELLING_RULE,
                "title_size_misread_rule": self.OCR_TITLE_SIZE_MISREAD_RULE,
                "big_title_lettering_rule": self.OCR_BIG_TITLE_LETTERING_RULE,
                "document_preprocessor": OCR_DOCUMENT_PREPROCESSOR,
            },
            "extended_features": {
                "dino_enabled": self.DINO_ENABLED,
                "extra_quality_enabled": self.EXTRA_QUALITY_ENABLED,
                "calibration_enabled": self.CALIBRATION_ENABLED,
                "calibration_bandwidth_scale": self.CALIBRATION_BANDWIDTH_SCALE,
                "typicality_features": self.TYPICALITY_FEATURES,
                "scorer": self.SCORER,
            },
            "dedup_phash_threshold": self.DEDUP_PHASH_THRESHOLD,
            "dedup_min_poster_width": self.DEDUP_MIN_POSTER_WIDTH,
            "stacks": {
                "enabled": self.STACK_ENABLED,
                "signal": self.STACK_SIGNAL,
                "sim_threshold": self.STACK_SIM_THRESHOLD,
                "phash_max_distance": self.STACK_PHASH_MAX_DISTANCE,
                "agg_topk": self.STACK_AGG_TOPK,
            },
        }


pipeline_settings = PipelineSettings()

EMBEDDING_CACHE_FIRST_BACKEND = "nvidia"
"""The backend the embedding cache's top folder belongs to: every entry made before the
compute backends was made on an NVIDIA GPU. Another backend's entries live in a folder of
their own, because CLIP on the CPU differs from CLIP on the GPU by more than the bar for
sharing (cosine 0.9997 at worst; see the compute-backends report)."""


def embedding_cache_file(sha256: str, backend: str, config: PipelineSettings) -> Path:
    """The embedding cache file for the bytes ``sha256`` under ``config``'s model, made on
    ``backend``: ``<model>/<sha256>.npz`` for the NVIDIA GPU, ``<model>/<backend>/...``
    otherwise."""
    folder = Path(config.EMBEDDING_CACHE_DIR) / config.AI_MODEL
    if backend != EMBEDDING_CACHE_FIRST_BACKEND:
        folder = folder / backend
    return folder / f"{sha256}.npz"


# ── Engine values the Settings page edits ──────────────────────────────────

ENGINE_WEIGHT_FIELDS: tuple[str, ...] = (
    "WEIGHT_KNN_SIM",
    "WEIGHT_AESTHETIC",
    "WEIGHT_TITLE_COLORFULNESS",
    "WEIGHT_FACE_AREA",
    "WEIGHT_TEXT_RESIDUAL",
    "WEIGHT_PROVENANCE",
    "WEIGHT_SHARPNESS",
    "WEIGHT_DINO_KNN",
    "WEIGHT_TASTE_TYPICALITY",
    "WEIGHT_QUALITY_ARTIFACTS",
    "WEIGHT_OFFICIAL_FAMILY",
)
"""The eleven ranking weights the page edits. ``WEIGHT_RESOLUTION`` and
``WEIGHT_LANG_MATCH`` stay at their values and are not among them."""

ENGINE_FIELDS: tuple[str, ...] = (
    "SCORER",
    *ENGINE_WEIGHT_FIELDS,
    "GATE_MIN_WIDTH",
    "GATE_MIN_AESTHETIC",
    "GATE_MIN_AESTHETIC_RESCUED",
    "STACK_SIM_THRESHOLD",
    "OCR_SMALL_COPY_RETRY",
    "OCR_SECOND_READ_RULE",
    "OCR_TITLE_PIECE_RULE",
)
"""The ``PipelineSettings`` fields a job may set for its own run (see
:func:`apply_engine_values`)."""

starting_pipeline_settings = pipeline_settings.model_copy(deep=True)
"""This process's values as it started (the environment's, else the code's defaults),
copied at import. A job's values are laid over these, never over values an earlier job set."""


def engine_values(source: PipelineSettings) -> dict[str, object]:
    """The :data:`ENGINE_FIELDS` of ``source``, by field name."""
    return {name: getattr(source, name) for name in ENGINE_FIELDS}


def pipeline_with(values: Mapping[str, object]) -> PipelineSettings:
    """A checked copy of the starting settings with ``values`` laid over them.

    ``values`` maps :data:`ENGINE_FIELDS` to values; a field left out keeps its starting
    value. Raises ``ValueError`` for another field, and pydantic's ``ValidationError`` (a
    ``ValueError``) for a value ``PipelineSettings`` refuses.
    """
    unknown = sorted(set(values) - set(ENGINE_FIELDS))
    if unknown:
        raise ValueError(f"not an engine value a job may set: {', '.join(unknown)}")
    return PipelineSettings.model_validate(
        {**starting_pipeline_settings.model_dump(), **dict(values)}
    )


def _environment_text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return repr(value) if isinstance(value, float) else str(value)


def apply_engine_values(values: Mapping[str, object]) -> PipelineSettings:
    """Set this process's engine values for the job about to run, and return them.

    Every one of :data:`ENGINE_FIELDS` is set, from ``values`` or from the starting values,
    so nothing one job set reaches the next. They go onto the existing
    :data:`pipeline_settings` object in place (the engine's modules hold a reference to it)
    and into this process's environment, which the text reader's worker processes are
    spawned with: each of them builds its own ``PipelineSettings`` from the environment and
    makes the text decision there. Only the GPU child and a command that runs the engine
    itself call this; the worker and the API keep their own values as they started.
    """
    checked = pipeline_with(values)
    for name in ENGINE_FIELDS:
        value = getattr(checked, name)
        setattr(pipeline_settings, name, value)
        os.environ[name] = _environment_text(value)
    return pipeline_settings
