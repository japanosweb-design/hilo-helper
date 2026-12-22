# pyinstaller empacotar/hilo.spec   ->   dist/HiLo Helper/
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

RAIZ = Path(SPECPATH).parent
datas = [(str(RAIZ / "projeto.json"), "."), (str(RAIZ / "LICENSE"), "."), (str(RAIZ / "hol" / "idiomas"), "hol/idiomas"),
         (str(RAIZ / "hol" / "referencias"), "hol/referencias")]
datas += collect_data_files("rapidocr")
if (RAIZ / "cartas" / "cards.json").exists():        # pacote de cartas junto: a primeira abertura não depende da internet
    datas.append((str(RAIZ / "cartas"), "cartas"))

a = Analysis([str(RAIZ / "hol" / "__main__.py")], pathex=[str(RAIZ)], datas=datas,
             hiddenimports=collect_submodules("rapidocr", filter=lambda m: ".pytorch" not in m and ".paddle" not in m))
a.binaries = [b for b in a.binaries if "videoio_ffmpeg" not in b[0]]       # 40 MB de vídeo que o app não usa
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="HiLo Helper", console=False, upx=False,
          icon=str(RAIZ / "empacotar" / "hilo.ico"))
COLLECT(exe, a.binaries, a.datas, name="HiLo Helper", upx=False)
