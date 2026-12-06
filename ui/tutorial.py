"""Reproductor del video tutorial de presentación del proyecto con audio sincronizado."""

import os

from PyQt5.QtCore import QElapsedTimer, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QColor, QDesktopServices, QImage, QPainter
from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ui.constantes import RUTA_VIDEO_TUTORIAL, URL_VIDEO_TUTORIAL
from ui.iconos import crear_icono_herramienta
from ui.recursos import ruta_recurso


def _resolver_ruta_tutorial():
    """Devuelve la ruta local normalizada del video de presentación."""
    partes = RUTA_VIDEO_TUTORIAL.split("/")
    return ruta_recurso(os.path.join(*partes))


def _extraer_pcm_estereo_s16(frame, remuestreador):
    """Convierte un frame de audio PyAV a bytes PCM estéreo s16 sin relleno de alineación."""
    salida = bytearray()
    for rf in remuestreador.resample(frame):
        salida.extend(rf.to_ndarray().tobytes())
    return bytes(salida)


class ReproductorVideoAudio(QWidget):
    """Widget reproductor MP4 (H.264 + AAC) basado en PyAV y QtMultimedia."""

    progreso = pyqtSignal(int, int)
    reproduciendo = pyqtSignal(bool)
    fallo = pyqtSignal(str)

    def __init__(self, parent=None, habilitar_audio=True):
        super().__init__(parent)
        self.setMinimumSize(420, 236)
        self.setCursor(Qt.PointingHandCursor)
        self._habilitar_audio = habilitar_audio
        self.imagen = QImage()
        self.contenedor = None
        self._stream_video = None
        self._frames_video = None
        self._frame_pendiente = None

        self._contenedor_audio = None
        self._stream_audio = None
        self._frames_audio = None
        self._remuestreador = None
        self._salida_audio = None
        self._dispositivo_audio = None
        self._buffer_pcm = bytearray()
        self._bytes_por_seg = 48000 * 2 * 2
        self._base_audio_ms = 0
        self._bytes_enviados_audio = 0

        self.duracion = 0
        self.posicion = 0
        self.bucle = False
        self.ultimo_error = ""
        self._volumen = 0.85
        self._silenciado = False
        self._fps = 24.0
        self._intervalo_ms = 42

        self._reloj = QElapsedTimer()
        self._base_reloj_ms = 0

        self.temporizador = QTimer(self)
        self.temporizador.setTimerType(Qt.PreciseTimer)
        self.temporizador.setInterval(20)
        self.temporizador.timeout.connect(self.avanzar)

    def sizeHint(self):
        return QSize(820, 498)

    def _debe_usar_audio(self):
        if not self._habilitar_audio:
            return False
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return False
        return self._stream_audio is not None

    def _inicializar_audio(self, archivo):
        self._cerrar_audio()
        if not self._habilitar_audio:
            return
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        try:
            import av
            from PyQt5.QtMultimedia import QAudio, QAudioDeviceInfo, QAudioFormat, QAudioOutput

            dispositivo = QAudioDeviceInfo.defaultOutputDevice()
            if dispositivo.isNull():
                return

            cont_audio = av.open(archivo)
            if not cont_audio.streams.audio:
                cont_audio.close()
                return

            stream_audio = cont_audio.streams.audio[0]
            formato = QAudioFormat()
            formato.setSampleRate(48000)
            formato.setChannelCount(2)
            formato.setSampleSize(16)
            formato.setCodec("audio/pcm")
            formato.setByteOrder(QAudioFormat.LittleEndian)
            formato.setSampleType(QAudioFormat.SignedInt)

            if not dispositivo.isFormatSupported(formato):
                cont_audio.close()
                return

            salida = QAudioOutput(dispositivo, formato, self)
            salida.setBufferSize(48000 * 2 * 2 // 2)
            salida.setVolume(0.0 if self._silenciado else self._volumen)
            io_dev = salida.start()
            if salida.error() != QAudio.NoError or io_dev is None:
                salida.stop()
                salida.deleteLater()
                cont_audio.close()
                return
            salida.suspend()

            self._contenedor_audio = cont_audio
            self._stream_audio = stream_audio
            self._frames_audio = iter(cont_audio.decode(stream_audio))
            self._remuestreador = av.AudioResampler(format="s16", layout="stereo", rate=48000)
            self._salida_audio = salida
            self._dispositivo_audio = io_dev
            self._buffer_pcm.clear()
            self._base_audio_ms = 0
            self._bytes_enviados_audio = 0
        except Exception:
            self._cerrar_audio()

    def _cerrar_audio(self):
        if self._salida_audio is not None:
            try:
                self._salida_audio.stop()
                self._salida_audio.deleteLater()
            except Exception:
                pass
        self._salida_audio = None
        self._dispositivo_audio = None
        self._remuestreador = None
        self._frames_audio = None
        self._stream_audio = None
        self._buffer_pcm.clear()
        self._bytes_enviados_audio = 0
        if self._contenedor_audio is not None:
            try:
                self._contenedor_audio.close()
            except Exception:
                pass
        self._contenedor_audio = None

    def cargar(self, archivo):
        self.cerrar()
        self.imagen = QImage()
        self.ultimo_error = ""
        try:
            import av

            self.contenedor = av.open(archivo)
            self._stream_video = self.contenedor.streams.video[0]
            if self._stream_video.duration and self._stream_video.time_base:
                self.duracion = int(float(self._stream_video.duration * self._stream_video.time_base) * 1000)
            elif self.contenedor.duration:
                self.duracion = int(self.contenedor.duration / 1000)
            else:
                self.duracion = 0

            rate = float(self._stream_video.average_rate or 24)
            self._fps = max(1.0, rate)
            self._intervalo_ms = max(16, round(1000.0 / self._fps))
            self.temporizador.setInterval(min(20, max(10, self._intervalo_ms // 2)))

            self._frames_video = iter(self.contenedor.decode(self._stream_video))
            self._frame_pendiente = None
            self.posicion = 0
            self._base_reloj_ms = 0

            self._inicializar_audio(archivo)

            primer_frame = next(self._frames_video, None)
            if primer_frame is not None:
                self._mostrar_frame(primer_frame)
            self.reproducir()
        except Exception as error:
            self._error(error)

    def _mostrar_frame(self, frame):
        rgb = frame.to_ndarray(format="rgb24")
        alto, ancho = rgb.shape[:2]
        datos = rgb.tobytes()
        self.imagen = QImage(
            datos, ancho, alto, ancho * 3, QImage.Format_RGB888
        ).copy()
        self.posicion = round(float(frame.time or 0) * 1000)
        self.progreso.emit(self.posicion, self.duracion)
        self.update()

    def _alimentar_audio(self):
        if self._salida_audio is None or self._dispositivo_audio is None or self._frames_audio is None:
            return
        try:
            libre = self._salida_audio.bytesFree()
            while len(self._buffer_pcm) < max(libre, 8192):
                frame = next(self._frames_audio, None)
                if frame is None:
                    break
                self._buffer_pcm.extend(_extraer_pcm_estereo_s16(frame, self._remuestreador))

            n = (min(libre, len(self._buffer_pcm)) // 4) * 4
            if n > 0:
                escrito = self._dispositivo_audio.write(bytes(self._buffer_pcm[:n]))
                if escrito and escrito > 0:
                    del self._buffer_pcm[:escrito]
                    self._bytes_enviados_audio += escrito
        except Exception:
            pass

    def _reloj_actual_ms(self):
        if self._salida_audio is not None:
            try:
                from PyQt5.QtMultimedia import QAudio

                if self._salida_audio.state() in (QAudio.ActiveState, QAudio.IdleState):
                    ms_procesados = self._salida_audio.processedUSecs() / 1000.0
                    return max(0.0, self._base_audio_ms + ms_procesados)
            except Exception:
                pass
        if self._reloj.isValid():
            return float(self._base_reloj_ms + self._reloj.elapsed())
        return float(self.posicion)

    def avanzar(self):
        if self.contenedor is None or self._frames_video is None:
            return
        try:
            self._alimentar_audio()
            objetivo_ms = self._reloj_actual_ms()

            if self._frame_pendiente is None:
                self._frame_pendiente = next(self._frames_video, None)
                if self._frame_pendiente is None:
                    self._manejar_fin_video()
                    return

            frame_a_mostrar = None
            while self._frame_pendiente is not None:
                t_ms = float(self._frame_pendiente.time or 0) * 1000.0
                if t_ms <= objetivo_ms + 8.0 or self._salida_audio is None and not self._reloj.isValid():
                    frame_a_mostrar = self._frame_pendiente
                    self._frame_pendiente = next(self._frames_video, None)
                    if not self._reloj.isValid() and self._salida_audio is None:
                        break
                else:
                    break

            if frame_a_mostrar is not None:
                self._mostrar_frame(frame_a_mostrar)

            if self._frame_pendiente is None and frame_a_mostrar is None:
                self._manejar_fin_video()
        except StopIteration:
            self._manejar_fin_video()
        except Exception as error:
            self._error(error)

    def _manejar_fin_video(self):
        if self.bucle:
            self.buscar(0)
        else:
            self.pausar()
            if self.duracion > 0:
                self.posicion = self.duracion
                self.progreso.emit(self.duracion, self.duracion)

    def buscar(self, milisegundos):
        if self.contenedor is None or self._stream_video is None:
            return
        import av

        max_dest = max(0, self.duracion - self._intervalo_ms) if self.duracion > 0 else max(0, milisegundos)
        destino = max(0, min(int(milisegundos), max_dest))
        estaba_activo = self.temporizador.isActive()
        try:
            self.contenedor.seek(int(destino * av.time_base / 1000), backward=True)
            self._frames_video = iter(self.contenedor.decode(self._stream_video))
            self._frame_pendiente = None
            ultimo = None
            for frame in self._frames_video:
                ultimo = frame
                if float(frame.time or 0) * 1000.0 >= destino:
                    self._mostrar_frame(frame)
                    break
            else:
                if ultimo is not None:
                    self._mostrar_frame(ultimo)

            self._base_reloj_ms = self.posicion
            self._reloj.restart()

            if self._contenedor_audio is not None and self._stream_audio is not None and self._salida_audio is not None:
                import av as _av

                self._salida_audio.reset()
                self._dispositivo_audio = self._salida_audio.start()
                if not estaba_activo:
                    self._salida_audio.suspend()
                self._buffer_pcm.clear()
                self._bytes_enviados_audio = 0
                self._base_audio_ms = self.posicion
                self._remuestreador = _av.AudioResampler(format="s16", layout="stereo", rate=48000)
                self._contenedor_audio.seek(int(self.posicion * av.time_base / 1000), backward=True)
                self._frames_audio = iter(self._contenedor_audio.decode(self._stream_audio))
                for af in self._frames_audio:
                    if float(af.time or 0) * 1000.0 >= self.posicion - 30.0:
                        self._buffer_pcm.extend(_extraer_pcm_estereo_s16(af, self._remuestreador))
                        break
                if estaba_activo:
                    self._alimentar_audio()
        except Exception as error:
            self._error(error)

    def reproducir(self):
        if self.contenedor is None:
            return
        if self.duracion > 0 and self.posicion >= self.duracion - self._intervalo_ms:
            self.buscar(0)
        self._base_reloj_ms = self.posicion
        self._reloj.restart()
        if self._salida_audio is not None:
            try:
                self._salida_audio.resume()
                self._alimentar_audio()
            except Exception:
                pass
        self.temporizador.start()
        self.reproduciendo.emit(True)

    def pausar(self):
        if self._reloj.isValid():
            self._base_reloj_ms = self.posicion
        self.temporizador.stop()
        if self._salida_audio is not None:
            try:
                self._salida_audio.suspend()
            except Exception:
                pass
        self.reproduciendo.emit(False)

    def establecer_volumen(self, valor):
        self._volumen = max(0.0, min(1.0, float(valor)))
        if self._salida_audio is not None:
            try:
                self._salida_audio.setVolume(0.0 if self._silenciado else self._volumen)
            except Exception:
                pass

    def establecer_silencio(self, silenciado):
        self._silenciado = bool(silenciado)
        if self._salida_audio is not None:
            try:
                self._salida_audio.setVolume(0.0 if self._silenciado else self._volumen)
            except Exception:
                pass

    def cerrar(self):
        self.temporizador.stop()
        self.reproduciendo.emit(False)
        self._cerrar_audio()
        self._frame_pendiente = None
        self._frames_video = None
        self._stream_video = None
        if self.contenedor is not None:
            try:
                self.contenedor.close()
            except Exception:
                pass
            self.contenedor = None

    def _error(self, error):
        self.cerrar()
        self.ultimo_error = str(error)
        self.fallo.emit(
            "No se pudo reproducir el video tutorial. Puedes abrirlo directamente en tu navegador o reproductor."
        )
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.contenedor is not None:
            if self.temporizador.isActive():
                self.pausar()
            else:
                self.reproducir()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0f2537"))
        if not self.imagen.isNull():
            tamano = self.imagen.size().scaled(self.size(), Qt.KeepAspectRatio)
            destino = QRectF(
                (self.width() - tamano.width()) / 2.0,
                (self.height() - tamano.height()) / 2.0,
                tamano.width(),
                tamano.height(),
            )
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(destino, self.imagen)


class DialogoTutorialVideo(QDialog):
    """Ventana modal/no-modal con el video de presentación del proyecto y controles completos."""

    def __init__(self, parent=None, ruta_video=None):
        super().__init__(parent)
        self.setWindowTitle("Tutorial — Presentación del proyecto")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setMinimumSize(680, 450)
        disponible = self.screen().availableGeometry()
        self.resize(min(960, int(disponible.width() * 0.9)), min(660, int(disponible.height() * 0.9)))
        self.setObjectName("dialogoTutorialVideo")
        self._ruta_video = ruta_video or _resolver_ruta_tutorial()
        self._reanudar = False

        self.setStyleSheet(
            """
            QDialog#dialogoTutorialVideo {
                background-color: #f4f9fc;
            }
            QLabel#tutorialTitulo {
                font-family: "Inter", "Segoe UI", sans-serif;
                font-size: 18px;
                font-weight: 700;
                color: #0c4e77;
                background: transparent;
            }
            QLabel#tutorialSubtitulo {
                font-family: "Inter", "Segoe UI", sans-serif;
                font-size: 12px;
                color: #52677a;
                background: transparent;
            }
            QLabel#tutorialTiempo {
                font-family: "JetBrains Mono", "Consolas", monospace;
                font-size: 11.5px;
                font-weight: 600;
                color: #334155;
                background: transparent;
                min-width: 84px;
            }
            QPushButton#tutorialControlBtn,
            QPushButton#tutorialExternoBtn {
                font-family: "Inter", "Segoe UI", sans-serif;
                font-size: 12px;
                font-weight: 600;
                color: #0c4e77;
                background-color: #ffffff;
                border: 1px solid #cde2ec;
                border-radius: 9px;
                padding: 6px 12px;
            }
            QPushButton#tutorialControlBtn {
                padding: 0px;
            }
            QPushButton#tutorialControlBtn:hover,
            QPushButton#tutorialExternoBtn:hover {
                background-color: #e0f2fe;
                border-color: #7dd3fc;
            }
            QSlider::groove:horizontal {
                height: 5px;
                background: #d6e6ef;
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #0284c7;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #0c4e77;
                width: 13px;
                margin: -4px 0;
                border-radius: 6px;
            }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        cabecera = QHBoxLayout()
        cabecera.setSpacing(10)

        lbl_ico = QLabel()
        lbl_ico.setFixedSize(36, 36)
        lbl_ico.setAlignment(Qt.AlignCenter)
        lbl_ico.setStyleSheet("background-color: #e0f2fe; border-radius: 9px;")
        lbl_ico.setPixmap(crear_icono_herramienta("tutorial", "#0369a1").pixmap(22, 22))
        cabecera.addWidget(lbl_ico)

        col_tit = QVBoxLayout()
        col_tit.setSpacing(1)
        lbl_titulo = QLabel("Presentación del proyecto")
        lbl_titulo.setObjectName("tutorialTitulo")
        col_tit.addWidget(lbl_titulo)

        lbl_sub = QLabel("Video tutorial del Simulador de Flujo de Fluidos")
        lbl_sub.setObjectName("tutorialSubtitulo")
        col_tit.addWidget(lbl_sub)
        cabecera.addLayout(col_tit, 1)

        self.btn_abrir_externo = QPushButton(
            crear_icono_herramienta("abrir_externo", "#0c4e77"), " Abrir externo"
        )
        self.btn_abrir_externo.setObjectName("tutorialExternoBtn")
        self.btn_abrir_externo.setIconSize(QSize(15, 15))
        self.btn_abrir_externo.setFixedHeight(34)
        self.btn_abrir_externo.setCursor(Qt.PointingHandCursor)
        self.btn_abrir_externo.setToolTip("Abrir el video con tu reproductor del sistema o en línea")
        self.btn_abrir_externo.clicked.connect(self._abrir_video_externo)
        cabecera.addWidget(self.btn_abrir_externo)
        layout.addLayout(cabecera)

        self.video = ReproductorVideoAudio(self)
        layout.addWidget(self.video, 1)

        controles = QHBoxLayout()
        controles.setSpacing(8)

        self.play = QPushButton()
        self.play.setObjectName("tutorialControlBtn")
        self.play.setFixedSize(36, 36)
        self.play.setIconSize(QSize(18, 18))
        self.play.setCursor(Qt.PointingHandCursor)
        self.play.clicked.connect(
            lambda: self.video.pausar() if self.video.temporizador.isActive() else self.video.reproducir()
        )
        controles.addWidget(self.play)

        self.btn_reiniciar = QPushButton(crear_icono_herramienta("reiniciar", "#0c4e77"), "")
        self.btn_reiniciar.setObjectName("tutorialControlBtn")
        self.btn_reiniciar.setFixedSize(36, 36)
        self.btn_reiniciar.setIconSize(QSize(18, 18))
        self.btn_reiniciar.setCursor(Qt.PointingHandCursor)
        self.btn_reiniciar.setToolTip("Reiniciar video")
        self.btn_reiniciar.setAccessibleName("Reiniciar video")
        self.btn_reiniciar.clicked.connect(lambda: self.video.buscar(0))
        controles.addWidget(self.btn_reiniciar)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setCursor(Qt.PointingHandCursor)
        self.slider.sliderPressed.connect(self._iniciar_busqueda)
        self.slider.sliderReleased.connect(self._terminar_busqueda)
        controles.addWidget(self.slider, 1)

        self.tiempo = QLabel("0:00 / 0:00")
        self.tiempo.setObjectName("tutorialTiempo")
        self.tiempo.setAlignment(Qt.AlignCenter)
        controles.addWidget(self.tiempo)

        self.btn_volumen = QPushButton(crear_icono_herramienta("volumen", "#0c4e77"), "")
        self.btn_volumen.setObjectName("tutorialControlBtn")
        self.btn_volumen.setFixedSize(34, 34)
        self.btn_volumen.setIconSize(QSize(17, 17))
        self.btn_volumen.setCheckable(True)
        self.btn_volumen.setCursor(Qt.PointingHandCursor)
        self.btn_volumen.setToolTip("Silenciar / Activar sonido")
        self.btn_volumen.toggled.connect(self._on_silencio_toggled)
        controles.addWidget(self.btn_volumen)

        self.slider_volumen = QSlider(Qt.Horizontal)
        self.slider_volumen.setRange(0, 100)
        self.slider_volumen.setValue(85)
        self.slider_volumen.setFixedWidth(78)
        self.slider_volumen.setCursor(Qt.PointingHandCursor)
        self.slider_volumen.setToolTip("Volumen")
        self.slider_volumen.valueChanged.connect(self._on_volumen_cambiado)
        controles.addWidget(self.slider_volumen)

        layout.addLayout(controles)

        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #b42332; font-size: 12px; font-weight: 600;")
        self.error.hide()
        layout.addWidget(self.error)

        self.video.progreso.connect(self._actualizar_progreso)
        self.video.reproduciendo.connect(self._actualizar_estado)
        self.video.fallo.connect(self._mostrar_error)

        if os.path.isfile(self._ruta_video):
            self.video.cargar(self._ruta_video)
        else:
            self._actualizar_estado(False)
            self._mostrar_error(
                f"No se encontró el archivo local del video ({self._ruta_video}). "
                "Haz clic en 'Abrir externo' para verlo en línea."
            )

    def _abrir_video_externo(self):
        if os.path.isfile(self._ruta_video):
            self.video.pausar()
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(self._ruta_video)))
        else:
            QDesktopServices.openUrl(QUrl(URL_VIDEO_TUTORIAL))

    def _on_silencio_toggled(self, silenciado):
        self.video.establecer_silencio(silenciado)
        icono = "volumen_silencio" if silenciado else "volumen"
        self.btn_volumen.setIcon(crear_icono_herramienta(icono, "#0c4e77"))

    def _on_volumen_cambiado(self, valor):
        self.video.establecer_volumen(valor / 100.0)
        if valor == 0 and not self.btn_volumen.isChecked():
            self.btn_volumen.setChecked(True)
        elif valor > 0 and self.btn_volumen.isChecked():
            self.btn_volumen.setChecked(False)

    def _actualizar_estado(self, activo):
        self.play.setIcon(crear_icono_herramienta("pausa" if activo else "play", "#0c4e77"))
        nombre = "Pausar video" if activo else "Reproducir video"
        self.play.setToolTip(nombre)
        self.play.setAccessibleName(nombre)

    def _mostrar_error(self, mensaje):
        self.error.setText(mensaje)
        self.error.show()

    def _actualizar_progreso(self, posicion, duracion):
        self.slider.setRange(0, max(0, duracion))
        if not self.slider.isSliderDown():
            self.slider.setValue(posicion)

        def _reloj(ms):
            return f"{ms // 60000}:{ms // 1000 % 60:02d}"

        self.tiempo.setText(f"{_reloj(posicion)} / {_reloj(duracion)}")

    def _iniciar_busqueda(self):
        self._reanudar = self.video.temporizador.isActive()
        self.video.pausar()

    def _terminar_busqueda(self):
        self.video.buscar(self.slider.value())
        if self._reanudar:
            self.video.reproducir()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space and self.video.contenedor is not None:
            if self.video.temporizador.isActive():
                self.video.pausar()
            else:
                self.video.reproducir()
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event):
        self.video.cerrar()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.video.cerrar()
        super().closeEvent(event)
