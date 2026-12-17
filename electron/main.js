const { app, BrowserWindow, Tray, Menu, ipcMain, nativeImage } = require('electron');
const path = require('path');
const os = require('os');
const net = require('net');

if (!app.requestSingleInstanceLock()) {
  app.quit();
  return;
}

let win = null;
let tray = null;
let quitting = false;
let subSocket = null;

function getSocketPath() {
  if (process.env.VOXA_SOCKET) return process.env.VOXA_SOCKET;
  const xdg = process.env.XDG_RUNTIME_DIR || `/tmp/voxa-runtime-${process.getuid()}`;
  return path.join(xdg, 'voxa', 'voxad.sock');
}

function showWindow() {
  if (!win) return;
  win.show();
  win.focus();
}

app.on('second-instance', showWindow);

function rpcCall(method, params = {}) {
  return new Promise((resolve, reject) => {
    const sock = net.createConnection(getSocketPath());
    let buf = '';
    const timer = setTimeout(() => {
      sock.destroy();
      reject(new Error('IPC timeout'));
    }, 15000);

    sock.on('connect', () => {
      sock.write(JSON.stringify({ id: 1, method, params }) + '\n');
    });
    sock.on('data', (chunk) => {
      buf += chunk.toString('utf8');
      const idx = buf.indexOf('\n');
      if (idx >= 0) {
        clearTimeout(timer);
        const line = buf.slice(0, idx).trim();
        sock.end();
        try {
          const resp = JSON.parse(line);
          if (resp.ok) resolve(resp.result);
          else reject(new Error(resp.error || 'RPC error'));
        } catch (err) {
          reject(err);
        }
      }
    });
    sock.on('error', (err) => {
      clearTimeout(timer);
      reject(err);
    });
  });
}

function startEventStream() {
  if (subSocket) {
    try { subSocket.destroy(); } catch {}
    subSocket = null;
  }
  const sock = net.createConnection(getSocketPath());
  subSocket = sock;
  let buf = '';

  sock.on('connect', () => {
    sock.write(JSON.stringify({ id: 0, method: 'subscribe', params: {} }) + '\n');
  });
  sock.on('data', (chunk) => {
    buf += chunk.toString('utf8');
    let idx;
    while ((idx = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, idx).trim();
      buf = buf.slice(idx + 1);
      if (!line) continue;
      try {
        const msg = JSON.parse(line);
        if (msg.event && win && !win.isDestroyed()) {
          win.webContents.send('voxa:event', msg);
        }
      } catch {}
    }
  });
  sock.on('close', () => {
    setTimeout(startEventStream, 2000);
  });
  sock.on('error', () => {});
}

app.whenReady().then(() => {
  win = new BrowserWindow({
    width: 1080,
    height: 760,
    minWidth: 420,
    minHeight: 580,
    title: 'Voxa Linux',
    autoHideMenuBar: true,
    icon: path.join(__dirname, 'tray.png'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true
    }
  });
  win.setMenu(null);
  win.loadFile(path.join(__dirname, 'index.html'));

  // Close-to-tray behavior (matching upstream Voxa)
  win.on('close', (e) => {
    if (!quitting) {
      e.preventDefault();
      win.hide();
    }
  });

  tray = new Tray(nativeImage.createFromPath(path.join(__dirname, 'tray.png')));
  tray.setToolTip('Voxa Linux — Voice Dictation');
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: 'Toggle Dictation', click: () => rpcCall('toggle').catch(() => {}) },
      { label: 'Undo Last Injection', click: () => rpcCall('undo').catch(() => {}) },
      { type: 'separator' },
      { label: 'Open Voxa', click: showWindow },
      { label: 'Quit', click: () => { quitting = true; app.quit(); } }
    ])
  );
  tray.on('click', showWindow);
  startEventStream();
});

app.on('before-quit', () => {
  quitting = true;
  if (subSocket) {
    try { subSocket.destroy(); } catch {}
  }
});

app.on('window-all-closed', () => {});

ipcMain.handle('voxa:rpc', async (_, method, params) => rpcCall(method, params));
