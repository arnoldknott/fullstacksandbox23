import asyncio
import errno
import logging
import os
from collections.abc import AsyncIterable, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import anyio
import magic
from anyio.to_thread import run_sync
from fastapi import HTTPException
from sqlalchemy import func
from sqlmodel import SQLModel, col, select

from core.types import Action, CurrentUserData
from crud.access import ResourceHierarchyCRUD
from crud.base import BaseCRUD
from crud.transactions import hierarchy_transaction
from models.access import AccessLog
from models.data import File, FileCreate, FileUpdate, Link, Number, Text

logger = logging.getLogger(__name__)
FILE_DIRECTORY = Path("/data/appdata/files")
DETECTION_SAMPLE_SIZE = 8192
REPLACE_RETRIES = 3
REPLACE_RETRY_DELAY = 0.1

# Extensible Binary Meta Language (EBML) element identifiers used by WebM:
EBML_SEGMENT = 0x18538067
EBML_TRACKS = 0x1654AE6B
EBML_TRACK_ENTRY = 0xAE
EBML_TRACK_TYPE = 0x83
EBML_CLUSTER = 0x1F43B675
WEBM_VIDEO_TRACK = 1
WEBM_AUDIO_TRACK = 2


def _read_ebml_number(data: bytes, offset: int, keep_marker: bool) -> tuple[int, int]:
    """Reads an EBML variable-length number; returns (value, next offset)."""
    if offset >= len(data) or data[offset] == 0:
        raise ValueError("Invalid or truncated EBML number.")
    length = 8 - data[offset].bit_length() + 1
    if offset + length > len(data):
        raise ValueError("Truncated EBML number.")
    value = int.from_bytes(data[offset : offset + length], "big")
    if not keep_marker:
        value &= (1 << (7 * length)) - 1
        if value == (1 << (7 * length)) - 1:
            value = -1  # unknown size
    return value, offset + length


def _ebml_children(data: bytes, start: int, end: int):
    """Yields (element id, payload start, payload end) for the elements in a range."""
    offset = start
    while offset < end:
        element_id, offset = _read_ebml_number(data, offset, keep_marker=True)
        size, offset = _read_ebml_number(data, offset, keep_marker=False)
        payload_end = end if size < 0 else offset + size
        yield element_id, offset, payload_end
        offset = payload_end


def _track_types(sample: bytes, start: int, end: int) -> set[int]:
    types: set[int] = set()
    for entry_id, entry_start, entry_end in _ebml_children(sample, start, end):
        if entry_id != EBML_TRACK_ENTRY:
            continue
        for child_id, child_start, child_end in _ebml_children(
            sample, entry_start, min(entry_end, end)
        ):
            if child_id == EBML_TRACK_TYPE:
                types.add(int.from_bytes(sample[child_start:child_end], "big"))
    return types


def _webm_track_types(sample: bytes) -> set[int] | None:
    """
    Returns the track types of a WebM sample, or None if the complete track list
    is not inside the sample.
    """
    try:
        for element_id, start, end in _ebml_children(sample, 0, len(sample)):
            if element_id != EBML_SEGMENT:
                continue
            segment_end = min(end, len(sample))
            for child_id, child_start, child_end in _ebml_children(
                sample, start, segment_end
            ):
                if child_id == EBML_CLUSTER:
                    return None
                if child_id == EBML_TRACKS:
                    if child_end > len(sample):
                        return None
                    return _track_types(sample, child_start, child_end)
            return None
    except ValueError:
        return None
    return None


def _refine_webm_media_type(media_type: str, sample: bytes) -> str:
    """libmagic reports every WebM as video; audio-only recordings become audio/webm."""
    if media_type != "video/webm":
        return media_type
    types = _webm_track_types(sample)
    if types and WEBM_VIDEO_TRACK not in types and WEBM_AUDIO_TRACK in types:
        return "audio/webm"
    return media_type


