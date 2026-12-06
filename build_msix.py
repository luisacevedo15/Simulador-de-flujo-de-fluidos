"""Empaqueta la compilación --onedir de PyInstaller en un archivo .msix para Microsoft Store."""

import glob
import os
import shutil
import subprocess
import sys

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon, QImage, QPainter

from ui.constantes import ARCHIVO_ICONO, ARCHIVO_ICONO_PROYECTO, VERSION_APP


STORE_IDENTITY_NAME = "Acev.SimuladordeFlujodeFluidos"
STORE_PUBLISHER = "CN=E49B1B25-A598-4EE0-B664-8724308773D3"
STORE_PUBLISHER_DISPLAY = "Acev"
STORE_DISPLAY_NAME = "Simulador de Flujo de Fluidos"


def _normalizar_version_msix(version_app):
    """Convierte '1.0.1' en formato de 4 partes '1.0.1.0' exigido por MSIX."""
    partes = [p for p in str(version_app).strip().lstrip("vV").split(".") if p.isdigit()]
    while len(partes) < 3:
        partes.append("0")
    return f"{partes[0]}.{partes[1]}.{partes[2]}.0"


def _cargar_imagen_maxima_resolucion(ruta_origen):
    """Carga un archivo de imagen o .ico usando la mayor resolución disponible (p. ej. 256×256)."""
    if not os.path.isfile(ruta_origen):
        raise FileNotFoundError(f"No se pudo encontrar el ícono: {ruta_origen}")

    if ruta_origen.lower().endswith(".ico"):
        from PyQt5.QtWidgets import QApplication

        _app = QApplication.instance() or QApplication([])
        icono = QIcon(ruta_origen)
        tamanos = icono.availableSizes()
        if tamanos:
            tam_max = max(tamanos, key=lambda sz: sz.width() * sz.height())
            imagen = icono.pixmap(tam_max).toImage()
            if not imagen.isNull():
                return imagen

    imagen = QImage(ruta_origen)
    if imagen.isNull():
        raise FileNotFoundError(f"No se pudo cargar el ícono: {ruta_origen}")
    return imagen


