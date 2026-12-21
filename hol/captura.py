"""Formas de pegar a imagem do celular espelhado.

- janela: fotografa a área da janela de espelhamento (scrcpy, AirPlay etc.) pelo título.
- adb:    pede o print direto ao Android (não depende de janela, um pouco mais lento).
- regiao: fotografa um retângulo fixo da tela.
"""
from __future__ import annotations

import subprocess
import sys

import cv2
import numpy as np

EH_WINDOWS = sys.platform.startswith("win")


def _preparar_dpi():
    """Sem isso o Windows devolve coordenadas 'escaladas' e o recorte sai torto."""
    if not EH_WINDOWS:
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def listar_janelas() -> list:
    """[(hwnd, titulo)] das janelas visíveis com título."""
    if not EH_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    saida = []
    PROTO = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                saida.append((hwnd, buf.value))
        return True

    user32.EnumWindows(PROTO(cb), 0)
    return saida


def _abrir_mss():
    import mss
    fabrica = getattr(mss, "MSS", None) or mss.mss
    return fabrica()


def _printwindow(hwnd, larg: int, alt: int):
    """Pede ao Windows o conteúdo da própria janela (funciona mesmo com outra janela por cima).
    Devolve BGR ou None se a janela não aceitar esse tipo de captura."""
    import ctypes
    from ctypes import wintypes
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    user32.GetDC.restype, user32.GetDC.argtypes = wintypes.HDC, [wintypes.HWND]
    user32.ReleaseDC.restype, user32.ReleaseDC.argtypes = ctypes.c_int, [wintypes.HWND, wintypes.HDC]
    user32.PrintWindow.restype, user32.PrintWindow.argtypes = wintypes.BOOL, [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    gdi32.CreateCompatibleDC.restype, gdi32.CreateCompatibleDC.argtypes = wintypes.HDC, [wintypes.HDC]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype, gdi32.SelectObject.argtypes = wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.DeleteObject.restype, gdi32.DeleteObject.argtypes = wintypes.BOOL, [wintypes.HGDIOBJ]
    gdi32.DeleteDC.restype, gdi32.DeleteDC.argtypes = wintypes.BOOL, [wintypes.HDC]

    dc = user32.GetDC(hwnd)
    if not dc:
        return None
    mem = bmp = antigo = None
    try:
        mem = gdi32.CreateCompatibleDC(dc)
        bmp = gdi32.CreateCompatibleBitmap(dc, larg, alt)
        if not mem or not bmp:
            return None
        antigo = gdi32.SelectObject(mem, bmp)
        ok = user32.PrintWindow(hwnd, mem, 0x1 | 0x2)      # só a área útil + conteúdo acelerado por GPU
        gdi32.SelectObject(mem, antigo)
        antigo = None
        if not ok:
            return None
        cab = BITMAPINFOHEADER()
        cab.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        cab.biWidth, cab.biHeight = larg, -alt             # negativo = linhas de cima para baixo
        cab.biPlanes, cab.biBitCount, cab.biCompression = 1, 32, 0
        buf = ctypes.create_string_buffer(larg * alt * 4)
        linhas = gdi32.GetDIBits(mem, bmp, 0, alt, buf, ctypes.byref(cab), 0)
        if linhas != alt:
            return None
        img = np.frombuffer(buf, dtype=np.uint8).reshape(alt, larg, 4)[:, :, :3].copy()
        return img if int(img.max()) > 24 else None        # tudo preto = a janela não suporta
    finally:
        if antigo:
            gdi32.SelectObject(mem, antigo)
        if bmp:
            gdi32.DeleteObject(bmp)
        if mem:
            gdi32.DeleteDC(mem)
        user32.ReleaseDC(hwnd, dc)


class CapturaJanela:
    descricao = "janela"

    def __init__(self, titulo):
        # aceita um trecho de título ou uma lista deles (vale a primeira janela que bater com qualquer um)
        lista = titulo if isinstance(titulo, (list, tuple)) else [titulo]
        self.titulos = [str(t).lower() for t in lista if t]
        self.titulo = " / ".join(self.titulos)
        self.sct = None
        self.erro = ""
        self.metodo = ""           # "direta" (lê a janela mesmo coberta) ou "tela" (precisa estar visível)
        self.janela = ""
        self._direta_ok = True
        _preparar_dpi()

    def _achar(self):
        janelas = [(h, t) for h, t in listar_janelas() if "higher or lower - ajudante" not in t.lower()]
        for trecho in self.titulos:                  # a ordem da lista é a ordem de preferência
            for h, t in janelas:
                if trecho in t.lower():
                    return h, t
        return None

    def capturar(self):
        if not EH_WINDOWS:
            self.erro = "captura por janela só funciona no Windows"
            return None
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        achada = self._achar()
        if not achada:
            self.erro = f'não achei janela com "{self.titulo}" no título (veja iniciar.bat --listar-janelas)'
            return None
        hwnd, self.janela = achada
        if user32.IsIconic(hwnd):
            self.erro = "a janela do celular está minimizada"
            return None
        rc = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rc))
        pt = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        larg, alt = rc.right - rc.left, rc.bottom - rc.top
        if larg < 120 or alt < 200:
            self.erro = "a janela do celular está pequena demais"
            return None
        if self._direta_ok:
            try:
                img = _printwindow(hwnd, int(larg), int(alt))
            except Exception:
                img = None
            if img is not None:
                self.metodo, self.erro = "direta", ""
                return img
            self._direta_ok = False            # esta janela não aceita: daqui em diante fotografa a tela
        if self.sct is None:
            self.sct = _abrir_mss()
        bruto = np.array(self.sct.grab({"left": int(pt.x), "top": int(pt.y), "width": int(larg), "height": int(alt)}))
        self.metodo, self.erro = "tela", ""
        return np.ascontiguousarray(bruto[:, :, :3])