class DataCRUD(BaseCRUD):
    async def update(self, current_user, object_id, new):
        changes = new.model_dump(exclude_unset=True)
        if "id" in changes and changes["id"] != object_id:
            logger.warning(
                "Resource identifiers cannot be changed through content updates."
            )
            raise HTTPException(
                status_code=422, detail="Resource identifiers cannot be changed."
            )
        required = {
            Text: "content",
            Link: "url",
            Number: "value",
            File: "name",
        }[self.model]
        if required in changes and changes[required] is None:
            logger.warning("Required resource content cannot be null.")
            raise HTTPException(status_code=422, detail=f"{required} cannot be null.")
        return await super().update(current_user, object_id, new)

    async def read_labeled(
        self,
        current_user: CurrentUserData | None,
        parent_id: UUID | None,
        label: str | None,
    ):
        if label is not None and parent_id is None:
            logger.warning("Label lookup requires a parent.")
            raise HTTPException(status_code=422, detail="A label requires parent-id.")
        filters = None
        if parent_id is not None:
            edges = await ResourceHierarchyCRUD(session=self.session).read(
                current_user, parent_id=parent_id
            )
            ids = [
                edge.child_id for edge in edges if label is None or edge.label == label
            ]
            filters = [col(self.model.id).in_(ids)]
        return await self.read(current_user=current_user, filters=filters)


class TextCRUD(DataCRUD):
    def __init__(self):
        super().__init__(Text, allow_public_create=True)


class LinkCRUD(DataCRUD):
    def __init__(self):
        super().__init__(Link, allow_public_create=True)


class NumberCRUD(DataCRUD):
    def __init__(self):
        super().__init__(Number, allow_public_create=True)