def _generar_png_centrado(ruta_origen, ruta_destino, ancho, alto, margen=0.1):
    """Renderiza un ícono centrado en un lienzo transparente con tamaño exacto."""
    origen = _cargar_imagen_maxima_resolucion(ruta_origen)

    lienzo = QImage(ancho, alto, QImage.Format_ARGB32)
    lienzo.fill(Qt.transparent)

    lado_max = int(min(ancho, alto) * (1.0 - 2 * margen))
    escalado = origen.scaled(lado_max, lado_max, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    x = (ancho - escalado.width()) // 2
    y = (alto - escalado.height()) // 2

    pintor = QPainter(lienzo)
    pintor.setRenderHint(QPainter.Antialiasing)
    pintor.setRenderHint(QPainter.SmoothPixmapTransform)
    pintor.drawImage(x, y, escalado)
    pintor.end()
    os.makedirs(os.path.dirname(os.path.abspath(ruta_destino)), exist_ok=True)
    if not lienzo.save(ruta_destino, "PNG"):
        raise OSError(f"No se pudo guardar {ruta_destino}")
    return ruta_destino


def exportar_logo_store_300(ruta_destino=None, ruta_origen=ARCHIVO_ICONO):
    """Genera un PNG nítido de 300×300 para subir en Partner Center / Microsoft Store."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    destino = ruta_destino or os.path.join(base_dir, "presentacion", "logo_store_300x300.png")
    origen = ruta_origen if os.path.isabs(ruta_origen) else os.path.join(base_dir, ruta_origen)
    return _generar_png_centrado(origen, destino, 300, 300, margen=0.06)


def _buscar_herramienta_sdk(nombre_exe, obligatorio=True):
    """Encuentra una herramienta del Windows 10/11 SDK (makeappx.exe, makepri.exe)."""
    en_path = shutil.which(nombre_exe)
    if en_path:
        return en_path

    patron = os.path.join(
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        "Windows Kits",
        "10",
        "bin",
        "*",
        "x64",
        nombre_exe,
    )
    candidatos = sorted(glob.glob(patron), reverse=True)
    if candidatos:
        return candidatos[0]
    if obligatorio:
        raise FileNotFoundError(
            f"No se encontró {nombre_exe}. Instala Windows 10/11 SDK para empaquetar MSIX."
        )
    return None


def _buscar_makeappx():
    """Encuentra makeappx.exe del Windows 10/11 SDK."""
    return _buscar_herramienta_sdk("makeappx.exe", obligatorio=True)


def _buscar_makepri():
    """Encuentra makepri.exe del Windows 10/11 SDK si está disponible."""
    return _buscar_herramienta_sdk("makepri.exe", obligatorio=False)


def construir_manifest(version_msix):
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Package
  xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap rescap">

  <Identity
    Name="{STORE_IDENTITY_NAME}"
    Publisher="{STORE_PUBLISHER}"
    Version="{version_msix}"
    ProcessorArchitecture="x64" />

  <Properties>
    <DisplayName>{STORE_DISPLAY_NAME}</DisplayName>
    <PublisherDisplayName>{STORE_PUBLISHER_DISPLAY}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>

  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0" />
  </Dependencies>

  <Resources>
    <Resource Language="es" />
  </Resources>

  <Applications>
    <Application
      Id="App"
      Executable="app\\Simulador_Flujo_de_Fluidos.exe"
      EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements
        DisplayName="{STORE_DISPLAY_NAME}"
        Description="Simulador hidráulico CAD para diseño de redes de tuberías y sistemas de bombeo."
        BackgroundColor="transparent"
        Square150x150Logo="Assets\\Square150x150Logo.png"
        Square44x44Logo="Assets\\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="Assets\\Wide310x150Logo.png" />
      </uap:VisualElements>
      <Extensions>
        <uap:Extension Category="windows.fileTypeAssociation">
          <uap:FileTypeAssociation Name="simuladorflujofluidos_sff">
            <uap:DisplayName>Proyecto de Simulador de Flujo de Fluidos</uap:DisplayName>
            <uap:Logo>Assets\\GotaLogo.png</uap:Logo>
            <uap:SupportedFileTypes>
              <uap:FileType ContentType="application/json">.sff</uap:FileType>
            </uap:SupportedFileTypes>
          </uap:FileTypeAssociation>
        </uap:Extension>
      </Extensions>
    </Application>
  </Applications>

  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
</Package>
"""


def empaquetar_msix(version_app=VERSION_APP):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(base_dir)

    origen_onedir = os.path.join(base_dir, "dist", "Simulador_Flujo_de_Fluidos")
    exe_origen = os.path.join(origen_onedir, "Simulador_Flujo_de_Fluidos.exe")
    if not os.path.isfile(exe_origen):
        raise FileNotFoundError(
            "No existe dist/Simulador_Flujo_de_Fluidos. Ejecuta primero `python build_exe.py`."
        )

    version_msix = _normalizar_version_msix(version_app)
    staging_dir = os.path.join(base_dir, "build", "msix")
    if os.path.exists(staging_dir):
        shutil.rmtree(staging_dir)

    assets_dir = os.path.join(staging_dir, "Assets")
    app_dir = os.path.join(staging_dir, "app")
    os.makedirs(assets_dir, exist_ok=True)
    shutil.copytree(origen_onedir, app_dir)

    from PyQt5.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    makepri = _buscar_makepri()
    if makepri:
        especs_assets = [
            (ARCHIVO_ICONO, "StoreLogo.scale-100.png", 50, 50, 0.06),
            (ARCHIVO_ICONO, "StoreLogo.scale-200.png", 100, 100, 0.06),
            (ARCHIVO_ICONO, "StoreLogo.scale-400.png", 200, 200, 0.06),
            (ARCHIVO_ICONO, "Square44x44Logo.scale-100.png", 44, 44, 0.06),
            (ARCHIVO_ICONO, "Square44x44Logo.scale-200.png", 88, 88, 0.06),
            (ARCHIVO_ICONO, "Square44x44Logo.targetsize-256.png", 256, 256, 0.04),
            (ARCHIVO_ICONO, "Square44x44Logo.altform-unplated_targetsize-256.png", 256, 256, 0.04),
            (ARCHIVO_ICONO, "Square150x150Logo.scale-100.png", 150, 150, 0.08),
            (ARCHIVO_ICONO, "Square150x150Logo.scale-200.png", 300, 300, 0.08),
            (ARCHIVO_ICONO, "Wide310x150Logo.scale-100.png", 310, 150, 0.10),
            (ARCHIVO_ICONO, "Wide310x150Logo.scale-200.png", 620, 300, 0.10),
            (ARCHIVO_ICONO_PROYECTO, "GotaLogo.scale-100.png", 44, 44, 0.06),
            (ARCHIVO_ICONO_PROYECTO, "GotaLogo.scale-200.png", 88, 88, 0.06),
            (ARCHIVO_ICONO_PROYECTO, "GotaLogo.targetsize-256.png", 256, 256, 0.04),
        ]
    else:
        especs_assets = [
            (ARCHIVO_ICONO, "StoreLogo.png", 50, 50, 0.06),
            (ARCHIVO_ICONO, "Square44x44Logo.png", 44, 44, 0.06),
            (ARCHIVO_ICONO, "Square150x150Logo.png", 150, 150, 0.08),
            (ARCHIVO_ICONO, "Wide310x150Logo.png", 310, 150, 0.10),
            (ARCHIVO_ICONO_PROYECTO, "GotaLogo.png", 44, 44, 0.06),
        ]

    for origen_ico, nombre_png, ancho, alto, margen in especs_assets:
        _generar_png_centrado(
            origen_ico, os.path.join(assets_dir, nombre_png), ancho, alto, margen=margen
        )

    manifest_path = os.path.join(staging_dir, "AppxManifest.xml")
    with open(manifest_path, "w", encoding="utf-8") as f:
        f.write(construir_manifest(version_msix))

    salida_dir = os.path.join(base_dir, "dist", "store")
    os.makedirs(salida_dir, exist_ok=True)
    exportar_logo_store_300(os.path.join(base_dir, "presentacion", "logo_store_300x300.png"))
    exportar_logo_store_300(os.path.join(salida_dir, "logo_store_300x300.png"))

    if makepri:
        priconfig_path = os.path.join(base_dir, "build", "priconfig.xml")
        pri_path = os.path.join(staging_dir, "resources.pri")
        priconfig_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<resources targetOsVersion="10.0.0" majorVersion="1">
  <index root="\\" startIndexAt="Assets">
    <default>
      <qualifier name="Language" value="es"/>
      <qualifier name="Contrast" value="standard"/>
      <qualifier name="Scale" value="100"/>
      <qualifier name="HomeRegion" value="001"/>
      <qualifier name="TargetSize" value="256"/>
      <qualifier name="LayoutDirection" value="LTR"/>
      <qualifier name="Theme" value="dark"/>
      <qualifier name="AlternateForm" value=""/>
      <qualifier name="DXFeatureLevel" value="DX9"/>
      <qualifier name="Configuration" value=""/>
      <qualifier name="DeviceFamily" value="Universal"/>
      <qualifier name="Custom" value=""/>
    </default>
    <indexer-config type="folder" foldernameAsQualifier="true" filenameAsQualifier="true" qualifierDelimiter="."/>
    <indexer-config type="resw" convertDotsToSlashes="true" initialPath=""/>
    <indexer-config type="resjson" initialPath=""/>
    <indexer-config type="PRI"/>
  </index>
</resources>
"""
        with open(priconfig_path, "w", encoding="utf-8") as f:
            f.write(priconfig_xml)
        subprocess.run(
            [
                makepri,
                "new",
                "/pr",
                staging_dir,
                "/cf",
                priconfig_path,
                "/mn",
                manifest_path,
                "/of",
                pri_path,
                "/o",
            ],
            check=True,
        )

    salida_msix = os.path.join(salida_dir, f"Simulador_Flujo_de_Fluidos_{version_msix}_x64.msix")

    makeappx = _buscar_makeappx()
    print(f"Empaquetando MSIX con {makeappx}...")
    subprocess.run(
        [makeappx, "pack", "/o", "/d", staging_dir, "/p", salida_msix],
        check=True,
    )
    size_mb = os.path.getsize(salida_msix) / (1024 * 1024)
    print(f"Paquete MSIX generado: {salida_msix} ({size_mb:.2f} MB)")
    return salida_msix


if __name__ == "__main__":
    ver = sys.argv[1] if len(sys.argv) > 1 else VERSION_APP
    empaquetar_msix(ver)
