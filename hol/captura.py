"""Formas de pegar a imagem do celular espelhado.

- janela: fotografa a área da janela de espelhamento (scrcpy, AirPlay etc.) pelo título.
- adb:    pede o print direto ao Android (não depende de janela, um pouco mais lento).
- regiao: fotografa um retângulo fixo da tela.

Cada captura tem capturar() -> imagem ou None; no segundo caso, `erro` traz o código do estado
("estado.<erro>" nos textos) e `detalhe` a mensagem técnica. Para outro sistema, basta uma classe assim.
"""
from __future__ import annotations

import os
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
    """[(hwnd, titulo)] das janelas visíveis com título, menos as deste programa."""
    if not EH_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    saida = []
    PROTO = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        pid, oculta = wintypes.DWORD(), ctypes.c_int()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        # apps da Store suspensos continuam "visíveis", mas ocultos pelo sistema (14 = DWMWA_CLOAKED)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(oculta), 4)
        if user32.IsWindowVisible(hwnd) and pid.value != os.getpid() and not oculta.value:
            n = user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                saida.append((hwnd, buf.value))
        return True

    user32.EnumWindows(PROTO(cb), 0)
    return saida


def programa(hwnd) -> str:
    """Nome do executável dono da janela ("scrcpy.exe"), ou "" se o sistema não deixar ver."""
    import ctypes
    from ctypes import wintypes
    k32, pid = ctypes.WinDLL("kernel32"), wintypes.DWORD()
    k32.OpenProcess.restype = wintypes.HANDLE
    ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    alca = k32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not alca:
        return ""
    buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    ok = k32.QueryFullProcessImageNameW(wintypes.HANDLE(alca), 0, buf, ctypes.byref(n))
    k32.CloseHandle(wintypes.HANDLE(alca))
    return buf.value.rsplit("\\", 1)[-1].lower() if ok else ""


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
        self.sct = None
        self.erro = self.detalhe = ""
        self.metodo = ""           # "direta" (lê a janela mesmo coberta) ou "tela" (precisa estar visível)
        self.janela = ""
        self._direta_ok = True
        _preparar_dpi()

    def _achar(self):
        janelas = listar_janelas()
        for trecho in self.titulos:                  # a ordem da lista é a ordem de preferência
            for bate in (str.__eq__, str.__contains__):      # título igual ganha de título parecido
                for h, t in janelas:
                    if bate(t.lower(), trecho):
                        return h, t
        return None

    def capturar(self):
        if not EH_WINDOWS:
            self.erro = "so_windows"
            return None
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        achada = self._achar()
        if not achada:
            self.erro = "sem_janela"
            return None
        hwnd, self.janela = achada
        if user32.IsIconic(hwnd):
            self.erro = "minimizada"
            return None
        rc = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rc))
        pt = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        larg, alt = rc.right - rc.left, rc.bottom - rc.top
        if larg < 120 or alt < 200:
            self.erro = "janela_pequena"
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
        self.erro = self.detalhe = ""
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
        self.erro = self.detalhe = ""

    def capturar(self):
        try:
            extra = {"creationflags": 0x08000000} if EH_WINDOWS else {}   # sem abrir janela preta
            r = subprocess.run(self.cmd, capture_output=True, timeout=8, **extra)
        except FileNotFoundError:
            self.erro, self.detalhe = "erro_captura", "adb não encontrado"
            return None
        except subprocess.TimeoutExpired:
            self.erro, self.detalhe = "erro_captura", "o adb demorou demais para responder"
            return None
        if r.returncode != 0 or len(r.stdout) < 1000:
            self.erro, self.detalhe = "erro_captura", "adb sem imagem: " + r.stderr.decode(errors="ignore").strip()[:80]
            return None
        img = cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            self.erro, self.detalhe = "erro_captura", "não consegui decodificar a imagem do adb"
            return None
        self.erro = ""
        return img


def criar(cfg: dict):
    modo = (cfg.get("modo") or "janela").lower()
    if modo == "adb":
        return CapturaAdb(cfg.get("adb") or "adb", cfg.get("serial") or "")
    if modo in ("regiao", "região"):
        return CapturaRegiao(cfg.get("regiao") or [0, 0, 450, 950])
    return CapturaJanela(cfg.get("titulo_janela") or "AirMirror")

