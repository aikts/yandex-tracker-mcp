"""Windows handle checks for confined local attachment access.

The Windows file APIs exposed by Python do not provide the POSIX dir_fd and
O_NOFOLLOW walk used by _attachment_file. That is why this module calls Win32
through ctypes. The source path can change between resolve() and open(), so
GetFinalPathNameByHandleW confirms where the actual opened handle points before
the upload reads any bytes.

Downloads need the directory to stay stable across several pathname operations:
create the staging file, rename it once complete, and clean it up on failure.
CreateFileW opens the destination directory and each ancestor from the root
down, without FILE_SHARE_DELETE. Windows then denies renaming or deleting those
directories while the handles are open. FILE_FLAG_OPEN_REPARSE_POINT lets the
code inspect and reject junctions and symlinks themselves.

This module supplies only the Windows checks. _attachment_file owns the file
streams, byte limits, temporary names, and cancellation handling.
"""

import ctypes
import msvcrt
import os
import stat
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from ctypes import wintypes
from pathlib import Path

if sys.platform == "win32":
    FILE_READ_ATTRIBUTES = 0x80
    FILE_SHARE_READ = 0x01
    FILE_SHARE_WRITE = 0x02
    OPEN_EXISTING = 3
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _get_final_path = kernel32.GetFinalPathNameByHandleW
    _get_final_path.argtypes = (
        wintypes.HANDLE,
        wintypes.LPWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
    )
    _get_final_path.restype = wintypes.DWORD
    _create_file = kernel32.CreateFileW
    _create_file.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    _create_file.restype = wintypes.HANDLE
    _close_handle = kernel32.CloseHandle
    _close_handle.argtypes = (wintypes.HANDLE,)
    _close_handle.restype = wintypes.BOOL

    def _comparison_path(name: str) -> Path:
        # Both the configured path and the handle path can use extended syntax.
        # Volume GUIDs have no drive-letter spelling, so keep their prefix.
        if name[:8].casefold() == "\\\\?\\unc\\":
            return Path("\\\\" + name[8:])
        if name.startswith("\\\\?\\") and name[5:7] == ":\\":
            return Path(name[4:])
        return Path(name)

    def _verify_windows_handle(handle: int, path: Path) -> None:
        """Compare the handle path with the expected canonical path.

        Normalize Win32 device prefixes, including the UNC form. Compare path
        components exactly because NTFS can enable per-directory case sensitivity.
        """
        buffer = ctypes.create_unicode_buffer(32768)
        length = _get_final_path(handle, buffer, len(buffer), 0)
        if not 0 < length < len(buffer):
            raise ValueError
        opened = _comparison_path(buffer.value)
        expected = _comparison_path(str(path))
        if (
            opened.anchor.casefold() != expected.anchor.casefold()
            or opened.parts[1:] != expected.parts[1:]
        ):
            raise ValueError

    @contextmanager
    def pin_directory(directory: Path) -> Iterator[None]:
        """Verify and hold the directory chain until the download is published."""
        with ExitStack() as stack:
            for path in (*reversed(directory.parents), directory):
                handle = _create_file(
                    str(path),
                    FILE_READ_ATTRIBUTES,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    None,
                    OPEN_EXISTING,
                    FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
                    None,
                )
                if handle is None or handle == INVALID_HANDLE_VALUE:
                    raise OSError
                stack.callback(_close_handle, handle)
                if (
                    os.lstat(path).st_file_attributes
                    & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise ValueError
                _verify_windows_handle(handle, path)
            yield

    def open_file(root: Path, parts: tuple[str, ...], flags: int) -> int:
        """Open a candidate and verify its handle before returning the descriptor."""
        # Reject devices and paths that resolve through a symlink or junction.
        path = root.joinpath(*parts)
        resolved = path.resolve(strict=True)
        if (
            resolved != path
            or resolved.anchor.casefold() != root.anchor.casefold()
            or resolved.parts[1 : len(root.parts)] != root.parts[1:]
            or not resolved.is_file()
        ):
            raise ValueError
        fd = os.open(resolved, flags)
        # A directory can be replaced between resolve() and open(). Check the
        # path of the actual handle before the caller reads any bytes.
        try:
            _verify_windows_handle(msvcrt.get_osfhandle(fd), resolved)
        except BaseException:
            os.close(fd)
            raise
        return fd
