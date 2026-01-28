# 医疗知识图谱管理系统 - 服务端 Electron 桌面应用

这是医疗知识图谱管理系统的服务端 Electron 桌面版本。

## 功能特性

- 📚 知识图谱构建：上传医疗文档并自动构建知识图谱
- 🔍 知识可视化：使用 ECharts 可视化知识图谱
- 📄 PDF 文档处理：支持上传和处理 PDF 医疗文档
- 🎯 实时进度：文档处理进度实时显示

## 快速开始

### 开发模式

```bash
# 安装依赖
npm install

# 启动开发模式（需要先启动后端服务 localhost:8000）
npm run electron:dev
```

### 打包应用

```bash
# 打包 Windows 应用
npm run electron:build:win

# 打包 Linux 应用
npm run electron:build:linux

# 打包 macOS 应用
npm run electron:build:mac
```

## 项目结构

```
front_s/
├── electron/              # Electron 主进程
│   ├── main.js           # 主进程入口
│   └── preload.js        # 预加载脚本
├── src/                  # Vue 源代码
│   ├── components/       # Vue 组件
│   │   ├── KnowledgeConstruction.vue
│   │   └── PDFProgressDialog.vue
│   ├── api/             # API 接口
│   ├── App.vue          # 根组件
│   └── main.js          # Vue 入口
├── public/              # 静态资源
├── dist/                # Vue 构建输出
├── dist-electron/       # Electron 打包输出
├── package.json         # 项目配置
└── vite.config.js       # Vite 配置
```

## NPM 脚本

| 命令 | 说明 |
|------|------|
| `npm run dev` | 启动 Vite 开发服务器 |
| `npm run build` | 构建 Vue 应用 |
| `npm run electron:dev` | 启动 Electron 开发模式 |
| `npm run electron:build` | 打包所有平台 |
| `npm run electron:build:win` | 仅打包 Windows |
| `npm run electron:build:linux` | 仅打包 Linux |
| `npm run electron:build:mac` | 仅打包 macOS |

## 后端依赖

本应用需要连接到后端 MCP 服务：

- **默认地址**: http://localhost:8000
- **环境变量**: 可通过 `VITE_API_BASE_URL` 修改

## 键盘快捷键

- `F5`: 刷新页面
- `F11`: 全屏切换
- `F12`: 开发者工具
- `Alt+F4`: 退出应用

## 技术栈

- Vue 3 - 前端框架
- Vite 5 - 构建工具
- Element Plus - UI 组件库
- ECharts 6 - 图表可视化
- Electron 28 - 桌面框架
- Axios - HTTP 客户端

## 使用说明

### 上传医疗文档

1. 点击"选择 PDF 文件"按钮
2. 选择要上传的 PDF 医疗文档
3. 系统自动处理并构建知识图谱
4. 实时查看处理进度

### 查看知识图谱

- 构建完成后，图谱会自动显示
- 支持缩放、拖拽查看
- 点击节点查看详细信息

## 更多信息

查看根目录的 `ELECTRON-DESKTOP-打包指南.md` 了解完整部署流程和常见问题解决方案。

---

© 2025 医疗AI团队

