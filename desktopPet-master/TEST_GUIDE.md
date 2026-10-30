# 桌面宠物功能测试指南

## 🎯 当前修复方案

### 核心改动
1. **浏览器鼠标事件穿透**：设置 `WA_TransparentForMouseEvents = True`，让所有鼠标事件传递给父窗口
2. **窗口直接处理鼠标事件**：在 `mousePressEvent` 中处理点击和拖动
3. **JS执行测试**：页面加载后自动测试JS环境是否正常

---

## 🧪 测试步骤

### 1. 运行程序
```bash
python main.py
```

### 2. 观察控制台输出

#### ✅ 正常启动应该看到：
```
✅ 加载 Live2D 网页: C:\...\assets\live2d\index.html
✅ 页面加载成功，测试JS执行...
[JS LOG] 行号 X: JS测试: window对象存在: true
[JS LOG] 行号 X: JS测试: setLive2DParameter存在: true
[JS LOG] 行号 X: JS测试: model存在: true
[JS LOG] 行号 X: JS测试: 模型内部对象: true
[JS LOG] 行号 X: 模型加载成功！
```

#### ❌ 如果看到错误：
- `页面加载失败` → 检查 HTML 文件路径
- `model存在: false` → Live2D 模型加载失败，检查网络或模型文件
- `参数更新失败` → JS 代码有问题

---

### 3. 测试鼠标跟随

#### 预期行为：
- 移动鼠标，模型头部和眼睛应该跟随
- 控制台每16ms输出一次参数更新

#### 查看日志：
```
[JS LOG] 行号 X: 参数更新: AngleX=15.23, AngleY=-8.45
```

#### 如果没有看到日志：
1. 检查定时器是否启动（第73-76行）
2. 检查 `runJavaScript` 是否被调用
3. 查看是否有 JS 错误

---

### 4. 测试点击互动

#### 点击脸部区域（窗口上1/3处的圆形区域）：
```
📍 窗口接收到点击: (250, 180)
脸部中心: (250, 250), 距离: 70.00, 半径: 125.00
✅ 点击脸部！触发表情
点击次数: 1
[JS LOG] 行号 X: 微笑表情
```

#### 快速点击2次（2秒内）：
```
点击次数: 2
[JS LOG] 行号 X: 生气表情
```

#### 2秒后自动恢复：
```
[JS LOG] 行号 X: 表情已重置
```

---

### 5. 测试窗口拖动

#### 点击非脸部区域：
```
📍 窗口接收到点击: (400, 500)
脸部中心: (250, 250), 距离: 320.00, 半径: 125.00
🖱️ 点击非脸部区域，开始拖动
```

- 按住鼠标左键移动，窗口应该跟随
- 释放鼠标：
```
鼠标释放，停止拖动
```

---

## 🔧 常见问题排查

### 问题1：完全看不到任何日志
**原因**：程序可能没有正常运行
**解决**：
```bash
# 检查是否有Python错误
python main.py 2>&1 | tee output.log
```

### 问题2：看到"页面加载成功"但没有JS日志
**原因**：JS可能被阻止执行
**解决**：
1. 检查网络连接（需要加载CDN资源）
2. 查看浏览器控制台是否有CORS错误
3. 尝试离线下载JS库到本地

### 问题3：鼠标点击没有任何反应
**原因**：浏览器事件穿透未生效
**检查**：
```python
# 确认这行代码存在
self.browser.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
```

### 问题4：能看到点击日志但表情不变
**原因**：JS参数名称错误或模型不支持
**解决**：
1. 查看 `[JS LOG]` 是否有错误
2. 检查参数名是否与 `Hu Tao.cdi3.json` 匹配
3. 尝试手动在HTML控制台测试参数

### 问题5：模型不跟随鼠标
**原因**：`runJavaScript` 执行失败
**调试**：
1. 查看是否有 "参数更新" 的JS日志
2. 检查 `update_live2d_parameters` 是否被定时器调用
3. 确认 `window.setLive2DParameter` 函数存在

---

## 📊 关键代码位置

| 功能 | 文件 | 行号 | 说明 |
|------|------|------|------|
| 浏览器事件穿透 | pet_window.py | 71 | `WA_TransparentForMouseEvents` |
| 鼠标点击处理 | pet_window.py | 128-150 | `mousePressEvent` |
| 鼠标跟随更新 | pet_window.py | 152-180 | `update_live2d_parameters` |
| 表情控制 | pet_window.py | 195-245 | `faceSmile` / `reset_expression` |
| JS参数设置 | index.html | 32-34 | `setLive2DParameter` |
| 模型参数应用 | index.html | 59-64 | `model.on('update')` |

---

## 💡 调整建议

### 调整转头灵敏度
```python
# pet_window.py 第165行
angle_x = max(min(dx / 8, 30.0), -30.0)  # 改为 /10（更慢）或 /5（更快）
```

### 调整脸部检测范围
```python
# pet_window.py 第138行
face_radius = min(self.width(), self.height()) * 0.25  # 改为 0.3（更大）或 0.2（更小）
```

### 调整模型大小
```html
<!-- index.html 第55行 -->
const scale = 0.06;  // 改为 0.05（更小）或 0.08（更大）
```

---

## 🎉 成功标志

如果所有功能正常，你应该看到：
1. ✅ 模型清晰显示在屏幕右下角
2. ✅ 鼠标移动时模型头部和眼睛跟随
3. ✅ 点击脸部触发微笑/生气表情
4. ✅ 点击其他区域可以拖动窗口
5. ✅ 控制台持续输出参数更新日志
6. ✅ 可以进行其他桌面操作（窗口不遮挡）

祝测试顺利！🚀