class FileCRUD(DataCRUD):
    def __init__(self):
        super().__init__(File, allow_public_create=False)

    async def create(
        self,
        object: SQLModel | dict[str, Any],
        current_user: CurrentUserData | None = None,
        *,
        public: bool | None = False,
        public_action: Action | None = None,
        access_policies: Sequence[dict[str, Any]] = (),
        hierarchies: Sequence[dict[str, Any]] = (),
        submitted_id: str | None = None,
    ):
        """Creates a File without content, with its access policies and links."""
        return await self.create_upload(
            self._file_create(object),
            current_user,
            self._empty_body(),
            public=bool(public),
            public_action=public_action,
            access_policies=access_policies,
            hierarchies=hierarchies,
            submitted_id=submitted_id,
        )

    @staticmethod
    def _file_create(object: SQLModel | dict[str, Any]) -> FileCreate:
        if isinstance(object, FileCreate):
            return object
        return FileCreate.model_validate(
            object.model_dump() if isinstance(object, SQLModel) else object
        )

    @staticmethod
    async def _empty_body() -> AsyncIterable[bytes]:
        yield b""

    @staticmethod
    def file_path(file_id: UUID) -> Path:
        return FILE_DIRECTORY / str(file_id)

    @staticmethod
    def _partial_path(file_id: UUID, attempt_id: UUID) -> Path:
        return FILE_DIRECTORY / f"{file_id}.{attempt_id}.partial"

    @staticmethod
    async def _remove_file(path: Path) -> None:
        with anyio.CancelScope(shield=True):
            await run_sync(lambda: path.unlink(missing_ok=True))

    async def create_upload(
        self,
        content: FileCreate,
        current_user: CurrentUserData | None,
        body: AsyncIterable[bytes],
        public: bool = False,
        public_action: Action | None = None,
        access_policies: Sequence[dict[str, Any]] = (),
        hierarchies: Sequence[dict[str, Any]] = (),
        submitted_id: str | None = None,
    ):
        """Streams the bytes first, then stores the File in one hierarchy transaction.

        The transaction creates the row with its size and media type, its submitted
        access policies and links, and installs the bytes before committing. Nothing
        remains after a failure.
        """
        if current_user is None:
            raise HTTPException(status_code=403, detail="File writes require login.")
        relations = self._parse_relations(
            access_policies, hierarchies, submitted_id, public, public_action
        )
        if relations.public and relations.public_action in (Action.write, Action.own):
            raise HTTPException(
                status_code=403,
                detail="Public write access is not allowed for Files.",
            )
        file_id = uuid4()
        partial_path = self._partial_path(file_id, uuid4())
        final_path = self.file_path(file_id)
        installed = False
        try:
            size, sample = await self._write_partial(partial_path, body)
            media_type = await self._detect_media_type(sample)
            async with hierarchy_transaction(self.session, self.hierarchy):
                created = await super().create(
                    {
                        **content.model_dump(),
                        "id": file_id,
                        "media_type": media_type,
                        "size": size,
                    },
                    current_user,
                    public=public,
                    public_action=public_action,
                    access_policies=access_policies,
                    hierarchies=hierarchies,
                    submitted_id=submitted_id,
                )
                self.session.add(
                    AccessLog(
                        resource_id=file_id,
                        identity_id=current_user.user_id,
                        action=Action.write,
                        status_code=200,
                    )
                )
                await self._replace_path(partial_path, final_path)
                installed = True
            return created
        except BaseException as error:
            if installed:
                try:
                    await self._remove_file(final_path)
                except OSError:
                    logger.exception(
                        "Unable to remove File bytes after upload failure."
                    )
            if isinstance(error, OSError):
                logger.exception("Unable to store File bytes.")
                raise HTTPException(
                    status_code=500, detail="File bytes could not be stored."
                ) from error
            raise
        finally:
            await self._remove_file(partial_path)

    async def replace_upload(
        self,
        file_id: UUID,
        current_user: CurrentUserData | None,
        body: AsyncIterable[bytes],
    ):
        if current_user is None:
            raise HTTPException(status_code=403, detail="File writes require login.")
        await self._require_write_access(file_id, current_user)

        attempt_id = uuid4()
        partial_path = self._partial_path(file_id, attempt_id)
        try:
            size, sample = await self._write_partial(partial_path, body)
            media_type = await self._detect_media_type(sample)
            await self._finalise_upload(
                file_id,
                current_user,
                partial_path,
                attempt_id,
                size,
                media_type,
            )
            return await self.read_by_id(file_id, current_user)
        finally:
            await self._remove_file(partial_path)

    @staticmethod
    async def _write_partial(
        partial_path: Path, body: AsyncIterable[bytes]
    ) -> tuple[int, bytes]:
        await run_sync(lambda: partial_path.parent.mkdir(parents=True, exist_ok=True))
        size = 0
        sample = bytearray()
        try:
            with partial_path.open("xb") as partial_file:
                async for chunk in body:
                    if not chunk:
                        continue
                    if len(sample) < DETECTION_SAMPLE_SIZE:
                        sample.extend(chunk[: DETECTION_SAMPLE_SIZE - len(sample)])
                    size += len(chunk)
                    await run_sync(partial_file.write, chunk)
                await run_sync(partial_file.flush)
                await run_sync(os.fsync, partial_file.fileno())
        except BaseException:
            await FileCRUD._remove_file(partial_path)
            raise
        return size, bytes(sample)

    @staticmethod
    async def _detect_media_type(sample: bytes) -> str:
        if not sample:
            return "application/octet-stream"
        try:
            detected = await run_sync(lambda: magic.from_buffer(sample, mime=True))
        except Exception as error:
            logger.exception("File media-type detection failed.")
            raise HTTPException(
                status_code=500, detail="File media-type detection failed."
            ) from error
        return _refine_webm_media_type(detected or "application/octet-stream", sample)

    async def _require_write_access(self, file_id: UUID, current_user: CurrentUserData):
        statement = select(File).where(col(File.id) == file_id)
        statement = self.policy_crud.filters_allowed(
            statement=statement,
            action=Action.write,
            model=File,
            current_user=current_user,
        )
        result = await self.session.exec(statement)
        file_row = result.unique().one_or_none()
        if file_row is None:
            await self.session.rollback()
            raise HTTPException(status_code=404, detail="File not found.")
        await self.session.rollback()
        return file_row

    async def _replace_path(self, source: Path, destination: Path) -> None:
        retryable_errors = {errno.EACCES, errno.EBUSY, errno.EAGAIN, errno.EPERM}
        for attempt in range(REPLACE_RETRIES):
            try:
                await run_sync(os.replace, source, destination)
                return
            except OSError as error:
                if (
                    error.errno not in retryable_errors
                    or attempt + 1 == REPLACE_RETRIES
                ):
                    raise
                await asyncio.sleep(REPLACE_RETRY_DELAY)

    async def _finalise_upload(
        self,
        file_id: UUID,
        current_user: CurrentUserData | None,
        partial_path: Path,
        attempt_id: UUID,
        size: int,
        media_type: str,
    ) -> None:
        if current_user is None:
            raise HTTPException(status_code=403, detail="File writes require login.")

        statement = select(File).where(col(File.id) == file_id)
        statement = self.policy_crud.filters_allowed(
            statement=statement,
            action=Action.write,
            model=File,
            current_user=current_user,
        )
        row_result = await self.session.exec(statement.with_for_update())
        file_row = row_result.unique().one_or_none()
        if file_row is None:
            raise HTTPException(status_code=404, detail="File not found.")

        final_path = self.file_path(file_id)
        backup_path = FILE_DIRECTORY / f"{file_id}.{attempt_id}.old"
        moved_old = False
        installed_new = False
        try:
            if final_path.exists():
                await self._replace_path(final_path, backup_path)
                moved_old = True
            await self._replace_path(partial_path, final_path)
            installed_new = True

            file_row.media_type = media_type
            file_row.size = size
            self.session.add(
                AccessLog(
                    resource_id=file_id,
                    identity_id=current_user.user_id,
                    action=Action.write,
                    status_code=200,
                )
            )
            await self.session.commit()
        except OSError as error:
            with anyio.CancelScope(shield=True):
                await self.session.rollback()
                await self._restore_upload_files(
                    final_path, backup_path, moved_old, installed_new
                )
            logger.exception("Unable to atomically replace File bytes.")
            raise HTTPException(
                status_code=409, detail="File bytes could not be replaced."
            ) from error
        except BaseException:
            with anyio.CancelScope(shield=True):
                await self.session.rollback()
                await self._restore_upload_files(
                    final_path, backup_path, moved_old, installed_new
                )
            raise

        if moved_old:
            try:
                await self._remove_file(backup_path)
            except OSError:
                logger.exception("Unable to remove replaced File backup.")

    async def _restore_upload_files(
        self,
        final_path: Path,
        backup_path: Path,
        moved_old: bool,
        installed_new: bool,
    ) -> None:
        with anyio.CancelScope(shield=True):
            try:
                if moved_old:
                    await self._replace_path(backup_path, final_path)
                elif installed_new:
                    await self._remove_file(final_path)
            except OSError:
                logger.exception(
                    "Unable to restore File bytes after failed finalisation."
                )
                raise HTTPException(
                    status_code=500, detail="File bytes could not be restored."
                )

    async def read_content(self, file_id: UUID, current_user: CurrentUserData | None):
        file_row = await self.read_by_id(file_id, current_user)
        path = self.file_path(file_id)
        try:
            stat_result = await run_sync(path.stat)
        except FileNotFoundError as error:
            raise HTTPException(
                status_code=404, detail="File content not found."
            ) from error
        if stat_result.st_size != file_row.size:
            logger.error("Stored File size does not match its bytes: %s", file_id)
            raise HTTPException(status_code=500, detail="File content is inconsistent.")

        write_version_result = await self.session.exec(
            select(func.max(col(AccessLog.id))).where(
                col(AccessLog.resource_id) == file_id,
                col(AccessLog.action) == Action.write,
                col(AccessLog.status_code) == 200,
            )
        )
        write_version = write_version_result.one() or 0
        etag = f'"{file_id}-{write_version}-{file_row.size}"'
        return file_row, path, etag

    async def update(self, current_user, object_id, new):
        if current_user is None:
            raise HTTPException(status_code=403, detail="File writes require login.")
        if isinstance(new, FileUpdate):
            return await super().update(current_user, object_id, new)
        raise HTTPException(status_code=422, detail="Invalid File update.")

    async def delete(self, current_user, object_id: UUID) -> None:
        await super().delete(current_user, object_id)
        file_path = self.file_path(object_id)
        paths = [file_path, *FILE_DIRECTORY.glob(f"{object_id}.*.partial")]
        paths.extend(FILE_DIRECTORY.glob(f"{object_id}.*.old"))
        with anyio.CancelScope(shield=True):
            for path in paths:
                try:
                    await self._remove_file(path)
                except OSError as error:
                    logger.exception("Unable to remove deleted File data.")
                    raise HTTPException(
                        status_code=500, detail="File data cleanup failed."
                    ) from error
