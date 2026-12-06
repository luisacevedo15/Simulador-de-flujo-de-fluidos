"""Pruebas de cabecera sin duplicados, íconos multi-tamaño y auto-actualizador."""

import io
import json
import os
from pathlib import Path

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QDesktopServices, QIcon, QImage, QPixmap
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton

from ui.actualizador import (
    InfoActualizacion,
    TrabajadorAutoActualizacion,
    calcular_sha256_archivo,
    consultar_ultima_version,
    descargar_instalador,
    descargar_y_verificar_actualizacion,
    es_paquete_microsoft_store,
    es_version_mayor,
    extraer_hash_sha256,
    parsear_version,
    seleccionar_asset_instalador,
    seleccionar_asset_sha256,
    verificar_sha256_instalador,
)
from ui.constantes import (
    ARCHIVO_ICONO,
    ARCHIVO_ICONO_PROYECTO,
    CORREO_REPORTES,
    CORREO_SOPORTE,
    TEXTO_AUTOR,
    URL_REPOSITORIO_GITHUB,
    VERSION_APP,
)
from ui.recursos import ruta_recurso
from ui.reporte_errores import DialogoReportarError, enviar_reporte_error
from ui.ventana.principal import MainWindow


class _FakeResponse:
    def __init__(self, payload, headers=None):
        self._buf = io.BytesIO(payload)
        self.headers = headers or {}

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
    yield w
    try:
        w.canvas_view.scene().selectionChanged.disconnect()
    except Exception:
        pass
    w.close()
    w.deleteLater()
    app.processEvents()


def test_cabecera_sin_titulo_duplicado_y_con_version(ventana):
    w = ventana
    assert w.windowTitle() == "Simulador de Fluidos  /  Ingeniería Química CAD"

    etiquetas_header = [lbl.text() for lbl in w.header_bar.findChildren(QLabel)]
    assert not any("Simulador de Fluidos" in texto for texto in etiquetas_header)
    assert not any("Ingeniería Química CAD" in texto for texto in etiquetas_header)
    assert w.lbl_version.text() == f"Versión {VERSION_APP}"
    assert w.btn_buscar_actualizacion.text() == "Buscar actualizaciones"

    info = InfoActualizacion(
        version_remota="9.9.9",
        url_release="https://github.com/luisacevedo15/Simulador-de-flujo-de-fluidos/releases/tag/v9.9.9",
        notas="Mejoras de prueba",
        nombre_asset="Simulador_Flujo_de_Fluidos_Setup.exe",
        url_descarga="https://example.com/Setup.exe",
        tamano_bytes=1024,
    )
    w._verificacion_manual_act = False
    w._on_resultado_actualizacion(info, "")
    assert w.btn_buscar_actualizacion.text() == "Actualizando a v9.9.9…"
    assert w.btn_buscar_actualizacion.property("updateAvailable") == "true"


def test_iconos_contienen_multiples_resoluciones_windows(ventana):
    esperados = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}
    for archivo in (ARCHIVO_ICONO, ARCHIVO_ICONO_PROYECTO):
        icono = QIcon(ruta_recurso(archivo))
        assert not icono.isNull()
        tamanos = {(sz.width(), sz.height()) for sz in icono.availableSizes()}
        assert esperados.issubset(tamanos), f"{archivo} solo tiene {tamanos}"


def test_msix_carga_maxima_resolucion_ico_y_exporta_logo_300(ventana, tmp_path):
    from build_msix import _cargar_imagen_maxima_resolucion, _generar_png_centrado

    img_max = _cargar_imagen_maxima_resolucion(ruta_recurso(ARCHIVO_ICONO))
    assert img_max.width() == 256 and img_max.height() == 256

    destino = tmp_path / "logo_300.png"
    _generar_png_centrado(ruta_recurso(ARCHIVO_ICONO), str(destino), 300, 300, margen=0.06)
    salida = QImage(str(destino))
    assert not salida.isNull()
    assert salida.width() == 300 and salida.height() == 300


