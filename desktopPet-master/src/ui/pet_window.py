import os
import math
import time
from PyQt6.QtWidgets import QMainWindow, QApplication, QSystemTrayIcon, QMenu
from PyQt6.QtCore import Qt, QPoint, QUrl, QTimer
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import QWebEngineSettings
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QAction, QIcon
from config import LIVE2D_DIR


class PetWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        # ====== 窗口设置 ======
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |   # 无边框
            Qt.WindowType.WindowStaysOnTopHint |  # 始终置顶
            Qt.WindowType.Tool                     # 不在任务栏显示
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # 窗口透明
        self.setStyleSheet("background: transparent;")

        # 【关键】默认不穿透，可直接拖拽和点击互动
        self.click_through = False

        # 窗口大小
        self.window_width = 500
        self.window_height = 700
        self.resize(self.window_width, self.window_height)

        # 放到屏幕右下角
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.width() - self.window_width - 30,
                  screen.height() - self.window_height - 30)

        # ====== WebEngine 浏览器 ======
        self.browser = QWebEngineView(self)
        self.setCentralWidget(self.browser)
        self.browser.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.browser.setStyleSheet("background: transparent;")
        self.browser.page().settings().setAttribute(
            QWebEngineSettings.WebAttribute.ShowScrollBars, False)
        self.browser.page().setBackgroundColor(QColor(0, 0, 0, 0))

        # 加载 HTML
        html_path = os.path.join(LIVE2D_DIR, "index.html")
        if os.path.exists(html_path):
            self.browser.setUrl(QUrl.fromLocalFile(html_path))
            print(f"✅ Live2D 加载: {html_path}")
        else:
            print(f"❌ 未找到: {html_path}")
        self.browser.page().loadFinished.connect(self._on_page_loaded)

        # ====== 互动状态 ======
        self.dragging = False
        self.offset = QPoint()
        self.click_count = 0
        self.last_click_time = 0

        # 表情复位定时器
        self.reset_timer = QTimer(self)
        self.reset_timer.setSingleShot(True)
        self.reset_timer.timeout.connect(self._reset_expression)

        # ====== 性能优化 ======
        self.last_frame_time = 0
        self.frame_interval = 0.05   # 50ms = 20fps，降低 JS 注入频率
        self.last_mouse_pos = QPoint(-9999, -9999)
        self.model_ready = False

        # ====== 系统托盘 ======
        self._init_tray()

        # ====== 动画定时器 ======
        self.anim_timer = QTimer(self)
        self.anim_timer.setInterval(50)  # 50ms
        self.anim_timer.timeout.connect(self._update_frame)
        self.anim_timer.start()

    # ───────────── 页面加载 ─────────────
    def _on_page_loaded(self, ok):
        if ok:
            print("✅ 页面加载完成")
            js = """(function(){
                var r = [];
                r.push('PIXI: ' + (typeof PIXI !== 'undefined'));
                r.push('model: ' + (typeof window.model !== 'undefined'));
                r.push('setParam: ' + (typeof window.setLive2DParameter !== 'undefined'));
                return r.join(', ');
            })()"""
            self.browser.page().runJavaScript(js, self._on_js_test)
        else:
            print("❌ 页面加载失败")

    def _on_js_test(self, result):
        print(f"🔍 JS 环境: {result}")
        if result and 'model: true' in str(result):
            self.model_ready = True
            print("✅ 模型已就绪，开始互动！")
        else:
            print("⚠️ 模型可能未加载完成，3秒后重试...")
            QTimer.singleShot(3000, self._retry_model_check)

    def _retry_model_check(self):
        js = "(function(){ return typeof window.model !== 'undefined' && window.model !== null; })()"
        self.browser.page().runJavaScript(js, self._on_retry_result)

    def _on_retry_result(self, result):
        if result:
            self.model_ready = True
            print("✅ 模型延迟加载完成！")
        else:
            print("❌ 模型仍未加载，请检查控制台错误")

    # ───────────── 系统托盘 ─────────────
    def _init_tray(self):
        self.tray = QSystemTrayIcon(self)
        icon_path = os.path.join(LIVE2D_DIR, "胡桃", "Icon.png")
        if os.path.exists(icon_path):
            self.tray.setIcon(QIcon(icon_path))

        menu = QMenu()
        self.mode_action = QAction("🖱️ 互动模式（可拖拽）", self)
        self.mode_action.triggered.connect(self._toggle_mode)
        menu.addAction(self.mode_action)
        menu.addSeparator()
        quit_action = QAction("退出", self)
        quit_action.triggered.connect(QApplication.quit)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.show()
        self.tray.activated.connect(self._on_tray_click)

    def _on_tray_click(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._toggle_mode()

    def _toggle_mode(self):
        """切换 互动模式 / 穿透模式"""
        self.click_through = not self.click_through
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, self.click_through)
        if self.click_through:
            self.mode_action.setText("🖱️ 穿透模式（点击穿透桌面）")
            self.dragging = False
            print("🔓 穿透模式")
        else:
            self.mode_action.setText("🖱️ 互动模式（可拖拽）")
            print("🔒 互动模式")

    # ───────────── 鼠标事件 ─────────────
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            cx, cy = self.width() // 2, self.height() // 3
            r = min(self.width(), self.height()) * 0.25
            dist = math.sqrt((e.position().x() - cx)**2 + (e.position().y() - cy)**2)

            if dist <= r:
                self._face_click()        # 点头部 → 表情
            else:
                self.dragging = True       # 点其他位置 → 拖拽
                self.offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self.dragging:
            self.move(e.globalPosition().toPoint() - self.offset)

    def mouseReleaseEvent(self, e):
        self.dragging = False

    # ───────────── 每帧更新（鼠标跟随） ─────────────
    def _update_frame(self):
        now = time.time()
        if now - self.last_frame_time < self.frame_interval:
            return

        # 全局鼠标位置（全屏跟随）
        pos = QCursor.pos()
        dx_mouse = pos.x() - self.last_mouse_pos.x()
        dy_mouse = pos.y() - self.last_mouse_pos.y()

        # 鼠标没动就只更新呼吸
        if abs(dx_mouse) < 3 and abs(dy_mouse) < 3:
            if self.model_ready:
                breath = (math.sin(now * 2.5) + 1.0) / 2.0
                self.browser.page().runJavaScript(
                    f"try{{window.setLive2DParameter('ParamBreath',{breath:.3f})}}catch(e){{}}")
            self.last_frame_time = now
            return

        self.last_mouse_pos = pos
        self.last_frame_time = now

        # 相对窗口中心的偏移
        center = self.geometry().center()
        dx = pos.x() - center.x()
        dy = pos.y() - center.y()

        # 头部角度 (-30~30)
        ax = max(min(dx / 8, 30.0), -30.0)
        ay = max(min(-dy / 8, 30.0), -30.0)
        # 眼球 (-1~1)
        ex = ax / 30.0
        ey = ay / 30.0
        # 身体 (-10~10)
        bx = max(min(dx / 16, 10.0), -10.0)
        by = max(min(-dy / 16, 10.0), -10.0)
        bz = ax * 0.1
        # 呼吸
        breath = (math.sin(now * 2.5) + 1.0) / 2.0

        js = (f"try{{"
              f"window.setLive2DParameter('ParamAngleX',{ax:.2f});"
              f"window.setLive2DParameter('ParamAngleY',{ay:.2f});"
              f"window.setLive2DParameter('ParamEyeBallX',{ex:.3f});"
              f"window.setLive2DParameter('ParamEyeBallY',{ey:.3f});"
              f"window.setLive2DParameter('ParamBreath',{breath:.3f});"
              f"window.setLive2DParameter('ParamBodyAngleX',{bx:.2f});"
              f"window.setLive2DParameter('ParamBodyAngleY',{by:.2f});"
              f"window.setLive2DParameter('ParamBodyAngleZ',{bz:.2f})"
              f"}}catch(e){{}}")
        self.browser.page().runJavaScript(js)

    # ───────────── 表情互动 ─────────────
    def _face_click(self):
        now = time.time()
        if now - self.last_click_time > 2.0:
            self.click_count = 0
        self.click_count += 1
        self.last_click_time = now
        self.reset_timer.start(2500)

        if self.click_count == 1:
            # 微笑
            js = ("try{"
                  "window.setLive2DParameter('ParamEyeLSmile',1);"
                  "window.setLive2DParameter('ParamEyeRSmile',1);"
                  "window.setLive2DParameter('ParamMouthForm',1);"
                  "window.setLive2DParameter('ParamMouthOpenY',0.2)"
                  "}catch(e){}")
        elif self.click_count == 2:
            # 生气
            js = ("try{"
                  "window.setLive2DParameter('ParamBrowLForm',-1);"
                  "window.setLive2DParameter('ParamBrowRForm',-1);"
                  "window.setLive2DParameter('ParamBrowLAngle',-1);"
                  "window.setLive2DParameter('ParamBrowRAngle',-1);"
                  "window.setLive2DParameter('ParamEyeLOpen',0.7);"
                  "window.setLive2DParameter('ParamEyeROpen',0.7);"
                  "window.setLive2DParameter('ParamMouthForm',-1);"
                  "window.setLive2DParameter('ParamMouthOpenY',0.3)"
                  "}catch(e){}")
        else:
            # 惊讶 + 幽灵
            js = ("try{"
                  "window.setLive2DParameter('ParamEyeLOpen',1);"
                  "window.setLive2DParameter('ParamEyeROpen',1);"
                  "window.setLive2DParameter('ParamMouthOpenY',0.8);"
                  "window.setLive2DParameter('ParamBrowLForm',0);"
                  "window.setLive2DParameter('ParamBrowRForm',0)"
                  "}catch(e){}")
            self.click_count = 0
        self.browser.page().runJavaScript(js)

    def _reset_expression(self):
        js = ("try{"
              "window.setLive2DParameter('ParamMouthForm',0);"
              "window.setLive2DParameter('ParamMouthOpenY',0);"
              "window.setLive2DParameter('ParamEyeLOpen',1);"
              "window.setLive2DParameter('ParamEyeROpen',1);"
              "window.setLive2DParameter('ParamEyeLSmile',0);"
              "window.setLive2DParameter('ParamEyeRSmile',0);"
              "window.setLive2DParameter('ParamBrowLForm',0);"
              "window.setLive2DParameter('ParamBrowRForm',0);"
              "window.setLive2DParameter('ParamBrowLAngle',0);"
              "window.setLive2DParameter('ParamBrowRAngle',0)"
              "}catch(e){}")
        self.browser.page().runJavaScript(js)
        self.click_count = 0