const { contextBridge, ipcRenderer } = require('electron');

// 向渲染进程安全地暴露 API
contextBridge.exposeInMainWorld('electronAPI', {
  // 文件选择
  selectFile: (options) => ipcRenderer.invoke('select-file', options),
  
  // 消息对话框
  showMessage: (options) => ipcRenderer.invoke('show-message', options),
  
  // 环境标识
  isElectron: true,
  platform: process.platform,
  
  // 版本信息
  versions: {
    node: process.versions.node,
    chrome: process.versions.chrome,
    electron: process.versions.electron
  }
});

console.log('Electron Preload Script Loaded - 医疗知识图谱管理系统');

