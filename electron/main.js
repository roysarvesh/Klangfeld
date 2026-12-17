const { app, BrowserWindow, Tray, Menu, ipcMain, nativeImage, dialog } = require('electron');
const fs = require('fs');
const path = require('path');
const net = require('net');

if (!app.requestSingleInstanceLock()) {
  app.quit();
  return;
}

let win = null;
let tray = null;
let quitting = false;
let keepInBackground = true;
let subSocket = null;

function getIpcEndpoint() {
  if (process.env.KLANGFELD_IPC) return process.env.KLANGFELD_IPC;
  if (process.platform === 'win32') {
    const user = process.env.USERNAME || 'default';
    return `\\\\.\\pipe\\klangfeld-${user}`;
  }
  if (process.platform === 'darwin') {
    const tmp = process.env.TMPDIR || '/tmp';
    const uid = typeof process.getuid === 'function' ? process.getuid() : 'user';
    return path.join(tmp, `klangfeld-${uid}`, 'klangfeld.sock');
  }
  const xdg = process.env.XDG_RUNTIME_DIR || `/tmp/klangfeld-runtime-${process.getuid()}`;
  return path.join(xdg, 'klangfeld', 'klangfeld.sock');
}

function showWindow() {
  if (!win) return;
  win.show();
  win.focus();
}

app.on('second-instance', showWindow);

function rpcCall(method, params = {}) {
  return new Promise((resolve, reject) => {
    const sock = net.createConnection(getIpcEndpoint());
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
  const sock = net.createConnection(getIpcEndpoint());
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
          win.webContents.send('klangfeld:event', msg);
        }
      } catch {}
    }
  });
  sock.on('close', () => setTimeout(startEventStream, 2000));
  sock.on('error', () => {});
}

app.whenReady().then(() => {
  win = new BrowserWindow({
    width: 1080,
    height: 780,
    minWidth: 440,
    minHeight: 600,
    title: 'Klangfeld',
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

  win.on('close', (e) => {
    if (!quitting && keepInBackground) {
      e.preventDefault();
      win.hide();
    }
  });

  tray = new Tray(nativeImage.createFromPath(path.join(__dirname, 'tray.png')));
  tray.setToolTip('Klangfeld — Voice Dictation');
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: 'Start / Stop Dictation', click: () => rpcCall('toggle').catch(() => {}) },
      { label: 'Undo Last Text', click: () => rpcCall('undo').catch(() => {}) },
      { type: 'separator' },
      { label: 'Open Klangfeld', click: showWindow },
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

ipcMain.handle('klangfeld:rpc', async (_, method, params) => rpcCall(method, params));

ipcMain.handle('klangfeld:setBackgroundMode', async (_, enabled) => {
  keepInBackground = Boolean(enabled);
  return keepInBackground;
});

ipcMain.handle('klangfeld:openFile', async (_, filters = [{ name: 'JSON', extensions: ['json'] }]) => {
  const res = await dialog.showOpenDialog(win, { properties: ['openFile'], filters });
  if (res.canceled || !res.filePaths.length) return null;
  const filePath = res.filePaths[0];
  return { name: path.basename(filePath), content: fs.readFileSync(filePath, 'utf8') };
});

ipcMain.handle('klangfeld:saveFile', async (_, defaultName, content) => {
  const res = await dialog.showSaveDialog(win, { defaultPath: defaultName });
  if (res.canceled || !res.filePath) return false;
  fs.writeFileSync(res.filePath, String(content || ''), 'utf8');
  return true;
});
