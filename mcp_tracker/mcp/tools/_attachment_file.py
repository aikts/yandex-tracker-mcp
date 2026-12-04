"""Read and save attachments inside the operator's configured directory.

Tool arguments and Tracker filenames can be untrusted. A string check followed
by ordinary open() leaves a gap for a symlink or a changed directory between
validation and opening. The opener checks the object that the operating system
actually uses. POSIX walks verified directory descriptors without following
links. Windows uses the handle checks in _attachment_file_windows.

Uploads use a relative path, accept only an opened regular file, and reject
files with multiple hard links. AnyIO runs the open and chunk reads off the
event loop. The open descriptor fixes the identity of the source file for the
upload. Callers must keep its contents stable while it is read.

Downloads are created exclusively under a generated .part name in the verified
directory. The final name is published after all bytes have been written and the
file has closed, with no overwrite of an existing destination. Cleanup owns the
same directory throughout the operation. In normal MCP cancellation, the
in-flight disk write finishes before the file closes and the partial name is
removed. A cancelled operation reaches a cancellation check before publication.

The installer controls the root directory and its filesystem permissions. Tool
results and filesystem errors use relative names or generic messages so the
configured absolute path stays private.
"""

import os
import re
import stat
import sys
from collections.abc import AsyncIterable, AsyncIterator, Iterator
from contextlib import (
    ExitStack,
    asynccontextmanager,
    contextmanager,
    suppress,
)
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from anyio import CancelScope, open_file as open_async_file, to_thread
from anyio.lowlevel import checkpoint_if_cancelled

from mcp_tracker.mcp.errors import TrackerError
from mcp_tracker.mcp.tools._attachment_progress import AttachmentProgress

if sys.platform == "win32":
    from mcp_tracker.mcp.tools._attachment_file_windows import open_file, pin_directory


MAX_ATTACHMENT_SIZE = 128 * 1024 * 1024
CHUNK_SIZE = 64 * 1024


def _attachment_path(file_path: str) -> PureWindowsPath:
    """Accept the same relative-path syntax on POSIX and Windows."""
    # Parse both separators on every platform and reject drive-relative paths,
    # UNC paths, alternate streams and Windows components subject to trimming.
    path = PureWindowsPath(file_path)
    if (
        path.anchor
        or not path.parts
        or any(
            part == ".."
            or part.endswith((".", " "))
            or ":" in part
            or any(ord(char) < 32 for char in part)
            for part in path.parts
        )
    ):
        raise TrackerError("Pass a relative file path inside the upload directory.")
    return path


@contextmanager
def _open_directory(path: Path) -> Iterator[int | None]:
    """Hold the verified directory while the caller works inside it."""
    if sys.platform == "win32":
        with pin_directory(path):
            yield None
        return

    # Open each component relative to its parent and refuse symlinks at
    # every step. All writes and cleanup use the resulting directory handle.
    # Looking up a known child needs search (x) permission on its parent.
    # Asking for a readable directory would also require permission to list it.
    access = getattr(os, "O_SEARCH", getattr(os, "O_PATH", os.O_RDONLY))
    flags = access | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        yield directory
    finally:
        os.close(directory)


def _open_file(root: Path, parts: tuple[str, ...], flags: int) -> int:
    if sys.platform == "win32":
        return open_file(root, parts, flags)

    with _open_directory(root.joinpath(*parts[:-1])) as directory:
        # Opening a FIFO for inspection must not block.
        return os.open(
            parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )


