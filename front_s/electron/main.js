const { app, BrowserWindow, ipcMain, dialog, Menu } = require('electron');
const path = require('path');
const { spawn, exec } = require('child_process');
const fs = require('fs');
const http = require('http');

const isDev = process.env.NODE_ENV === 'development';
let mainWindow = null;

// 后端服务管理
let backendProcess = null;
let dockerComposeProcess = null;
const BACKEND_PORT = 8000;
const BACKEND_CHECK_INTERVAL = 2000; // 2秒检查一次
const MAX_STARTUP_WAIT = 60000; // 最多等待60秒

/**
 * 创建主窗口
 */
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1600,
    height: 1000,
    minWidth: 1200,
    minHeight: 800,
    title: '医疗知识图谱管理系统 - 服务端',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true,
      devTools: true
    },
    backgroundColor: '#ffffff',
    show: false,
    icon: path.join(__dirname, '../public/icon.png')
  });

  createMenu();

  // 加载应用
  if (isDev) {
    mainWindow.loadURL('http://localhost:3001');
    mainWindow.webContents.openDevTools();
  } else {
    mainWindow.loadFile(path.join(__dirname, '../dist/index.html'));
  }

  mainWindow.once('ready-to-show', () => {
    mainWindow.show();
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });

  // 处理外部链接
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    require('electron').shell.openExternal(url);
    return { action: 'deny' };
  });
}

/**
 * 创建应用菜单
 */
