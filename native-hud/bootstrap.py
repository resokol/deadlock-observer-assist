"""Start the installed Deadlock HUD 0.4.14 application with its original frozen importers."""
import marshal
import os
import sys
import zlib


def read_entries(executable):
    """Read the layout of the pinned, unmodified PyInstaller 6 archive."""
    with open(executable, 'rb') as stream:
        image = stream.read()
    cookie = image.rfind(b'MEI\x0c\x0b\x0a\x0b\x0e')
    if cookie < 0:
        raise ValueError('Missing Deadlock HUD application archive')
    size, offset, length, python = [int.from_bytes(image[i:i+4], 'big')
                                    for i in range(cookie + 8, cookie + 24, 4)]
    if python != 312 or sys.version_info[:2] != (3, 12):
        raise RuntimeError('Deadlock HUD 0.4.14 requires CPython 3.12')
    start = cookie + 88 - size
    cursor = start + offset
    end = cursor + length
    entries = []
    while cursor < end:
        width, location, compressed, original = [int.from_bytes(image[i:i+4], 'big')
                                                for i in range(cursor, cursor + 16, 4)]
        if width < 18 or cursor + width > end or location + compressed > size:
            raise ValueError('Invalid packaged entry')
        flag, kind = image[cursor + 16:cursor + 18]
        name = image[cursor + 18:cursor + width].rstrip(b'\0').decode('utf-8')
        if kind == ord('z'):
            sys._pyinstaller_pyz = executable + '?' + str(start + location)
        if kind in (ord('m'), ord('s')):
            body = image[start + location:start + location + compressed]
            if flag:
                body = zlib.decompress(body)
            if len(body) != original:
                raise ValueError('Incomplete packaged entry: ' + name)
            entries.append((chr(kind), name, marshal.loads(body)))
        cursor += width
    if not getattr(sys, '_pyinstaller_pyz', None):
        raise ValueError('Missing PYZ library')
    return entries


def main():
    executable = os.path.abspath(sys.argv[1])
    internal = os.path.join(os.path.dirname(executable), '_internal')
    extension = os.path.dirname(os.path.abspath(__file__))
    sys.executable = sys._base_executable = executable
    sys.argv[:] = [executable]
    sys.orig_argv[:] = [executable]
    sys.frozen = True
    sys._MEIPASS = internal
    sys.prefix = sys.exec_prefix = sys.base_prefix = sys.base_exec_prefix = internal
    # Match the bootloader's initial DLL search directory for extension modules.
    dll_directory = os.add_dll_directory(internal)
    entries = read_entries(executable)
    application = None
    for kind, name, code in entries:
        if kind == 'm':
            module = type(sys)(name)
            module.__file__ = os.path.join(internal, name + '.py')
            sys.modules[name] = module
            exec(code, module.__dict__)
        elif name == 'launcher':
            application = code
        else:
            # Original PyInstaller bootstrap and inspect, crypto, Qt, multiprocessing hooks.
            namespace = {'__name__': '__main__', '__file__': os.path.join(internal, name + '.py')}
            exec(code, namespace)
            if name == 'pyiboot01_bootstrap':
                # Qt and other native libraries also load dependencies via the Win32
                # loader. Reproduce the installed bootloader's per-process setting.
                import ctypes
                if not ctypes.windll.kernel32.SetDllDirectoryW(ctypes.c_wchar_p(internal)):
                    raise ctypes.WinError()
    if application is None:
        raise RuntimeError('Missing Deadlock HUD entry point')
    sys.path.append(extension)
    import hud_extension
    hud_extension.install()
    # The original entry point still owns licensing, timers, update checks, and shutdown.
    try:
        exec(application, {'__name__': '__main__', '__file__': os.path.join(internal, 'launcher.py')})
    finally:
        dll_directory.close()


if __name__ == '__main__':
    main()
