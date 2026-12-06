# PyInstaller recipe for the Windows app. Build it with packaging/build_windows.ps1,
# which also adds ExifTool and FFmpeg next to ImageSorter.exe.
import os
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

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
           (os.path.join(SRC, "imagesorter", "data"), os.path.join("imagesorter", "data"))],
    hiddenimports=collect_submodules("imagesorter") + ["onnxruntime", "tokenizers"] + WINRT,
    # Optional parts of onnxruntime (model conversion tools) are not needed to run a model.
    excludes=["tkinter", "pytest", "sympy", "torch", "onnxruntime.transformers", "onnxruntime.quantization",
              "onnxruntime.tools", "matplotlib", "IPython"],
    noarchive=False,
)
# FFmpeg is shipped once, in the ffmpeg folder next to the exe, not inside imageio-ffmpeg.
a.datas = [d for d in a.datas if not d[0].replace("\\", "/").startswith("imageio_ffmpeg/binaries/ffmpeg")]
a.binaries = [b for b in a.binaries if not b[0].replace("\\", "/").startswith("imageio_ffmpeg/binaries/ffmpeg")]

version_file = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    nums = tuple(int(x) for x in (__version__.split(".") + ["0", "0", "0"])[:4])
    version_file = VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("FileDescription", "ImageSorter"),
                StringStruct("ProductName", "ImageSorter"),
                StringStruct("FileVersion", __version__),
                StringStruct("ProductVersion", __version__),
                StringStruct("OriginalFilename", "ImageSorter.exe"),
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
    version=version_file,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="ImageSorter", upx=False)