function createMenu() {
  const template = [
    {
      label: '文件',
      submenu: [
        {
          label: '刷新',
          accelerator: 'F5',
          click: () => mainWindow.reload()
        },
        { type: 'separator' },
        {
          label: '退出',
          accelerator: 'Alt+F4',
          click: () => app.quit()
        }
      ]
    },
    {
      label: '编辑',
      submenu: [
        { label: '撤销', accelerator: 'CmdOrCtrl+Z', role: 'undo' },
        { label: '重做', accelerator: 'Shift+CmdOrCtrl+Z', role: 'redo' },
        { type: 'separator' },
        { label: '剪切', accelerator: 'CmdOrCtrl+X', role: 'cut' },
        { label: '复制', accelerator: 'CmdOrCtrl+C', role: 'copy' },
        { label: '粘贴', accelerator: 'CmdOrCtrl+V', role: 'paste' },
        { label: '全选', accelerator: 'CmdOrCtrl+A', role: 'selectAll' }
      ]
    },
    {
      label: '视图',
      submenu: [
        {
          label: '实际大小',
          accelerator: 'CmdOrCtrl+0',
          click: () => mainWindow.webContents.setZoomLevel(0)
        },
        {
          label: '放大',
          accelerator: 'CmdOrCtrl+Plus',
          click: () => {
            const level = mainWindow.webContents.getZoomLevel();
            mainWindow.webContents.setZoomLevel(level + 0.5);
          }
        },
        {
          label: '缩小',
          accelerator: 'CmdOrCtrl+-',
          click: () => {
            const level = mainWindow.webContents.getZoomLevel();
            mainWindow.webContents.setZoomLevel(level - 0.5);
          }
        },
        { type: 'separator' },
        {
          label: '全屏',
          accelerator: 'F11',
          click: () => mainWindow.setFullScreen(!mainWindow.isFullScreen())
        }
      ]
    },
    {
      label: '帮助',
      submenu: [
        {
          label: '关于',
          click: () => {
            dialog.showMessageBox(mainWindow, {
              type: 'info',
              title: '关于',
              message: '医疗知识图谱管理系统 - 服务端',
              detail: 'Version 1.0.0\nElectron + Vue 3\n\n© 2025 医疗AI团队'
            });
          }
        },
        { type: 'separator' },
        {
          label: '开发者工具',
          accelerator: 'F12',
          click: () => mainWindow.webContents.toggleDevTools()
        }
      ]
    }
  ];

  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// ============================================================================
// 后端服务管理
// ============================================================================

/**
 * 检查后端服务是否运行
 */
function checkBackendHealth() {
  return new Promise((resolve) => {
    const req = http.get(`http://localhost:${BACKEND_PORT}/`, { timeout: 1000 }, (res) => {
      resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });
  });
}

/**
 * 等待后端服务启动
 */
async function waitForBackend(maxWait = MAX_STARTUP_WAIT) {
  const startTime = Date.now();
  while (Date.now() - startTime < maxWait) {
    if (await checkBackendHealth()) {
      return true;
    }
    await new Promise(resolve => setTimeout(resolve, BACKEND_CHECK_INTERVAL));
  }
  return false;
}

/**
 * 获取应用资源目录（处理 asar 打包）
 */
function getResourcesPath() {
  if (isDev) {
    return path.join(app.getAppPath(), '..', '..');
  } else {
    // 生产环境：从 asar 包外部获取资源
    return path.join(process.resourcesPath || app.getAppPath(), '..');
  }
}

/**
 * 启动 Docker Compose 服务（Neo4j 和 Redis）
 */
function startDockerServices() {
  return new Promise((resolve, reject) => {
    const resourcesPath = getResourcesPath();
    const dockerComposePath = path.join(resourcesPath, 'docker-compose.server.yml');
    const dockerComposeExists = fs.existsSync(dockerComposePath);
    
    if (!dockerComposeExists) {
      console.log('Docker Compose 配置文件不存在，跳过数据库服务启动');
      resolve(false);
      return;
    }

    // 检查 Docker 是否安装
    exec('docker --version', (error) => {
      if (error) {
        console.log('Docker 未安装或未启动，跳过数据库服务启动');
        console.log('提示：请手动启动 Neo4j 和 Redis 服务');
        if (mainWindow) {
          mainWindow.webContents.send('docker-status', {
            status: 'not_installed',
            message: 'Docker 未安装或未启动，请先安装 Docker Desktop'
          });
        }
        resolve(false);
        return;
      }

      // 检查镜像是否存在
      console.log('正在检查 Docker 镜像...');
      if (mainWindow) {
        mainWindow.webContents.send('docker-status', {
          status: 'checking',
          message: '正在检查 Docker 镜像...'
        });
      }

      const projectDir = path.dirname(dockerComposePath);

      // 先尝试拉取镜像（如果需要）
      exec('docker-compose -f "' + dockerComposePath + '" pull', {
        cwd: projectDir,
        shell: true
      }, (pullError, pullStdout, pullStderr) => {
        // 拉取镜像的输出（可能成功或失败，但继续执行）
        if (pullStdout) {
          console.log(`[Docker Pull] ${pullStdout}`);
          if (mainWindow) {
            mainWindow.webContents.send('docker-status', {
              status: 'pulling',
              message: '正在拉取 Docker 镜像（首次启动可能需要几分钟）...',
              output: pullStdout
            });
          }
        }
        if (pullStderr && !pullError) {
          // 拉取过程中的信息输出
          console.log(`[Docker Pull Info] ${pullStderr}`);
        }

        console.log('正在启动 Docker 服务（Neo4j 和 Redis）...');
        if (mainWindow) {
          mainWindow.webContents.send('docker-status', {
            status: 'starting',
            message: '正在启动 Docker 服务...'
          });
        }
        
        dockerComposeProcess = spawn('docker-compose', [
          '-f', dockerComposePath,
          'up', '-d'
        ], {
          cwd: projectDir,
          shell: true,
          stdio: 'pipe'
        });

      dockerComposeProcess.stdout.on('data', (data) => {
        const output = data.toString();
        console.log(`[Docker] ${output}`);
        if (mainWindow) {
          mainWindow.webContents.send('docker-status', {
            status: 'starting',
            message: '正在启动 Docker 服务...',
            output: output
          });
        }
      });

      dockerComposeProcess.stderr.on('data', (data) => {
        const output = data.toString();
        console.error(`[Docker Error] ${output}`);
        // 某些信息会输出到 stderr，但不一定是错误
        if (mainWindow && !output.includes('Creating') && !output.includes('Starting')) {
          mainWindow.webContents.send('docker-status', {
            status: 'warning',
            message: 'Docker 服务启动中...',
            output: output
          });
        }
      });

      dockerComposeProcess.on('close', (code) => {
        if (code === 0) {
          console.log('Docker 服务启动成功');
          if (mainWindow) {
            mainWindow.webContents.send('docker-status', {
              status: 'running',
              message: 'Docker 服务已启动（Neo4j 和 Redis）'
            });
          }
          resolve(true);
        } else {
          console.log('Docker 服务启动失败，请手动启动');
          if (mainWindow) {
            mainWindow.webContents.send('docker-status', {
              status: 'error',
              message: 'Docker 服务启动失败，请检查 Docker Desktop 是否正在运行'
            });
          }
          resolve(false);
        }
      });

      dockerComposeProcess.on('error', (error) => {
        console.error('Docker 服务启动错误:', error);
        if (mainWindow) {
          mainWindow.webContents.send('docker-status', {
            status: 'error',
            message: `Docker 服务启动错误: ${error.message}`
          });
        }
        resolve(false);
      });
      });
    });
  });
}

/**
 * 启动 Python 后端服务
 */
function startBackendService() {
  return new Promise((resolve, reject) => {
    // 检查后端服务是否已经在运行
    checkBackendHealth().then((isRunning) => {
      if (isRunning) {
        console.log('后端服务已在运行');
        resolve(true);
        return;
      }

      // 确定 Python 后端可执行文件路径
      let backendExecutable;
      if (isDev) {
        // 开发环境：使用 Python 直接运行
        backendExecutable = 'python';
        const backendScript = path.join(app.getAppPath(), '..', '..', 'mcp_server_service.py');
        if (!fs.existsSync(backendScript)) {
          console.log('开发环境：后端脚本不存在，请手动启动后端服务');
          resolve(false);
          return;
        }
        backendProcess = spawn(backendExecutable, [backendScript], {
          cwd: path.dirname(backendScript),
          shell: true,
          stdio: 'pipe',
          env: { ...process.env, PYTHONUNBUFFERED: '1' }
        });
      } else {
        // 生产环境：使用打包好的可执行文件
        const platform = process.platform;
        let exeName = 'mcp_server_service';
        if (platform === 'win32') {
          exeName += '.exe';
        }
        
        const resourcesPath = getResourcesPath();
        backendExecutable = path.join(resourcesPath, 'backend', exeName);
        
        if (!fs.existsSync(backendExecutable)) {
          console.log('生产环境：后端可执行文件不存在，请检查打包配置');
          resolve(false);
          return;
        }

        backendProcess = spawn(backendExecutable, [], {
          cwd: path.dirname(backendExecutable),
          shell: true,
          stdio: 'pipe',
          env: { ...process.env }
        });
      }

      console.log(`正在启动后端服务: ${backendExecutable}`);

      backendProcess.stdout.on('data', (data) => {
        const output = data.toString();
        console.log(`[Backend] ${output}`);
        // 可以在这里发送日志到渲染进程
        if (mainWindow) {
          mainWindow.webContents.send('backend-log', output);
        }
      });

      backendProcess.stderr.on('data', (data) => {
        const output = data.toString();
        console.error(`[Backend Error] ${output}`);
        if (mainWindow) {
          mainWindow.webContents.send('backend-error', output);
        }
      });

      backendProcess.on('close', (code) => {
        console.log(`后端服务已关闭，退出码: ${code}`);
        backendProcess = null;
        if (mainWindow) {
          mainWindow.webContents.send('backend-closed', code);
        }
      });

      backendProcess.on('error', (error) => {
        console.error('后端服务启动错误:', error);
        backendProcess = null;
        reject(error);
      });

      // 等待服务启动
      waitForBackend().then((success) => {
        if (success) {
          console.log('后端服务启动成功');
          resolve(true);
        } else {
          console.log('后端服务启动超时，但进程已启动');
          resolve(false);
        }
      });
    });
  });
}

/**
 * 停止所有服务
 */
function stopAllServices() {
  return new Promise((resolve) => {
    const promises = [];

    // 停止后端服务
    if (backendProcess) {
      promises.push(new Promise((res) => {
        console.log('正在停止后端服务...');
        if (process.platform === 'win32') {
          exec(`taskkill /PID ${backendProcess.pid} /T /F`, () => {
            backendProcess = null;
            res();
          });
        } else {
          backendProcess.kill('SIGTERM');
          backendProcess.on('close', () => {
            backendProcess = null;
            res();
          });
        }
      }));
    }

    // 停止 Docker 服务（可选，通常保持运行）
    // 如果需要停止，取消下面的注释
    /*
    if (dockerComposeProcess) {
      promises.push(new Promise((res) => {
        console.log('正在停止 Docker 服务...');
        const dockerComposePath = path.join(app.getAppPath(), '..', 'docker-compose.server.yml');
        const projectDir = path.dirname(dockerComposePath);
        exec('docker-compose -f ' + dockerComposePath + ' down', { cwd: projectDir }, () => {
          dockerComposeProcess = null;
          res();
        });
      }));
    }
    */

    Promise.all(promises).then(() => {
      console.log('所有服务已停止');
      resolve();
    });
  });
}

// ============================================================================
// IPC 通信
// ============================================================================

ipcMain.handle('select-file', async (event, options) => {
  return await dialog.showOpenDialog(mainWindow, options);
});

ipcMain.handle('show-message', async (event, options) => {
  return await dialog.showMessageBox(mainWindow, options);
});

ipcMain.handle('check-backend-health', async () => {
  return await checkBackendHealth();
});

ipcMain.handle('restart-backend', async () => {
  await stopAllServices();
  await new Promise(resolve => setTimeout(resolve, 2000));
  return await startBackendService();
});

// ============================================================================
// 应用生命周期
// ============================================================================

app.whenReady().then(async () => {
  // 启动服务
  console.log('正在启动服务...');
  
  // 1. 启动 Docker 服务（Neo4j 和 Redis）
  await startDockerServices();
  
  // 2. 启动后端服务
  await startBackendService();
  
  // 3. 创建窗口
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', async () => {
  // 停止所有服务
  await stopAllServices();
  
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

// 应用退出前清理
app.on('before-quit', async (event) => {
  event.preventDefault();
  await stopAllServices();
  app.exit(0);
});

process.on('uncaughtException', (error) => {
  console.error('未捕获异常:', error);
  dialog.showErrorBox('应用错误', error.message);
});

