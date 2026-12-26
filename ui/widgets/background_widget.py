'''启动器背景绘制控件'''

import logging
import math
import os
import time
from pathlib import Path
from PySide6.QtCore import (QRect, QRectF, Qt, QUrl, QTimer, Signal)
from PySide6.QtGui import (QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap)
from PySide6.QtWidgets import (QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene, QWidget)
from core.background import (
    IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, current_image, get_settings,
    is_background_video_failed, mark_background_video_failed, next_image,
)
from ui.design import WINDOW_DARK, WINDOW_LIGHT
from ui.refresh_rate import current_max_refresh_rate, display_monitor
from ui.scaling import window_interacting

logger = logging.getLogger('Background')


def loaded_multimedia_plugins():
    '''返回当前进程实际加载的多媒体插件文件名；枚举失败返回 None。'''

    import sys
    if sys.platform != 'win32':
        return None
    try:
        import ctypes
        from ctypes import wintypes
        psapi = ctypes.WinDLL('psapi', use_last_error=True)
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        enum_modules = psapi.EnumProcessModules
        enum_modules.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.HMODULE),
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        enum_modules.restype = wintypes.BOOL
        module_name = psapi.GetModuleFileNameExW
        module_name.argtypes = [
            wintypes.HANDLE, wintypes.HMODULE,
            wintypes.LPWSTR, wintypes.DWORD,
        ]
        module_name.restype = wintypes.DWORD
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        process = kernel32.GetCurrentProcess()
        modules = (wintypes.HMODULE * 1024)()
        needed = wintypes.DWORD()
        if not enum_modules(
            process, modules, ctypes.sizeof(modules), ctypes.byref(needed)
        ):
            return None
        count = min(
            len(modules),
            int(needed.value) // ctypes.sizeof(wintypes.HMODULE),
        )
        names = []
        for index in range(count):
            buffer = ctypes.create_unicode_buffer(1024)
            if module_name(process, modules[index], buffer, 1024):
                name = Path(buffer.value).name
                if name.lower().endswith('mediaplugin.dll'):
                    names.append(name)
        return sorted(set(names), key=str.lower)
    except Exception:
        return None


