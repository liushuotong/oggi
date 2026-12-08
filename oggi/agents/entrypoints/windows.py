"""Parse a TUI command with Windows quoting and literal path separators."""
import ctypes
from ctypes import wintypes


def split_command(text):
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    split.restype = ctypes.POINTER(wintypes.LPWSTR)
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = [wintypes.HLOCAL]
    free.restype = wintypes.HLOCAL
    count = ctypes.c_int()
    # The Windows API treats argv[0] specially. Supply a program name.
    argv = split("oggi " + text, ctypes.byref(count))
    if not argv:
        raise ctypes.WinError()
    try:
        return argv[1:count.value]
    finally:
        free(ctypes.cast(argv, wintypes.HLOCAL))
