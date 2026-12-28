# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['D:/project/hook_cursor/tray/tray_app.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=['local_read', 'local_write', 'local_archive', 'local_system', 'local_actions', 'local_control', 'pystray._win32'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='AI-model-assistant',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