def test_comparacion_versiones_semver():
    assert parsear_version("v1.0.2") == (1, 0, 2)
    assert es_version_mayor("v1.0.2", "1.0.1") is True
    assert es_version_mayor("1.10.0", "1.2.0") is True
    assert es_version_mayor("v1.0.1", "1.0.1") is False
    assert es_version_mayor("v1.0.0", "1.0.1") is False


def test_seleccionar_asset_prefiere_setup():
    release = {
        "assets": [
            {"name": "Simulador.exe", "browser_download_url": "https://example.com/a.exe", "size": 10},
            {
                "name": "Simulador_Flujo_de_Fluidos_Setup.exe",
                "browser_download_url": "https://example.com/setup.exe",
                "size": 20,
            },
        ]
    }
    elegido = seleccionar_asset_instalador(release)
    assert elegido["name"] == "Simulador_Flujo_de_Fluidos_Setup.exe"
    assert seleccionar_asset_instalador({"assets": [{"name": "codigo.zip", "browser_download_url": "x"}]}) is None


def test_consultar_ultima_version_mock():
    payload = json.dumps(
        {
            "tag_name": "v2.0.0",
            "html_url": "https://github.com/luisacevedo15/Simulador-de-flujo-de-fluidos/releases/tag/v2.0.0",
            "body": "Notas de versión",
            "assets": [
                {
                    "name": "Simulador_Flujo_de_Fluidos_Setup.exe",
                    "browser_download_url": "https://example.com/setup.exe",
                    "size": 12345,
                }
            ],
        }
    ).encode("utf-8")

    info = consultar_ultima_version(
        version_actual="1.0.1",
        urlopen=lambda *_a, **_kw: _FakeResponse(payload),
    )
    assert info is not None
    assert info.version_remota == "2.0.0"
    assert info.nombre_asset == "Simulador_Flujo_de_Fluidos_Setup.exe"

    sin_cambio = consultar_ultima_version(
        version_actual="2.0.0",
        urlopen=lambda *_a, **_kw: _FakeResponse(payload),
    )
    assert sin_cambio is None


def test_descargar_instalador_valida_pe(tmp_path):
    destino = tmp_path / "Setup.exe"
    contenido = b"MZ" + b"\x00" * 1024
    progresos = []
    resultado = descargar_instalador(
        "https://example.com/Setup.exe",
        str(destino),
        progreso_cb=lambda rec, tot: progresos.append((rec, tot)),
        urlopen=lambda *_a, **_kw: _FakeResponse(contenido, {"Content-Length": str(len(contenido))}),
    )
    assert Path(resultado).read_bytes() == contenido
    assert progresos == [(len(contenido), len(contenido))]

    destino_bad = tmp_path / "Bad.exe"
    with pytest.raises(ValueError):
        descargar_instalador(
            "https://example.com/Bad.exe",
            str(destino_bad),
            urlopen=lambda *_a, **_kw: _FakeResponse(b"<html>not an exe</html>"),
        )
    assert not destino_bad.exists()
    assert not (tmp_path / "Bad.exe.part").exists()


