"""The Settings page's Library folders card (Connections tab) and the folder picker.

``GET /api/library-folders`` says which pairs apply and how each of Radarr's root folders
looks here; ``PUT`` saves the page's pairs (all or nothing; 409 while the environment sets
them); ``POST /api/library-folders/detect`` proposes a folder for each root folder without
one and saves nothing; ``GET /api/filesystem`` lists folders for the picker. Needs the key.
"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from marquee.api.schemas.library_folders import (
    FilesystemChild,
    FilesystemListing,
    LibraryFolderExample,
    LibraryFolderPair,
    LibraryFolderProposal,
    LibraryFoldersDetected,
    LibraryFoldersInfo,
    LibraryFoldersUpdate,
    LibraryRootFolder,
)
from marquee.api.sessions import Session
from marquee.fs.paths import RootMapping
from marquee.library import folder_report, library_folders

router = APIRouter(tags=["settings"])


def _pair(pair: RootMapping) -> LibraryFolderPair:
    return LibraryFolderPair(radarr=str(pair.remote), local=str(pair.local))


def _info(found: folder_report.Report) -> LibraryFoldersInfo:
    return LibraryFoldersInfo(
        source=found.folders.source,
        pairs=[_pair(pair) for pair in found.folders.pairs],
        roots=None
        if found.roots is None
        else [
            LibraryRootFolder(
                radarr=item.radarr,
                local=str(item.local) if item.local is not None else None,
                state=item.state,
                movies_total=item.movies_total,
                movies_found=item.movies_found,
                writable=item.writable,
                writable_checked_at=item.writable_checked_at,
            )
            for item in found.roots
        ],
        radarr_note=found.radarr_note,
        unreported=[_pair(pair) for pair in found.unreported],
        example=None
        if found.example is None
        else LibraryFolderExample(
            radarr=found.example[0],
            local=str(found.example[1]) if found.example[1] is not None else None,
        ),
        in_container=found.in_container,
    )


@router.get("/library-folders")
async def get_library_folders(session: Session) -> LibraryFoldersInfo:
    """The library folders that apply, and each root folder Radarr reports as seen here."""
    return _info(await folder_report.report(session))


@router.put(
    "/library-folders",
    responses={
        409: {"description": "MOVIE_ROOTS in the environment sets the library folders"},
        422: {"description": "A pair is refused; the reason names its row"},
    },
)
async def put_library_folders(session: Session, body: LibraryFoldersUpdate) -> LibraryFoldersInfo:
    """Save the page's pairs, all or nothing. Applies to the next request and the next job."""
    if library_folders.from_environment():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Set by MOVIE_ROOTS in the environment."
        )
    try:
        pairs = await asyncio.to_thread(
            library_folders.check_pairs, [(pair.radarr, pair.local) for pair in body.pairs]
        )
        await library_folders.save(session, pairs)
    except library_folders.FromEnvironmentError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except library_folders.FoldersError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return _info(await folder_report.report(session))


@router.post("/library-folders/detect")
async def detect_library_folders(session: Session) -> LibraryFoldersDetected:
    """Propose a folder here for each root folder Radarr reports that has none working.
    Saves nothing."""
    detection, note = await folder_report.detect(session)
    if detection is None:
        return LibraryFoldersDetected(proposals=[], complete=True, note=note)
    return LibraryFoldersDetected(
        proposals=[
            LibraryFolderProposal(radarr=radarr, local=local)
            for radarr, local in detection.proposals.items()
        ],
        complete=detection.complete,
        note=None,
    )


@router.get("/filesystem")
async def get_filesystem(
    path: Annotated[str, Query(max_length=4096, description="An absolute folder path")] = "/",
) -> FilesystemListing:
    """The visible folders in ``path``, for the folder picker: never files, never hidden
    folders, never the data folder's secrets."""
    listing = await asyncio.to_thread(folder_report.browse, path)
    return FilesystemListing(
        path=listing.path,
        parent=listing.parent,
        children=[FilesystemChild(name=name, path=child) for name, child in listing.children],
        truncated=listing.truncated,
        error=listing.error,
    )
