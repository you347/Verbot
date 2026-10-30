import sys
import os
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QCoreApplication

# 如果显卡确实有透明窗口黑洞问题，把它加回来 (AA_UseSoftwareOpenGL)
# 一般优先不加以追求最大性能
# QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from src.ui.pet_window import PetWindow

def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False) # 托盘模式下不随窗口关闭而退出
    pet = PetWindow()
    pet.show()
    sys.exit(app.exec())

if __name__ == '__main__':
    main()