def test_verificacion_sha256_y_aborto_si_falta_o_no_coincide(tmp_path):
    import hashlib

    contenido = b"MZ" + b"binario_instalador_v2" * 64
    hash_real = hashlib.sha256(contenido).hexdigest().lower()
    texto_sha = f"{hash_real}  Simulador_Flujo_de_Fluidos_Setup.exe\n"

    assert extraer_hash_sha256(texto_sha, "Simulador_Flujo_de_Fluidos_Setup.exe") == hash_real
    assert extraer_hash_sha256("no_es_un_hash") is None

    release = {
        "assets": [
            {
                "name": "Simulador_Flujo_de_Fluidos_Setup.exe",
                "browser_download_url": "https://example.com/Setup.exe",
                "size": len(contenido),
            },
            {
                "name": "Simulador_Flujo_de_Fluidos_Setup.exe.sha256",
                "browser_download_url": "https://example.com/Setup.exe.sha256",
                "size": len(texto_sha),
            },
        ]
    }
    asset_sha = seleccionar_asset_sha256(release, "Simulador_Flujo_de_Fluidos_Setup.exe")
    assert asset_sha is not None
    assert asset_sha["name"] == "Simulador_Flujo_de_Fluidos_Setup.exe.sha256"

    # 1. Caso exitoso: descarga .exe y verifica contra .sha256
    info_ok = InfoActualizacion(
        version_remota="2.0.0",
        url_release="https://example.com/release",
        notas="",
        nombre_asset="Simulador_Flujo_de_Fluidos_Setup.exe",
        url_descarga="https://example.com/Setup.exe",
        tamano_bytes=len(contenido),
        nombre_sha256="Simulador_Flujo_de_Fluidos_Setup.exe.sha256",
        url_sha256="https://example.com/Setup.exe.sha256",
    )

    def router_ok(req, timeout=0):
        if req.full_url.endswith(".sha256"):
            return _FakeResponse(texto_sha.encode("utf-8"))
        return _FakeResponse(contenido, {"Content-Length": str(len(contenido))})

    ruta_ok = descargar_y_verificar_actualizacion(info_ok, str(tmp_path), urlopen=router_ok)
    assert Path(ruta_ok).exists()
    assert calcular_sha256_archivo(ruta_ok) == hash_real

    # 2. Caso hash corrupto: debe borrar el .exe y abortar
    def router_bad_hash(req, timeout=0):
        if req.full_url.endswith(".sha256"):
            return _FakeResponse(("0" * 64 + "  Simulador_Flujo_de_Fluidos_Setup.exe").encode("utf-8"))
        return _FakeResponse(contenido, {"Content-Length": str(len(contenido))})

    carpeta_bad = tmp_path / "bad_hash"
    with pytest.raises(ValueError, match="SHA256"):
        descargar_y_verificar_actualizacion(info_ok, str(carpeta_bad), urlopen=router_bad_hash)
    assert not (carpeta_bad / "Simulador_Flujo_de_Fluidos_Setup.exe").exists()
    assert not (carpeta_bad / "Simulador_Flujo_de_Fluidos_Setup.exe.part").exists()

    # 3. Caso sin archivo .sha256 en el release: aborta sin descargar
    info_sin_sha = InfoActualizacion(
        version_remota="2.0.0",
        url_release="https://example.com/release",
        notas="",
        nombre_asset="Simulador_Flujo_de_Fluidos_Setup.exe",
        url_descarga="https://example.com/Setup.exe",
        tamano_bytes=len(contenido),
        nombre_sha256="",
        url_sha256="",
    )
    carpeta_sin_sha = tmp_path / "sin_sha"
    with pytest.raises(ValueError, match=".sha256"):
        descargar_y_verificar_actualizacion(info_sin_sha, str(carpeta_sin_sha), urlopen=router_ok)
    assert not carpeta_sin_sha.exists()

    # 4. TrabajadorAutoActualizacion captura fallos silenciosamente
    fallos = []
    trabajador = TrabajadorAutoActualizacion(
        version_actual="1.0.0",
        directorio_destino=str(tmp_path / "worker_fail"),
        urlopen=lambda *_a, **_kw: (_ for _ in ()).throw(OSError("Sin internet")),
    )
    trabajador.fallo_silencioso.connect(fallos.append)
    trabajador.ejecutar()
    assert len(fallos) == 1


def test_deteccion_microsoft_store_oculta_boton_actualizaciones(ventana, monkeypatch):
    assert es_paquete_microsoft_store(
        r"C:\Program Files\WindowsApps\Acev.SimuladordeFlujodeFluidos_1.0.1.0_x64__abc\app\Simulador.exe"
    )
    assert not es_paquete_microsoft_store(
        r"C:\Users\USER\AppData\Local\Programs\Simulador de Flujo de Fluidos\Simulador.exe"
    )

    monkeypatch.setenv("SIMULADOR_MODO_STORE", "1")
    assert es_paquete_microsoft_store() is True
    hdr_store = ventana._build_header()
    try:
        assert ventana.btn_buscar_actualizacion.isHidden() is True
    finally:
        hdr_store.deleteLater()

    monkeypatch.setenv("SIMULADOR_MODO_STORE", "0")
    assert es_paquete_microsoft_store() is False
    hdr_gh = ventana._build_header()
    try:
        assert ventana.btn_buscar_actualizacion.isHidden() is False
    finally:
        hdr_gh.deleteLater()