@asynccontextmanager
async def open_attachment(
    root: Path,
    file_path: str,
    filename: str | None = None,
    *,
    progress: AttachmentProgress | None = None,
) -> AsyncIterator[tuple[str, AsyncIterator[bytes]]]:
    """Yield the stored name and a chunk stream while owning the source file.

    Use fstat on the opened descriptor so the file type, link count and size
    belong to the same object that will be read. An early or late EOF means the
    size changed during the upload. Close the file even when the caller cancels.
    """
    path = _attachment_path(file_path)
    if filename and (
        any(char in filename for char in "/\\:")
        or any(ord(char) < 32 for char in filename)
        or filename in (".", "..")
    ):
        raise TrackerError("Pass a filename without directories or control characters.")

    def opener(_name: str, flags: int) -> int:
        return _open_file(root, path.parts, flags)

    # Keep both the descriptor walk and the reads off the event loop.
    # A relative name also keeps the root out of the file object's repr.
    try:
        file = await open_async_file(path.as_posix(), "rb", opener=opener)
    except FileNotFoundError:
        raise TrackerError(
            "Could not open the file at that relative path in the attachment directory. "
            "Confirm the filename or relative subpath with the user."
        ) from None
    except (OSError, ValueError, RuntimeError):
        raise TrackerError("Could not open the file in the upload directory.") from None

    try:
        try:
            info = os.fstat(file.wrapped.fileno())
        except OSError:
            raise TrackerError(
                "Could not open the file in the upload directory."
            ) from None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            raise TrackerError("Pass a regular file in the upload directory.")
        if info.st_size > MAX_ATTACHMENT_SIZE:
            raise TrackerError(
                f"The file exceeds the {MAX_ATTACHMENT_SIZE // 1024 // 1024} MiB upload limit."
            )

        async def chunks() -> AsyncIterator[bytes]:
            remaining = info.st_size
            try:
                while remaining:
                    chunk = await file.read(min(remaining, CHUNK_SIZE))
                    if not chunk:
                        raise TrackerError("The file changed during upload.")
                    remaining -= len(chunk)
                    yield chunk
                    if progress is not None:
                        await progress.update(info.st_size - remaining, info.st_size)
                if await file.read(1):
                    raise TrackerError("The file changed during upload.")
                if progress is not None:
                    await progress.update(info.st_size, info.st_size, final=True)
            except OSError:
                raise TrackerError("Could not read the file during upload.") from None

        yield filename or path.name, chunks()
    finally:
        with CancelScope(shield=True):
            await file.aclose()


@contextmanager
def _local_save_errors() -> Iterator[None]:
    try:
        yield
    except (OSError, ValueError):
        raise TrackerError(
            "Could not save the attachment in the local attachment directory."
        ) from None


async def save_attachment(
    root: Path,
    original_name: str,
    chunks: AsyncIterable[bytes],
    *,
    progress: AttachmentProgress | None = None,
) -> tuple[str, int]:
    """Stream to a partial file and return the final relative name and byte count.

    POSIX hard-links the closed staging file to its final name, then removes the
    staging name. This keeps publication atomic without replacing a preexisting
    file and requires hard-link support on the target filesystem. Windows rename
    already fails if the final name exists.
    """
    suffix = PureWindowsPath(original_name).suffix
    if re.fullmatch(r"\.[A-Za-z0-9]{1,12}", suffix) is None:
        suffix = ""
    # The suffix is the only part borrowed from the original filename.
    basename = uuid4().hex
    file_path = f"{basename}{suffix}"
    partial_name = f".{basename}.part"

    with ExitStack() as stack:
        with _local_save_errors():
            directory = stack.enter_context(_open_directory(root))
            partial = root / partial_name if directory is None else Path(partial_name)
            destination = root / file_path if directory is None else Path(file_path)

            def opener(name: str, flags: int) -> int:
                return os.open(name, flags, 0o600, dir_fd=directory)

            file = open(partial, "xb", opener=opener)

        try:
            size = 0
            try:
                async for chunk in chunks:
                    with _local_save_errors():
                        # Wait for writes already running in the worker before closing.
                        size += await to_thread.run_sync(file.write, chunk)
                    if progress is not None:
                        await progress.update(size)
            finally:
                with CancelScope(shield=True), _local_save_errors():
                    await to_thread.run_sync(file.close)

            if progress is not None:
                await progress.update(size, final=True)
            await checkpoint_if_cancelled()
            with _local_save_errors():
                if sys.platform == "win32":
                    os.rename(partial, destination)
                else:
                    # Publish the complete file without replacing an existing name.
                    os.link(
                        partial,
                        destination,
                        src_dir_fd=directory,
                        dst_dir_fd=directory,
                        follow_symlinks=False,
                    )
        finally:
            with _local_save_errors(), suppress(FileNotFoundError):
                os.unlink(partial, dir_fd=directory)

    return file_path, size
