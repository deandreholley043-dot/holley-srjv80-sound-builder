import ctypes.util, os, sys
if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
    _find, _lib = ctypes.util.find_library, os.path.join(sys._MEIPASS, "libportaudio.so.2")
    ctypes.util.find_library = lambda n: _lib if n == "portaudio" else _find(n)
from holley.__main__ import main
if __name__ == "__main__": sys.exit(main())