def test_botones_barra_son_qpushbutton_y_sincronizan_conectar(ventana):
    w = ventana
    w.show()
    QApplication.instance().processEvents()
    for idx, attr in enumerate(("btn_tanque", "btn_union", "btn_conectar", "btn_accesorio", "btn_bomba")):
        btn = getattr(w, attr)
        assert isinstance(btn, QPushButton)
        assert w.main_toolbar.widgetForAction(w.main_toolbar.actions()[idx]) is btn
        assert not btn.isHidden()

    w.conectar_action.setChecked(True)
    assert w.btn_conectar.isChecked() is True
    assert w.canvas_view.scene().modo_conexion is True

    w.btn_conectar.setChecked(False)
    assert w.conectar_action.isChecked() is False
    assert w.canvas_view.scene().modo_conexion is False


def test_correo_autor_y_botones_inferiores_izquierda(ventana, monkeypatch):
    w = ventana
    assert CORREO_SOPORTE == "luis.acevedos@unmsm.edu.pe"
    assert CORREO_REPORTES == "luizzz.a.c@gmail.com"
    assert "luis.acevedos@unmsm.edu.pe" in TEXTO_AUTOR
    assert "Ninguna" in w.canvas_view.lbl_hud_seleccion.text()

    assert hasattr(w, "btn_reportar_error")
    assert hasattr(w, "btn_github")
    assert not w.btn_reportar_error.icon().isNull()
    assert not w.btn_github.icon().isNull()

    urls_abiertas = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda qurl: urls_abiertas.append(qurl.toString()) or True)
    w.btn_github.click()
    assert urls_abiertas == [URL_REPOSITORIO_GITHUB]


def test_envio_reporte_error_webhook_y_dialogo(ventana, tmp_path):
    w = ventana
    dlg = DialogoReportarError(w)
    try:
        assert CORREO_REPORTES not in dlg.lbl_subtitulo.text()
        assert "automáticamente" in dlg.lbl_subtitulo.text()
        pm = QPixmap(120, 80)
        pm.fill(Qt.white)
        assert dlg.bandeja_foto.establecer_pixmap(pm, "evidencia.png") is True
        assert dlg.bandeja_foto.tiene_imagen() is True
        assert dlg.bandeja_foto.nombre_imagen == "evidencia.png"

        peticiones = []

        def fake_urlopen(req, timeout=0):
            peticiones.append((req.full_url, req.data, dict(req.header_items())))
            return _FakeResponse(b'{"ok": true}')

        ok = enviar_reporte_error(
            "Los botones desaparecían al pasar el mouse",
            bytes_imagen=dlg.bandeja_foto.bytes_imagen,
            nombre_imagen=dlg.bandeja_foto.nombre_imagen,
            contacto="usuario@unmsm.edu.pe",
            url_webhook="https://script.google.com/macros/s/test/exec",
            urlopen=fake_urlopen,
        )
        assert ok is True
        assert len(peticiones) == 1
        url, raw_body, _hdrs = peticiones[0]
        assert url == "https://script.google.com/macros/s/test/exec"
        body_json = json.loads(raw_body.decode("utf-8"))
        assert body_json["destinatario"] == "luizzz.a.c@gmail.com"
        assert "desaparecían" in body_json["descripcion"]
        assert body_json["nombre_imagen"] == "evidencia.png"
        assert len(body_json["imagen_base64"]) > 20

        # También prueba el canal automático sin webhook externo configurado
        peticiones.clear()
        ok_directo = enviar_reporte_error(
            "Prueba con adjunto multipart",
            bytes_imagen=dlg.bandeja_foto.bytes_imagen,
            nombre_imagen="foto.png",
            url_webhook="",
            urlopen=fake_urlopen,
        )
        assert ok_directo is True
        assert peticiones[0][0] == f"https://formsubmit.co/{CORREO_REPORTES}"
        assert b"foto.png" in peticiones[0][1]
    finally:
        dlg.close()
        dlg.deleteLater()
