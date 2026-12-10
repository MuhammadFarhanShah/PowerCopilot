# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('circuits', 'circuits'), ('assets', 'assets'), ('profiles', 'profiles')],
    hiddenimports=[
        '_cffi_backend',
        'cffi',
        'opendssdirect',
        'opendssdirect.utils',
        'dss_python_backend',
        # The designer model is pydantic-based (core/designer/model.py). Nothing on
        # main.py's import path reaches it yet, so the exe built without these; added
        # now so the frozen build survives the step that draws the circuit.
        'pydantic',
        'pydantic_core',
    ],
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
    [],
    exclude_binaries=True,
    name='PowerCopilot',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/PowerCopilot.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='PowerCopilot',
)
