# PyInstaller recipe for the Windows app. Build it with packaging/build_windows.ps1,
# which also adds ExifTool and FFmpeg next to ImageSorter.exe.
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = os.path.dirname(SPECPATH)
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
from imagesorter import __version__  # noqa: E402

# Windows OCR goes through pywinrt, which loads the namespaces it returns
# (collections, languages, buffers) at run time, out of PyInstaller's sight.
WINRT = [
    "winrt.windows.foundation", "winrt.windows.foundation.collections", "winrt.windows.globalization",
    "winrt.windows.graphics.imaging", "winrt.windows.media.ocr", "winrt.windows.storage.streams",
] if sys.platform == "win32" else []

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[SRC],
    # onnxruntime-directml brings DirectML.dll next to its own DLLs.
    binaries=collect_dynamic_libs("onnxruntime"),
    datas=[(os.path.join(SRC, "imagesorter", "ui"), os.path.join("imagesorter", "ui")),
           (os.path.join(SRC, "imagesorter", "data"), os.path.join("imagesorter", "data"))]
          # Time zones for GPS logs: Windows has no zone database, zoneinfo reads it from tzdata.
          + collect_data_files("tzdata"),
    hiddenimports=collect_submodules("imagesorter") + collect_submodules("tzdata")
    + ["onnxruntime", "tokenizers", "pystray._win32"] + WINRT,
    # Optional parts of onnxruntime (model conversion tools) are not needed to run a model.
    excludes=["tkinter", "pytest", "sympy", "torch", "onnxruntime.transformers", "onnxruntime.quantization",
              "onnxruntime.tools", "matplotlib", "IPython"],
    noarchive=False,
)
# FFmpeg is shipped once, in the ffmpeg folder next to the exe, not inside imageio-ffmpeg.
a.datas = [d for d in a.datas if not d[0].replace("\\", "/").startswith("imageio_ffmpeg/binaries/ffmpeg")]
a.binaries = [b for b in a.binaries if not b[0].replace("\\", "/").startswith("imageio_ffmpeg/binaries/ffmpeg")]

# ImageSorter-mcp.exe: the console program Claude Desktop starts (imagesorter.mcp). It shares the
# app's libraries: everything it imports is already in the app's archive.
mcp = Analysis([os.path.join(SPECPATH, "mcp_launcher.py")], pathex=[SRC], excludes=["tkinter", "pytest"],
               noarchive=False)


def version_info(original: str, description: str):
    if sys.platform != "win32":
        return None
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    nums = tuple(int(x) for x in (__version__.split(".") + ["0", "0", "0"])[:4])
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("FileDescription", description),
                StringStruct("ProductName", "ImageSorter"),
                StringStruct("CompanyName", "patschgo"),
                StringStruct("LegalCopyright", "© 2026 patschgo"),
                StringStruct("FileVersion", __version__),
                StringStruct("ProductVersion", __version__),
                StringStruct("OriginalFilename", original),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
        ],
    )


pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ImageSorter",
    console=False,
    icon=os.path.join(SPECPATH, "ImageSorter.ico"),
    version=version_info("ImageSorter.exe", "ImageSorter"),
    upx=False,
)
mcp_exe = EXE(
    pyz,
    mcp.scripts,
    [],
    exclude_binaries=True,
    name="ImageSorter-mcp",
    console=True,
    icon=os.path.join(SPECPATH, "ImageSorter.ico"),
    version=version_info("ImageSorter-mcp.exe", "ImageSorter for Claude Desktop"),
    upx=False,
)
coll = COLLECT(exe, mcp_exe, a.binaries, a.datas, name="ImageSorter", upx=False)
