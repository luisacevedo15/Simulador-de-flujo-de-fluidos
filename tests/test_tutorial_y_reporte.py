"""Pruebas del botón y reproductor de tutorial y del respaldo en reportes de error."""

import io
import json
import os
import urllib.error

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QApplication

from ui.constantes import CORREO_REPORTES
from ui.reporte_errores import enviar_reporte_error
from ui.tutorial import (
    DialogoTutorialVideo,
    ReproductorVideoAudio,
    _extraer_pcm_estereo_s16,
    _resolver_ruta_tutorial,
)
from ui.ventana.principal import MainWindow


class _RespFalsa:
    def __init__(self, payload):
        self._buf = io.BytesIO(payload)

    def read(self, size=-1):
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


@pytest.fixture(scope="module")
def ventana():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    w.show()
    app.processEvents()
    yield w
    try:
        w.canvas_view.scene().selectionChanged.disconnect()
    except Exception:
        pass
    w.close()
    w.deleteLater()
    app.processEvents()


def test_boton_tutorial_encima_de_error_y_abre_presentacion(ventana):
    w = ventana
    assert hasattr(w, "btn_tutorial")
    assert hasattr(w, "btn_reportar_error")
    assert hasattr(w, "btn_github")
    assert w.btn_tutorial.text() == "TUTORIAL"
    assert not w.btn_tutorial.icon().isNull()

    # Ubicación vertical: TUTORIAL encima de ERROR y ERROR encima de GITHUB
    assert w.btn_tutorial.y() < w.btn_reportar_error.y()
    assert w.btn_reportar_error.y() < w.btn_github.y()

    # El texto TUTORIAL usa 9 px y debe caber holgadamente en plataformas con fuentes del sistema
    assert w.btn_tutorial.font().pixelSize() == 9
    if QApplication.instance().platformName().lower() != "offscreen":
        fm = w.btn_tutorial.fontMetrics()
        assert fm.horizontalAdvance(w.btn_tutorial.text()) <= w.btn_tutorial.width() - 4

    antes = w._serializar_proyecto()
    QTest.mouseClick(w.btn_tutorial, Qt.LeftButton)
    QApplication.processEvents()

    dlg = w._dialogo_tutorial
    assert isinstance(dlg, DialogoTutorialVideo)
    assert dlg.isVisible()

    # Instancia única al volver a pulsar
    w.mostrar_tutorial_proyecto()
    assert w._dialogo_tutorial is dlg

    video = dlg.video
    assert not video.ultimo_error
    assert not video.imagen.isNull()
    assert video.imagen.width() == 1182 and video.imagen.height() == 720
    assert video.duracion > 300_000

    video.pausar()
    assert not video.temporizador.isActive()
    video.buscar(15_000)
    assert 14_900 <= video.posicion <= 15_200
    assert w._serializar_proyecto() == antes

    dlg.close()
    QApplication.processEvents()
    assert video.contenedor is None
    assert not video.temporizador.isActive()
    assert w._dialogo_tutorial is None


def test_tutorial_video_ausente_emite_fallo_controlado(ventana, tmp_path):
    reproductor = ReproductorVideoAudio(habilitar_audio=False)
    errores = QSignalSpy(reproductor.fallo)
    reproductor.cargar(str(tmp_path / "inexistente.mp4"))
    assert len(errores) == 1
    assert reproductor.ultimo_error
    assert reproductor.contenedor is None

    dlg = DialogoTutorialVideo(ventana, ruta_video=str(tmp_path / "inexistente.mp4"))
    try:
        assert not dlg.error.isHidden()
        assert "Abrir externo" in dlg.error.text()
    finally:
        dlg.close()
        dlg.deleteLater()


def test_tutorial_ruta_local_presentacion_existe():
    assert os.path.isfile(_resolver_ruta_tutorial())


def test_tutorial_audio_pcm_sin_relleno_de_alineacion():
    import av

    ruta = _resolver_ruta_tutorial()
    contenedor = av.open(ruta)
    try:
        stream = contenedor.streams.audio[0]
        remuestreador = av.AudioResampler(format="s16", layout="stereo", rate=48000)
        revisados = 0
        for frame in contenedor.decode(stream):
            pcm = _extraer_pcm_estereo_s16(frame, remuestreador)
            assert len(pcm) == frame.samples * 4 == 4096
            assert len(pcm) % 4 == 0
            revisados += 1
            if revisados >= 10:
                break
        assert revisados == 10
    finally:
        contenedor.close()


@pytest.mark.parametrize("con_imagen", [False, True])
def test_reporte_error_respaldo_automatico_si_webhook_da_403(con_imagen):
    peticiones = []

    def fake_urlopen(req, timeout=0):
        peticiones.append((req.full_url, req.data, dict(req.header_items())))
        if "script.google.com" in req.full_url:
            raise urllib.error.HTTPError(
                req.full_url, 403, "Forbidden", hdrs=None, fp=io.BytesIO(b"Acceso denegado")
            )
        return _RespFalsa(b'{"success": "true", "message": "OK"}')

    bytes_img = None
    if con_imagen:
        pm = QPixmap(64, 48)
        pm.fill(Qt.blue)
        from PyQt5.QtCore import QBuffer, QByteArray, QIODevice

        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.WriteOnly)
        pm.save(buf, "PNG")
        buf.close()
        bytes_img = bytes(ba)

    ok = enviar_reporte_error(
        "Prueba con 403 en webhook",
        bytes_imagen=bytes_img,
        nombre_imagen="captura.png" if con_imagen else None,
        url_webhook="https://script.google.com/macros/s/roto/exec",
        urlopen=fake_urlopen,
    )
    assert ok is True
    assert len(peticiones) == 2
    assert "script.google.com" in peticiones[0][0]
    if con_imagen:
        assert peticiones[1][0] == f"https://formsubmit.co/{CORREO_REPORTES}"
        assert b"captura.png" in peticiones[1][1]
    else:
        assert peticiones[1][0] == f"https://formsubmit.co/ajax/{CORREO_REPORTES}"


def test_reporte_error_rechaza_html_200_y_usa_respaldo():
    peticiones = []

    def fake_urlopen(req, timeout=0):
        peticiones.append(req.full_url)
        if "script.google.com" in req.full_url:
            return _RespFalsa(b"<!DOCTYPE html><html><body>Acceso denegado Drive</body></html>")
        return _RespFalsa(b'{"success": "true"}')

    ok = enviar_reporte_error(
        "Fallo en cálculo",
        url_webhook="https://script.google.com/macros/s/html200/exec",
        urlopen=fake_urlopen,
    )
    assert ok is True
    assert len(peticiones) == 2
    assert peticiones[1] == f"https://formsubmit.co/ajax/{CORREO_REPORTES}"


def test_reporte_error_detecta_activacion_formsubmit_y_ambos_fallos():
    def fake_necesita_activacion(req, timeout=0):
        if "script.google.com" in req.full_url:
            raise urllib.error.HTTPError(
                req.full_url, 403, "Forbidden", hdrs=None, fp=io.BytesIO(b"")
            )
        return _RespFalsa(
            json.dumps(
                {
                    "success": "false",
                    "message": "This form needs Activation. We've sent you an email.",
                }
            ).encode("utf-8")
        )

    with pytest.raises(RuntimeError) as exc_info:
        enviar_reporte_error(
            "Error de prueba",
            url_webhook="https://script.google.com/macros/s/roto/exec",
            urlopen=fake_necesita_activacion,
        )
    mensaje = str(exc_info.value)
    assert "403" in mensaje
    assert "activación" in mensaje.lower()
