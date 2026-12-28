import sys


def main():
    if "--self-test" in sys.argv:
        from holley.selftest import run
        i = sys.argv.index("--self-test"); return run(sys.argv[i + 1] if len(sys.argv) > i + 1 else "self-test.json")
    if "--version" in sys.argv:
        from holley import __version__
        print(__version__); return 0
    from holley.ui.main import start
    app, w = start(); w.show(); return app.exec()


if __name__ == "__main__": sys.exit(main())