class CapturaRegiao:
    descricao = "região"

    def __init__(self, regiao):
        self.regiao = [int(v) for v in regiao]
        self.sct = None
        self.erro = ""
        _preparar_dpi()

    def capturar(self):
        if self.sct is None:
            self.sct = _abrir_mss()
        x, y, w, h = self.regiao
        bruto = np.array(self.sct.grab({"left": x, "top": y, "width": w, "height": h}))
        return np.ascontiguousarray(bruto[:, :, :3])


class CapturaAdb:
    descricao = "adb"

    def __init__(self, adb: str = "adb", serial: str = ""):
        self.cmd = [adb] + (["-s", serial] if serial else []) + ["exec-out", "screencap", "-p"]
        self.erro = ""

    def capturar(self):
        try:
            extra = {"creationflags": 0x08000000} if EH_WINDOWS else {}   # sem abrir janela preta
            r = subprocess.run(self.cmd, capture_output=True, timeout=8, **extra)
        except FileNotFoundError:
            self.erro = "adb não encontrado (instale o scrcpy/platform-tools ou ajuste 'adb' no config.json)"
            return None
        except subprocess.TimeoutExpired:
            self.erro = "o adb demorou demais para responder"
            return None
        if r.returncode != 0 or len(r.stdout) < 1000:
            self.erro = "adb sem imagem: " + (r.stderr.decode(errors="ignore").strip()[:80] or "celular conectado e autorizado?")
            return None
        img = cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            self.erro = "não consegui decodificar o print do adb"
            return None
        self.erro = ""
        return img


def criar(cfg: dict):
    modo = (cfg.get("modo") or "janela").lower()
    if modo == "adb":
        return CapturaAdb(cfg.get("adb") or "adb", cfg.get("serial") or "")
    if modo in ("regiao", "região"):
        return CapturaRegiao(cfg.get("regiao") or [0, 0, 450, 950])
    return CapturaJanela(cfg.get("titulo_janela") or "MADFUT")


def main(argv=None) -> int:
    """Teste rápido:  python -m hol.captura "trecho do título"  -> salva debug/teste_captura.png"""
    import sys as _sys
    from pathlib import Path
    args = list(_sys.argv[1:] if argv is None else argv)
    titulo = args[0] if args else "MADFUT"
    _preparar_dpi()
    cap = CapturaJanela(titulo)
    img = cap.capturar()
    if img is None:
        print("sem imagem:", cap.erro)
        return 1
    pasta = Path(__file__).resolve().parent.parent / "debug"
    pasta.mkdir(exist_ok=True)
    cv2.imwrite(str(pasta / "teste_captura.png"), img)
    print(f'janela "{cap.janela}" capturada pelo modo {cap.metodo}: {img.shape[1]}x{img.shape[0]} -> debug/teste_captura.png')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