class BackgroundWidget(QWidget):
    video_state_changed = Signal(bool)
    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = None
        self._source_path = ''
        self._blurred = None
        self._blur_radius = -1
        self._scaled = None
        self._scaled_key = None
        self._auto_cache = None
        self._auto_key = None
        self._video_player = None
        self._video_sink = None
        self._video_audio = None
        self._video_image = None
        self._video_path = ''
        self._video_volume = 0.7
        self._video_source_cache = None
        self._video_source_key = None
        self._video_auto_cache = None
        self._video_auto_key = None
        self._freeze_updates = False
        self._throttled = False
        self._throttled_resume = False
        self._video_display_monitor = None
        self._display_refresh_rate = current_max_refresh_rate()
        self._video_frame_min_interval = 1.0 / max(
            1.0, self._display_refresh_rate
        )
        self._last_video_frame_time = 0.0
        self._video_frames_seen = 0
        self._video_frame_ready = False
        self._video_failed_path = ''
        self._video_failure_logged = False
        self._video_advance_scheduled = False
        self._video_state_last = None
        self._video_fallback_timer = QTimer(self)
        self._video_fallback_timer.setSingleShot(True)
        self._video_fallback_timer.setInterval(3500)
        self._video_fallback_timer.timeout.connect(self._on_video_fallback_timeout)
        # 解码器有时会持续输出全黑帧而不报错；首帧/后续帧亮度采样后，
        # 连续黑帧超过 1.8 秒就判定失败，保留静态 fallback。
        self._video_black_timer = QTimer(self)
        self._video_black_timer.setSingleShot(True)
        self._video_black_timer.setInterval(1800)
        self._video_black_timer.timeout.connect(self._on_video_black_timeout)
        self._light = False
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)

    def freeze_video_updates(self, freeze: bool):
        '''侧栏动画期间冻结视频帧更新，避免每帧重绘 1080p 视频拖慢动画。'''

        freeze = bool(freeze)
        if freeze == self._freeze_updates:
            return
        self._freeze_updates = freeze
        if not freeze:
            self.update()

    def _bind_display_monitor(self) -> None:
        try:
            monitor = display_monitor()
            monitor.rate_changed.connect(self._on_display_refresh_changed)
            monitor.acquire()
        except Exception:
            return
        self._video_display_monitor = monitor
        self._on_display_refresh_changed(monitor.refresh_rate())

    def _unbind_display_monitor(self) -> None:
        monitor = self._video_display_monitor
        self._video_display_monitor = None
        if monitor is None:
            return
        try:
            monitor.rate_changed.disconnect(self._on_display_refresh_changed)
        except Exception:
            pass
        try:
            monitor.release()
        except Exception:
            pass

    def _on_display_refresh_changed(self, rate) -> None:
        try:
            hz = float(rate)
        except (TypeError, ValueError):
            hz = 60.0
        if not math.isfinite(hz) or hz <= 0:
            hz = 60.0
        self._display_refresh_rate = hz
        self._video_frame_min_interval = 1.0 / max(1.0, hz)

    def set_load_throttled(self, throttled: bool):
        '''系统繁忙/主线程卡顿时暂停视频更新，优先保证界面操作流畅。'''

        throttled = bool(throttled)
        if throttled == self._throttled:
            return
        self._throttled = throttled
        player = self._video_player
        if player is None:
            return
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            if throttled:
                if player.playbackState() == QMediaPlayer.PlayingState:
                    self._throttled_resume = True
                    player.pause()
            elif self._throttled_resume:
                self._throttled_resume = False
                if (
                    not self._freeze_updates
                    and self.isVisible()
                    and not self.window().isMinimized()
                ):
                    player.play()
                    self._emit_video_state(True)
                    if not self._video_frame_ready:
                        self._video_fallback_timer.start()
            else:
                self._throttled_resume = False
        except Exception:
            self._throttled_resume = False

    def set_light(self, light: bool):
        self._light = bool(light)
        self.update()

    def _fallback_image_path(self, video_path):
        '''视频首帧前/失败时使用的静态图：同名图 → 背景目录任意图。'''

        path = Path(video_path)
        for suffix in ('.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif'):
            candidate = path.with_suffix(suffix)
            if candidate.is_file():
                return candidate
        try:
            candidates = sorted(
                (
                    item for item in path.parent.iterdir()
                    if item.is_file()
                    and item.suffix.lower() in IMAGE_EXTENSIONS
                    and item != path
                ),
                key=lambda item: item.name.lower(),
            )
        except OSError:
            candidates = []
        return candidates[0] if candidates else None

    def _load_video_fallback(self, video_path):
        fallback = self._fallback_image_path(video_path)
        self._source = None
        self._source_path = ''
        self._blurred = None
        self._blur_radius = -1
        self._scaled = None
        self._scaled_key = None
        self._auto_cache = None
        self._auto_key = None
        if fallback is None:
            return
        pix = QPixmap(str(fallback))
        if not pix.isNull():
            self._source = pix
            self._source_path = str(fallback)

    def reload(self, force: bool=False):
        settings = get_settings()
        path = current_image() if settings['enabled'] else None
        is_video = bool(path and Path(path).is_file() and Path(path).suffix.lower() in VIDEO_EXTENSIONS)
        if is_video:
            path_text = str(path)
            if path_text == self._video_failed_path:
                # 只有文件本身没被替换时才继续跳过；用户换了同路径的新
                # 文件后自动解除失败记录并重试。
                if is_background_video_failed(path_text):
                    if self._source is None:
                        self._load_video_fallback(path_text)
                    self.update()
                    return
                self._video_failed_path = ''
            if path_text != self._video_path or self._source is None:
                self._load_video_fallback(path_text)
            if force or path_text != self._video_path or self._video_player is None:
                self._start_video(path)
            else:
                try:
                    self._video_player.play()
                except RuntimeError:
                    pass
            self.update()
            return
        self._stop_video()
        new_path = str(path) if path and Path(path).is_file() else ''
        if force or new_path != self._source_path:
            self._source = None
            self._source_path = ''
            self._blurred = None
            self._blur_radius = -1
            self._scaled = None
            self._scaled_key = None
            self._auto_cache = None
            self._auto_key = None
            if new_path:
                pix = QPixmap(new_path)
                if not pix.isNull():
                    self._source = pix
                    self._source_path = new_path
        self.update()

    def video_available(self) -> bool:
        player = self._video_player
        if player is None:
            return False
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            state = player.playbackState()
            return state in (
                QMediaPlayer.PlayingState, QMediaPlayer.PausedState
            )
        except Exception:
            return False

    def _emit_video_state(self, playing):
        """只在真实播放状态变化时通知 UI，避免加载/失败阶段闪烁。"""

        value = bool(playing)
        if value == self._video_state_last:
            return
        self._video_state_last = value
        self.video_state_changed.emit(value)

    @staticmethod
    def _media_backend_details():
        backend = os.environ.get('QT_MEDIA_BACKEND', '') or '(unset)'
        pack_text = 'none'
        try:
            from core.media_pack import active_root, active_version
            pack_root = active_root()
            if pack_root is not None:
                pack_text = active_version() or pack_root.name
        except Exception:
            pass
        plugins = loaded_multimedia_plugins()
        if plugins is None:
            # 非 Windows 或 API 不可用时退回磁盘检测，避免诊断恒为 unknown。
            plugins = []
            try:
                import PySide6
                plugin_dir = (
                    Path(PySide6.__file__).resolve().parent
                    / 'plugins' / 'multimedia'
                )
                if plugin_dir.is_dir():
                    plugins = sorted(
                        path.name for path in plugin_dir.glob('*.dll')
                    )
            except Exception:
                pass
        return (
            f'QT_MEDIA_BACKEND={backend}; pack={pack_text}; '
            f'multimedia={plugins or "unknown"}'
        )

    def _video_failure_details(self, player=None):
        player = player or self._video_player
        details = [self._media_backend_details()]
        if player is not None:
            try:
                details.append(f'error={player.errorString()!r}')
            except Exception:
                pass
            try:
                status = player.mediaStatus()
                name = getattr(status, 'name', str(status))
                details.append(f'mediaStatus={name}')
            except Exception:
                pass
            try:
                error = player.error()
                name = getattr(error, 'name', str(error))
                details.append(f'errorCode={name}')
            except Exception:
                pass
        return '; '.join(details)

    def video_playing(self) -> bool:
        player = self._video_player
        if player is None:
            return False
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            return player.playbackState() == QMediaPlayer.PlayingState
        except Exception:
            return False

    def set_video_audio_enabled(self, enabled: bool):
        enabled = bool(enabled)
        audio = self._video_audio
        if audio is None:
            if not enabled:
                return
            player = self._video_player
            if player is None:
                return
            try:
                from PySide6.QtMultimedia import QAudioOutput
                audio = QAudioOutput(self)
                audio.setVolume(self._video_volume)
                audio.setMuted(False)
                player.setAudioOutput(audio)
                self._video_audio = audio
            except Exception:
                pass
            return
        try:
            audio.setMuted(not enabled)
            if enabled:
                audio.setVolume(self._video_volume)
        except RuntimeError:
            pass

    def set_video_volume(self, percent):
        '''设置背景视频音量（0-100）。'''

        try:
            value = max(0.0, min(1.0, float(percent) / 100.0))
        except (TypeError, ValueError):
            return
        self._video_volume = value
        audio = self._video_audio
        if audio is None:
            return
        try:
            from core.config import ConfigManager
            enabled = bool(ConfigManager().get('background_video_audio', False))
            audio.setVolume(value)
            audio.setMuted(not enabled)
        except RuntimeError:
            pass
        except Exception:
            pass

    def video_audio_enabled(self) -> bool:
        audio = self._video_audio
        if audio is None:
            return False
        try:
            return not audio.isMuted()
        except RuntimeError:
            return False

    def toggle_video(self) -> bool:
        '''切换背景视频播放/暂停，返回切换后是否正在播放。'''

        player = self._video_player
        if player is None:
            return False
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            if self._throttled:
                self._throttled_resume = not self._throttled_resume
                self._emit_video_state(self._throttled_resume)
                return self._throttled_resume
            if player.playbackState() == QMediaPlayer.PlayingState:
                player.pause()
                return False
            player.play()
            return True
        except Exception:
            return False

    def pause_video(self):
        player = self._video_player
        if player is None:
            return
        self._throttled_resume = False
        try:
            player.pause()
        except RuntimeError:
            pass

    def play_video(self):
        player = self._video_player
        if player is None:
            return
        if self._throttled:
            self._throttled_resume = True
            self._emit_video_state(True)
            return
        try:
            player.play()
        except RuntimeError:
            pass

    def _start_video(self, path):
        self._stop_video()
        self._video_frame_ready = False
        self._video_failure_logged = False
        self._bind_display_monitor()
        try:
            from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
            player = QMediaPlayer(self)
            sink = QVideoSink(self)
            audio = None
            try:
                from core.config import ConfigManager
                audio_enabled = bool(
                    ConfigManager().get('background_video_audio', False)
                )
            except Exception:
                audio_enabled = False
            # 默认不播放音频时不要创建音频设备，避免后台音频线程和设备
            # 回调占用资源；用户开启视频声音时再延迟创建。
            if audio_enabled:
                from PySide6.QtMultimedia import QAudioOutput
                audio = QAudioOutput(self)
                audio.setVolume(self._video_volume)
                audio.setMuted(False)
                player.setAudioOutput(audio)
            player.setVideoOutput(sink)
            # 先挂好状态和引用，再 setSource/play：部分后端会在 setSource
            # 阶段同步发出 InvalidMedia，不能等赋值完成才处理。
            self._video_player = player
            self._video_sink = sink
            self._video_audio = audio
            self._video_path = str(path)
            sink.videoFrameChanged.connect(self._on_video_frame)
            player.playbackStateChanged.connect(self._on_video_playback_state)
            player.errorOccurred.connect(self._on_video_error)
            player.mediaStatusChanged.connect(self._on_video_media_status)
            player.setSource(QUrl.fromLocalFile(str(path)))
            player.setLoops(QMediaPlayer.Infinite)
            self._video_fallback_timer.start()
            logger.info('背景视频启动: %s (%s)', path, self._media_backend_details())
            if self._throttled:
                self._throttled_resume = True
            else:
                player.play()
        except Exception as exc:
            self._record_video_failure(
                str(path), '背景视频启动失败', str(exc)
            )

    def _record_video_failure(self, path, label, details=''):
        '''记录无法播放的视频，并自动切换到下一个可用背景。'''

        path = str(path or '')
        if not path or path == self._video_failed_path:
            return
        self._video_failed_path = path
        details = details or self._video_failure_details()
        try:
            mark_background_video_failed(path, label)
        except Exception:
            pass
        if not self._video_failure_logged:
            self._video_failure_logged = True
            logger.warning(
                '%s，已记录并跳过该文件: %s (%s)',
                label, path, details,
            )
        self._stop_video()
        self.update()
        try:
            exists = Path(path).is_file()
        except OSError:
            exists = False
        if exists:
            self._schedule_next_background()

    def _schedule_next_background(self):
        if self._video_advance_scheduled:
            return
        self._video_advance_scheduled = True
        QTimer.singleShot(80, self._advance_after_video_failure)

    def _advance_after_video_failure(self):
        self._video_advance_scheduled = False
        try:
            candidate = next_image()
        except Exception:
            candidate = None
        if not candidate:
            return
        text = str(candidate)
        if text == self._video_failed_path:
            return
        try:
            if not Path(candidate).is_file():
                return
        except OSError:
            return
        if is_background_video_failed(candidate):
            return
        self.reload(force=True)

    def _on_video_error(self, *_args):
        path = self._video_path
        if not path or path == self._video_failed_path:
            return
        self._record_video_failure(path, '背景视频解码失败')

    def _on_video_fallback_timeout(self):
        if self._throttled:
            return
        if self._video_frame_ready or self._video_player is None:
            return
        path = self._video_path
        if not path:
            return
        self._record_video_failure(path, '背景视频 3.5 秒无首帧')

    @staticmethod
    def _is_black_image(image):
        """判断一帧是否近似全黑；只抽样少量像素，避免拖慢主线程。"""

        try:
            if image is None or image.isNull():
                return False
            sample = image.scaled(
                32, 18, Qt.IgnoreAspectRatio, Qt.FastTransformation
            )
            for y in range(sample.height()):
                for x in range(sample.width()):
                    color = sample.pixelColor(x, y)
                    if max(color.red(), color.green(), color.blue()) > 16:
                        return False
            return True
        except Exception:
            return False

    def _on_video_black_timeout(self):
        path = self._video_path
        if not path or path == self._video_failed_path:
            return
        self._record_video_failure(path, '背景视频持续黑帧（1.8 秒）')

    def _on_video_media_status(self, status):
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            if status == QMediaPlayer.InvalidMedia:
                self._on_video_error()
        except Exception:
            pass

    def _on_video_playback_state(self, state):
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            if state in (QMediaPlayer.PlayingState, QMediaPlayer.PausedState):
                self._emit_video_state(state == QMediaPlayer.PlayingState)
        except Exception:
            pass

    def _stop_video(self):
        self._unbind_display_monitor()
        player = self._video_player
        sink = self._video_sink
        audio = self._video_audio
        self._video_fallback_timer.stop()
        self._video_black_timer.stop()
        self._video_frame_ready = False
        self._last_video_frame_time = 0.0
        self._video_frames_seen = 0
        self._throttled_resume = False
        self._video_player = None
        self._video_sink = None
        self._video_audio = None
        self._video_image = None
        self._video_path = ''
        self._invalidate_video_cache()
        if sink is not None:
            try:
                sink.videoFrameChanged.disconnect(self._on_video_frame)
            except (RuntimeError, TypeError):
                pass
            try:
                sink.deleteLater()
            except RuntimeError:
                pass
        if player is not None:
            try:
                # 关闭时同步 setSource(QUrl()) 可能卡住媒体后端；
                # stop + deleteLater 已足够释放播放器。
                player.stop()
                player.deleteLater()
            except RuntimeError:
                pass
        if audio is not None:
            try:
                audio.deleteLater()
            except RuntimeError:
                pass
        self._emit_video_state(False)

    def shutdown(self):
        """关闭启动器时释放 QMediaPlayer/QVideoSink/QAudioOutput。"""

        self._freeze_updates = True
        self._stop_video()
        self._source = None
        self._scaled = None
        self._blurred = None

    def _invalidate_video_cache(self):
        self._video_source_cache = None
        self._video_source_key = None
        self._video_auto_cache = None
        self._video_auto_key = None

    def _on_video_frame(self, frame):
        if self._video_player is None or self._throttled:
            return
        try:
            if frame is None or not frame.isValid():
                return
        except Exception:
            return
        if self._freeze_updates:
            return
        # 视频按源帧率驱动；只用当前最高显示器刷新率作为上限，不做低帧率
        # 节流，拖动/缩放窗口期间也继续播放。
        now = time.monotonic()
        min_interval = self._video_frame_min_interval
        if (
            self._last_video_frame_time
            and min_interval > 0
            and now - self._last_video_frame_time < min_interval * 0.75
        ):
            return
        self._last_video_frame_time = now
        try:
            image = frame.toImage()
            if image.isNull():
                return
            self._video_frames_seen += 1
            # 黑帧检测只用于首帧失败判定，之后低频抽查，避免每个视频
            # 帧在 Python 里逐像素扫描拖慢高帧率播放。
            if (
                not self._video_frame_ready
                or self._video_frames_seen % 120 == 0
            ):
                if self._is_black_image(image):
                    # 全黑帧不覆盖 fallback；持续黑帧由 1.8 秒定时器判定失败。
                    if not self._video_black_timer.isActive():
                        self._video_black_timer.start()
                    return
            # 收到正常帧后取消黑帧判定，再恢复视频帧。
            self._video_black_timer.stop()
            self._video_frame_ready = True
            self._video_fallback_timer.stop()
            dpr = max(1.0, float(self.devicePixelRatioF()))
            target_w = max(1, int(round(self.width() * dpr)))
            target_h = max(1, int(round(self.height() * dpr)))
            if image.width() != target_w or image.height() != target_h:
                image = image.scaled(
                    target_w, target_h,
                    Qt.KeepAspectRatioByExpanding,
                    Qt.SmoothTransformation,
                )
            self._video_image = image
            self._invalidate_video_cache()
            self.update()
        except Exception:
            return

    def showEvent(self, event):
        if self._video_player is not None and not self._throttled:
            try:
                self._video_player.play()
            except RuntimeError:
                pass
        super().showEvent(event)

    def hideEvent(self, event):
        if self._video_player is not None:
            try:
                self._video_player.pause()
                self._emit_video_state(False)
            except RuntimeError:
                pass
        super().hideEvent(event)

    def resizeEvent(self, event):
        self._scaled = None
        self._scaled_key = None
        # 保留上一尺寸的缩放缓存：拖动/缩放窗口期间先用它做快速拉伸，
        # 交互结束后正常绘制会按新尺寸重新生成并替换缓存。
        super().resizeEvent(event)

    def _video_source_pixmap(self, blur: int) -> QPixmap:
        if self._video_image is None:
            return QPixmap()
        key = (self._video_image.cacheKey(), int(blur))
        if self._video_source_cache is not None and self._video_source_key == key:
            return self._video_source_cache
        source = QPixmap.fromImage(self._video_image)
        source = self._blur_video_frame(source, blur)
        self._video_source_cache = source
        self._video_source_key = key
        return source

    def _video_auto_pixmap(self, source: QPixmap, size) -> QPixmap:
        key = (source.cacheKey(), int(size.width()), int(size.height()))
        if self._video_auto_cache is not None and self._video_auto_key == key:
            return self._video_auto_cache
        scaled = source.scaled(
            size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        self._video_auto_cache = scaled
        self._video_auto_key = key
        return scaled

    def _static_auto_pixmap(self, source: QPixmap, size) -> QPixmap:
        '''静态背景图按窗口尺寸缓存缩放结果，窗口重绘不再每帧缩放大图。'''

        key = (source.cacheKey(), int(size.width()), int(size.height()))
        if self._auto_cache is not None and self._auto_key == key:
            return self._auto_cache
        scaled = source.scaled(
            size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        self._auto_cache = scaled
        self._auto_key = key
        return scaled

    def _scaled_source(self) -> QPixmap:
        if self._source is None:
            return QPixmap()
        key = self.width(), self.height()
        if self._scaled is not None and self._scaled_key == key:
            return self._scaled
        max_w = max(self.width(), 640)
        max_h = max(self.height(), 480)
        if self._source.width() > max_w * 2 or self._source.height() > max_h * 2:
            self._scaled = self._source.scaled(max_w * 2, max_h * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            self._scaled = self._source
        self._scaled_key = key
        return self._scaled

    def _blur_pixmap(self, pix: QPixmap, radius: int) -> QPixmap:
        if radius <= 0 or pix.isNull():
            return pix
        if self._blurred is not None and self._blur_radius == radius:
            return self._blurred
        scene = QGraphicsScene()
        item = QGraphicsPixmapItem(pix)
        effect = QGraphicsBlurEffect()
        effect.setBlurRadius(radius)
        item.setGraphicsEffect(effect)
        scene.addItem(item)
        out = QImage(pix.size(), QImage.Format_ARGB32_Premultiplied)
        out.fill(Qt.transparent)
        painter = QPainter(out)
        scene.render(painter, QRectF(out.rect()), QRectF(pix.rect()))
        painter.end()
        self._blurred = QPixmap.fromImage(out)
        self._blur_radius = radius
        return self._blurred

    def _blur_video_frame(self, pix: QPixmap, radius: int) -> QPixmap:
        '''视频逐帧模糊：降采样再放大，避免 QGraphicsBlurEffect 拖慢播放。'''

        if radius <= 0 or pix.isNull():
            return pix
        factor = max(0.06, 1.0 / (1.0 + radius * 0.35))
        small_w = max(32, int(pix.width() * factor))
        small_h = max(18, int(pix.height() * factor))
        small = pix.scaled(small_w, small_h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        return small.scaled(pix.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    def _paint_background_overlay(self, painter, rect, settings):
        painter.setOpacity(1.0)
        if self._light:
            painter.fillRect(rect, QColor(248, 251, 251, 50))
            if settings['overlay']:
                gradient = QLinearGradient(0, 0, 0, rect.height())
                gradient.setColorAt(0, QColor(248, 251, 251, 28))
                gradient.setColorAt(1, QColor(230, 243, 243, 92))
                painter.fillRect(rect, gradient)
        else:
            painter.fillRect(rect, QColor(18, 23, 23, 92))
            if settings['overlay']:
                gradient = QLinearGradient(0, 0, 0, rect.height())
                gradient.setColorAt(0, QColor(18, 23, 23, 108))
                gradient.setColorAt(1, QColor(15, 76, 76, 150))
                painter.fillRect(rect, gradient)

    def paintEvent(self, event):
        interacting = window_interacting(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        # 缩放期间静态背景先用已缓存纹理快速拉伸；视频背景始终绘制
        # 最新帧（只临时关闭平滑缩放），不会因为拖动窗口而暂停。
        painter.setRenderHint(
            QPainter.SmoothPixmapTransform, not interacting
        )
        rect = self.rect()
        clip_key = (rect.width(), rect.height())
        if getattr(self, '_clip_key', None) != clip_key:
            clip_path = QPainterPath()
            clip_path.addRoundedRect(QRectF(rect), 14, 14)
            self._clip_path = clip_path
            self._clip_key = clip_key
        painter.setClipPath(self._clip_path)
        painter.fillRect(rect, QColor(WINDOW_LIGHT if self._light else WINDOW_DARK))
        settings = get_settings()
        video_source = self._video_image is not None
        if (
            interacting and not video_source
            and settings['fit'] == 'auto'
        ):
            cached = self._auto_cache
            if cached is not None and not cached.isNull():
                rw, rh = max(1, rect.width()), max(1, rect.height())
                cw, ch = max(1, cached.width()), max(1, cached.height())
                scale = max(rw / float(cw), rh / float(ch))
                src_w = max(1, min(cw, int(round(rw / scale))))
                src_h = max(1, min(ch, int(round(rh / scale))))
                src_x = max(0, (cw - src_w) // 2)
                src_y = max(0, (ch - src_h) // 2)
                opacity = max(0, min(100, settings['opacity'])) / 100.0
                painter.setOpacity(opacity)
                painter.drawPixmap(
                    rect, cached, QRect(src_x, src_y, src_w, src_h)
                )
                self._paint_background_overlay(painter, rect, settings)
                painter.end()
                return
        if (
            video_source
            and int(settings['blur']) <= 0
            and settings['fit'] == 'auto'
        ):
            # 无模糊的默认视频背景直接绘制 QImage：省掉每帧 QPixmap
            # 转换、二次平滑缩放和纹理上传，电脑繁忙时仍能保持顺滑。
            image = self._video_image
            iw, ih = image.width(), image.height()
            rw, rh = max(1, rect.width()), max(1, rect.height())
            if iw > 0 and ih > 0:
                dst_aspect = rw / float(rh)
                src_aspect = iw / float(ih)
                if src_aspect > dst_aspect:
                    crop_w = max(1, int(round(ih * dst_aspect)))
                    crop = QRect(
                        max(0, (iw - crop_w) // 2), 0, crop_w, ih
                    )
                else:
                    crop_h = max(1, int(round(iw / dst_aspect)))
                    crop = QRect(
                        0, max(0, (ih - crop_h) // 2), iw, crop_h
                    )
                opacity = max(0, min(100, settings['opacity'])) / 100.0
                painter.setOpacity(opacity)
                painter.drawImage(rect, image, crop)
                self._paint_background_overlay(painter, rect, settings)
                painter.end()
                return
        if video_source:
            source = self._video_source_pixmap(settings['blur'])
        elif self._source is not None:
            source = self._scaled_source()
            source = self._blur_pixmap(source, settings['blur'])
        else:
            gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
            if self._light:
                gradient.setColorAt(0.0, QColor('#f8fbfb'))
                gradient.setColorAt(1.0, QColor('#dcefef'))
            else:
                gradient.setColorAt(0.0, QColor('#243434'))
                gradient.setColorAt(1.0, QColor('#101616'))
            painter.fillRect(rect, QBrush(gradient))
            painter.end()
            return
        opacity = max(0, min(100, settings['opacity'])) / 100.0
        painter.setOpacity(opacity)
        mode = settings['fit']
        if mode == 'auto':
            if video_source:
                scaled = self._video_auto_pixmap(source, rect.size())
            else:
                scaled = self._static_auto_pixmap(source, rect.size())
            sx = max(0, (scaled.width() - rect.width()) // 2)
            sy = max(0, (scaled.height() - rect.height()) // 2)
            painter.drawPixmap(rect.topLeft(), scaled, QRect(sx, sy, rect.width(), rect.height()))
        else:
            if mode == 'tile':
                for x in range(0, rect.width(), max(1, source.width())):
                    for y in range(0, rect.height(), max(1, source.height())):
                        painter.drawPixmap(x, y, source)
            if mode == 'center':
                x = (rect.width() - source.width()) // 2
                y = (rect.height() - source.height()) // 2
                painter.drawPixmap(x, y, source)
            elif mode == 'stretch':
                painter.drawPixmap(rect, source)
            else:
                scaled = source.scaled(rect.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                positions = {'top_left': (0, 0), 'top_center': ((rect.width() - scaled.width()) // 2, 0), 'top_right': (rect.width() - scaled.width(), 0), 'middle_left': (0, (rect.height() - scaled.height()) // 2), 'middle_center': ((rect.width() - scaled.width()) // 2, (rect.height() - scaled.height()) // 2), 'middle_right': (rect.width() - scaled.width(), (rect.height() - scaled.height()) // 2), 'bottom_left': (0, rect.height() - scaled.height()), 'bottom_center': ((rect.width() - scaled.width()) // 2, rect.height() - scaled.height()), 'bottom_right': (rect.width() - scaled.width(), rect.height() - scaled.height())}
                x, y = positions.get(mode, positions['middle_center'])
                painter.drawPixmap(x, y, scaled)
        self._paint_background_overlay(painter, rect, settings)
        painter.end()


